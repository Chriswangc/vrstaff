"""
================================================================
守卫: 模型加载**只有一条路径** —— 启动期预加载; 请求路径不再加载
================================================================

背景 (2026-10-19 外接盘事故 / 2026-10-22 E2E 42 分钟冻结):

  本地嵌入模型是 ~2GB 权重, 懒加载在**请求路径**上。模型目录在一条
  会复位的 USB 盘上时, "读 2GB 权重"的故障形态是 **永不返回** 而不是抛异常:

    · 调用方的 except 降级分支成了**死代码**(它只在"肯失败"时才生效)
    · watchdog 的 120s 预算**形同虚设** —— 2026-10-22 实测: 预算早就到期,
      但主线程**拿不到 GIL**(torch 反序列化在 C 层独占), 连那行"降级"日志
      都打不出来 ⇒ 整个事件循环被冻 **42 分钟**
    · 每次重试加载 = 再起一个**回收不掉**的线程(每个约 1GB)

⇒ 所以本批(7-I)把加载**收敛成唯一入口**: 启动期预加载。
  请求路径只做两件事: 取已就绪的模型, 或者**快速降级**。

本文件钉住的不变量:

  1. 请求路径**默认不加载**模型(闸门默认关)
  2. 预加载失败 ⇒ **粘住**: 请求路径不再重试加载(而不是"冷却后再来一次")
  3. 预加载成功 ⇒ 请求路径命中单例, **不二次加载**
  4. 预加载进行中 ⇒ 请求路径**等**它, 而不是自己再加载一遍
  5. 配置矛盾(两个开关都关)⇒ **启动期 fail-fast**
  6. 逃生舱存在且显式(MODEL_LOAD_ON_REQUEST=true)
  7. ⭐ **AST 守卫**: app/ 里除 embedding_client 外不得直接调裸加载器
     —— 否则闸门形同虚设(有人绕过它, 没人会知道)
  8. 健康检查暴露模型状态(故障可见), 且**不触发加载**
  9. ⭐ 预热**确实尝试**了加载重排模型(加载路径没被跳过), 但**不读真权重**
     —— 测试期用替身接住(见 _stub_reranker_weights)

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 去掉 request_embedder 里的闸门 → test_request_path_refuses_to_load_by_default 变红
  · 把"预加载失败"改成"再试一次" → test_failed_preload_is_sticky 变红
  · 让预加载后再加载一次 → test_ready_preload_is_reused_without_second_load 变红
  · 去掉 main._assert_model_load_policy 的抛错 → test_contradictory_policy_fails_fast 变红
  · 在 app/ 里直接调 _get_reranker → test_no_request_path_bypasses_the_gate 变红
  · 删掉预热里的重排加载 → test_warmup_attempts_reranker_load_without_reading_weights 变红
"""

import ast
import threading
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = BACKEND_ROOT / "app"


# ---------------------------------------------------------------- 夹具


@pytest.fixture(autouse=True)
def _reset_preload_state():
    """每个用例从干净的预加载状态出发(状态机是**模块级**的)。"""
    from app.utils import embedding_client as ec

    def _reset():
        ec._PRELOAD_STATE["embedder"] = ec.PRELOAD_NOT_STARTED
        ec._PRELOAD_STATE["reranker"] = ec.PRELOAD_NOT_STARTED
        ec._PRELOAD_REASON.clear()
        ec._PRELOAD_DONE.clear()
        ec._get_embedder.cache_clear()
        ec._get_reranker.cache_clear()
        ec._LOAD_FAILURES.clear()
        ec._EMBED_CACHE.clear()

    _reset()
    yield
    _reset()


@pytest.fixture
def gate_off(monkeypatch):
    """默认闸门形态: 预加载开 / 按需加载关(本批的产品默认)。"""
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "MODEL_PRELOAD_ENABLED", True)
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_ON_REQUEST", False)
    monkeypatch.setattr(ec.settings, "RERANK_ENABLED", True)
    return ec


# ---------------------------------------------------------------- 重排权重替身


class _FakeReranker:
    """重排模型替身 —— 只实现 rerank() 用到的 compute_score 接口。

    ⚠️ 替身**故意不实现** predict(): rerank() 优先用 compute_score, 有它就不会
    走另一条分支 ⇒ 替身与真实 FlagReranker 的调用面一致(约定 #14: 替身必须与
    生产运行时契约一致)。
    """

    def compute_score(self, pairs):
        return [0.5 for _ in pairs]


@pytest.fixture(autouse=True)
def _stub_reranker_weights(monkeypatch):
    """⭐ 批次 7-AA: 预热**不读真权重** —— 用替身接住重排加载器。

    为什么必须替身 (2026-10-24 实测):
      warmup_models() 里有一次 rerank("预热查询", ["预热文档"], top_n=1),
      它会走 request_reranker() -> _get_reranker() -> _load_reranker()
      —— **真去读 ~1.2GB 权重**。本文件有 4 条用例调 warmup_models(),
      实测整文件跑 65.5s, 其中 53s(81%) 花在这 4 次真加载上
      (首次 27s, 之后走 OS 页缓存 11s / 7.5s / 7.2s)。

    ⚠️ 为什么这**不损失验证强度**:
      替身只替换「读权重」这一步, **加载路径本身照走** ——
      request_reranker() -> 闸门 -> _get_reranker() -> _load_reranker()
      一节不少 ⇒ 本文件钉的四条不变量(默认不加载 / 失败粘住 / 成功后复用 /
      进行中不重复加载)一条不少地被验证。
      而本文件**一条断言都不依赖重排权重** ⇒ 原本是纯浪费。

    ⚠️ 替身**记调用次数**: 有了它才能断言「加载路径确实被走过」
      (见 test_warmup_attempts_reranker_load_without_reading_weights) ——
      只钉「替身存在」不够(有人可以绕过它去真加载),
      只钉「路径被走过」也不够(有人可以把它删了)。
    """
    from app.utils import embedding_client as ec

    calls: list[int] = []

    def _fake_load():
        calls.append(1)
        return _FakeReranker()

    monkeypatch.setattr(ec, "_load_reranker", _fake_load)
    return calls


# ---------------------------------------------------------------- 1. 请求路径不加载


def test_request_path_refuses_to_load_by_default(gate_off):
    """默认形态下, 请求路径**不许加载**模型 —— 未预加载就快速降级。

    变红方式: 去掉 request_embedder 里的 _assert_may_use 调用。
    """
    ec = gate_off
    loads: list[int] = []
    monkey_calls = ec._load_embedder
    ec._load_embedder = lambda: loads.append(1)

    with pytest.raises(RuntimeError) as ei:
        ec.embed_texts(["请求路径不该加载模型"])

    assert loads == [], f"请求路径竟然加载了模型 {len(loads)} 次"
    msg = str(ei.value)
    assert "未预加载" in msg, f"错误文案没说明是'没预加载': {msg}"
    # ⚠️ 必须给出**真实本地路径** —— 排查者要知道它去哪儿找了(7-H 的教训)
    assert str(ec.local_model_dir(ec.settings.EMBEDDING_MODEL_NAME)) in msg, (
        f"错误文案没给出真实本地目录: {msg}"
    )
    assert monkey_calls is not None  # 保持替身可回收


def test_request_path_error_says_how_to_allow_it(gate_off):
    """错误文案必须说清"怎么办" —— 只说"不行"等于把排查者晾在原地。"""
    ec = gate_off

    with pytest.raises(RuntimeError) as ei:
        ec.embed_texts(["x"])

    msg = str(ei.value)
    assert "MODEL_LOAD_ON_REQUEST" in msg, f"错误文案没给出逃生舱开关: {msg}"


def test_reranker_degrades_instead_of_raising(gate_off):
    """重排不可用时**返回 None**(保序降级), 不抛 —— 抛会让降级路径失效。"""
    ec = gate_off

    out = ec.rerank("q", ["a", "b", "c"])

    assert [item["index"] for item in out] == [0, 1, 2]
    assert all(item["score"] == 0.0 for item in out)


# ---------------------------------------------------------------- 2. 预加载失败粘住


def test_failed_preload_is_sticky(gate_off, monkeypatch):
    """预加载失败 ⇒ 请求路径**不再重试加载**, 直接快速降级。

    变红方式: 让失败后的请求路径重新走加载(比如去掉闸门或清掉失败状态)。
    """
    ec = gate_off
    attempts: list[int] = []

    def _boom():
        attempts.append(1)
        raise RuntimeError("模拟加载失败")

    monkeypatch.setattr(ec, "_load_embedder", _boom)

    status = ec.warmup_models()
    assert status["embed_ok"] is False
    assert len(attempts) == 1, f"预加载阶段应只尝试一次, 实际 {len(attempts)} 次"

    # ⭐ 失败之后: 再来两次请求, 都不许再起加载线程
    for _ in range(2):
        with pytest.raises(RuntimeError):
            ec.embed_texts(["第一次"])

    assert len(attempts) == 1, (
        f"预加载失败后请求路径又去加载了 {len(attempts) - 1} 次 —— "
        "重试 = 再起一个回收不掉的线程读 2GB 权重"
    )
    assert ec.preload_state()["embedder"] == ec.PRELOAD_FAILED


def test_failed_preload_state_is_reported(gate_off, monkeypatch):
    """失败状态与原因必须能被**读到**(健康检查/trace 用), 不许只留在日志里。"""
    ec = gate_off
    monkeypatch.setattr(ec, "_load_embedder", lambda: (_ for _ in ()).throw(RuntimeError("磁盘掉了")))

    ec.warmup_models()

    state = ec.preload_state()
    assert state["embedder"] == ec.PRELOAD_FAILED
    assert "磁盘掉了" in state["reason"].get("embedder", ""), (
        f"失败原因没被记下来: {state}"
    )


# ---------------------------------------------------------------- 3. 成功 ⇒ 单例复用


def test_ready_preload_is_reused_without_second_load(gate_off, monkeypatch):
    """预加载成功后, 请求路径**不二次加载**。

    变红方式: 让请求路径绕开缓存再加载一次。
    """
    ec = gate_off
    loads: list[int] = []

    class _FakeModel:
        def encode(self, texts):
            import numpy as np

            return np.array([[0.1, 0.2, 0.3]] * len(texts))

    monkeypatch.setattr(ec, "_load_embedder", lambda: loads.append(1) or _FakeModel())

    status = ec.warmup_models()
    assert status["embed_ok"] is True

    ec.embed_texts(["请求"])

    assert len(loads) == 1, f"预加载之后又加载了一次, 共 {len(loads)} 次"


def test_warmup_attempts_reranker_load_without_reading_weights(
    gate_off, monkeypatch, _stub_reranker_weights
):
    """⭐ 预热**确实尝试**了加载重排模型(被替身接住) —— 证明加载路径没被跳过。

    ⚠️ 这一条是**守恒律**: 断言同时依赖两处 ——
      · 守卫判的那一处: 替身被调用 ⇒ 权重**没有**被真读(没到 1.2GB 的 I/O)
      · 变异改的那一处: warmup_models() 里的重排分支被删 ⇒ 替身**一次都没被调**
    ⇒ 只钉「替身存在」不够(有人可以绕过它去真加载),
      只钉「路径被走过」也不够(有人可以把它删了);
      两条合起来才把「真读了权重」这件事排除掉。
    """
    ec = gate_off

    class _FakeModel:
        def encode(self, texts):
            import numpy as np

            return np.array([[0.1, 0.2, 0.3]] * len(texts))

    monkeypatch.setattr(ec, "_load_embedder", lambda: _FakeModel())

    ec.warmup_models()

    assert _stub_reranker_weights, (
        "预热没有尝试加载重排模型 —— 加载路径被跳过了"
        "(后果: 重排层永远不在启动期就绪, 首个查询要现加载 ~7s 权重)"
    )


# ---------------------------------------------------------------- 4. 进行中 ⇒ 等, 不重复加载


def test_pending_preload_is_awaited_not_duplicated(gate_off, monkeypatch):
    """预加载**进行中**时, 请求路径等它 —— 而不是自己再加载一份。

    ⚠️ 这是最容易写出"两个 ~2GB 模型同时在内存里"的竞态:
      预热线程在加载, 请求线程看到缓存未命中也去加载 ⇒ 双份内存 + 两条
      卡死的线程。变红方式: 让请求路径不等(直接自己加载)。
    """
    ec = gate_off
    loads: list[int] = []

    class _FakeModel:
        def encode(self, texts):
            import numpy as np

            return np.array([[0.1, 0.2, 0.3]] * len(texts))

    monkeypatch.setattr(ec, "_load_embedder", lambda: loads.append(1) or _FakeModel())

    started = threading.Event()

    def _preload():
        started.set()
        ec.warmup_models()

    worker = threading.Thread(target=_preload, daemon=True)
    worker.start()
    started.wait(timeout=5)
    worker.join(timeout=30)

    ec.embed_texts(["请求"])
    assert len(loads) == 1, f"预加载期间又加载了一次, 共 {len(loads)} 次"


# ---------------------------------------------------------------- 5. 配置矛盾 fail-fast


def test_contradictory_policy_fails_fast(gate_off, monkeypatch):
    """两个开关都关 ⇒ **没有任何路径能加载模型** ⇒ 启动期必须拒绝服务。

    变红方式: 去掉 main._assert_model_load_policy 里的抛错。
    """
    import app.main as main_mod

    monkeypatch.setattr(gate_off.settings, "MODEL_PRELOAD_ENABLED", False)
    monkeypatch.setattr(gate_off.settings, "MODEL_LOAD_ON_REQUEST", False)

    with pytest.raises(RuntimeError) as ei:
        main_mod._assert_model_load_policy()

    msg = str(ei.value)
    assert "MODEL_PRELOAD_ENABLED" in msg and "MODEL_LOAD_ON_REQUEST" in msg, msg


def test_non_contradictory_policy_passes(gate_off, monkeypatch):
    """只要有一条路径能加载, 就不该拦启动(默认形态: 预加载开)。"""
    import app.main as main_mod

    monkeypatch.setattr(gate_off.settings, "MODEL_PRELOAD_ENABLED", True)
    monkeypatch.setattr(gate_off.settings, "MODEL_LOAD_ON_REQUEST", False)
    main_mod._assert_model_load_policy()  # 不抛 = 通过

    monkeypatch.setattr(gate_off.settings, "MODEL_PRELOAD_ENABLED", False)
    monkeypatch.setattr(gate_off.settings, "MODEL_LOAD_ON_REQUEST", True)
    main_mod._assert_model_load_policy()  # 不抛 = 通过


# ---------------------------------------------------------------- 6. 逃生舱


def test_load_on_request_is_the_escape_hatch(gate_off, monkeypatch):
    """显式打开逃生舱 ⇒ 请求路径**可以**按需加载(测试/E2E/诊断脚本)。"""
    ec = gate_off
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_ON_REQUEST", True)

    loads: list[int] = []

    class _FakeModel:
        def encode(self, texts):
            import numpy as np

            return np.array([[0.1, 0.2, 0.3]] * len(texts))

    monkeypatch.setattr(ec, "_load_embedder", lambda: loads.append(1) or _FakeModel())

    ec.embed_texts(["允许按需加载"])

    assert len(loads) == 1, "逃生舱打开时请求路径仍不许加载"


def test_shipped_defaults_are_preload_on_request_off():
    """产品默认: 预加载**开**, 按需加载**关**。

    ⚠️ 用 model_fields 读**类默认值**, 不读 Settings() 实例 ——
      实例会读 .env, 而 .env 是本机状态, 不是产品契约。
    """
    from app.config import Settings

    assert Settings.model_fields["MODEL_PRELOAD_ENABLED"].default is True
    assert Settings.model_fields["MODEL_LOAD_ON_REQUEST"].default is False


# ---------------------------------------------------------------- 7. AST 守卫: 不得绕过闸门


def test_no_request_path_bypasses_the_gate():
    """⭐ app/ 里除 embedding_client 外, **不得**直接调裸加载器。

    裸加载器 `_get_embedder` / `_get_reranker` 不看闸门 —— 业务代码直接
    调它 = 闸门形同虚设(而且没人会知道)。请求路径必须走
    `request_embedder()` / `request_reranker()`。

    变红方式: 把 app/knowledge/retrieval/reranker.py 改成调 `embedding_client._get_reranker()`。
    """
    offenders: list[str] = []
    allowed = {APP_ROOT / "utils" / "embedding_client.py"}

    for path in sorted(APP_ROOT.rglob("*.py")):
        if path in allowed:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in {
                "_get_embedder",
                "_get_reranker",
            }:
                offenders.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}")

    assert not offenders, (
        "这些地方绕过了加载闸门(直接调裸加载器), 请求路径会重新开始加载模型:\n"
        + "\n".join(offenders)
    )


def test_public_entry_points_exist():
    """带闸门的入口必须存在, 且名字与裸加载器**明显不同**(防"看着像就调错")。"""
    from app.utils import embedding_client as ec

    assert callable(ec.request_embedder)
    assert callable(ec.request_reranker)
    assert ec.request_embedder.__name__ != ec._get_embedder.__name__
    assert ec.request_reranker.__name__ != ec._get_reranker.__name__


# ---------------------------------------------------------------- 8. 故障可见


def test_health_body_exposes_model_state():
    """健康检查必须**暴露**模型状态 —— 之前"向量路降级"完全不可见。"""
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        resp = client.get("/api/health")

    body = resp.json()
    assert "models" in body, f"健康报告缺 models 字段: {body}"
    assert "embedder:" in body["models"], f"模型状态没写清: {body['models']}"


def test_health_check_does_not_load_models(monkeypatch):
    """健康检查**不触发加载** —— 它存在的意义是回答"我还能用吗"。"""
    from app.utils import embedding_client as ec

    loads: list[int] = []
    monkeypatch.setattr(ec, "_load_embedder", lambda: loads.append(1))

    ec.health_check()

    assert loads == [], "健康检查把模型加载起来了"


# ---------------------------------------------------------------- 9. E2E 侧口径


def test_e2e_env_allows_load_on_request():
    """E2E 显式关掉了预热 ⇒ 必须显式放行按需加载, 否则向量路恒不可用。

    ⚠️ 用 AST 而不是字符串扫描: conftest 里有一大段注释**正是拿这个坑当
    反面教材**讲的, 字符串扫描会被注释里的开关名骗过去。
    """
    # ⭐ 切片 2: 隔离 env 的**构造**搬到了 `tests_e2e/_isolated_server.py`
    conftest_path = BACKEND_ROOT / "tests_e2e" / "_isolated_server.py"
    tree = ast.parse(conftest_path.read_text(encoding="utf-8"))

    values: list[ast.Constant] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=True):
            if isinstance(key, ast.Constant) and key.value == "MODEL_LOAD_ON_REQUEST":
                values.append(value)

    assert values, (
        "tests_e2e/_isolated_server.py 的 env 里没有 MODEL_LOAD_ON_REQUEST —— "
        "E2E 关掉了预热, 又不许按需加载 ⇒ 向量路永远不可用"
    )
    for value in values:
        assert isinstance(value, ast.Constant) and value.value == "true", (
            f"MODEL_LOAD_ON_REQUEST 必须是字符串 'true', 实际 {ast.dump(value)}"
        )


def test_browser_e2e_env_allows_load_on_request():
    """⭐ 浏览器级 E2E 也必须放行按需加载 —— 两级 E2E 必须是**同一口径**。

    后端 E2E 已经放行了(见上一条)。浏览器级这一侧**显式关掉了预热**
    (VRSTAFF_DISABLE_MODEL_WARMUP=1), 若不放行按需加载, 它的向量召回路
    会**永远**不可用 —— 而这一层的职责恰恰包含向量召回。

    ⚠️ 用**精确字面量**计数而不是"含 MODEL_LOAD_ON_REQUEST": 注释里也会
      提到这个名字(守卫自指 + 原因说明), 粗匹配会把注释当成配置。

    变红方式: 从 frontend/e2e/globalSetup.ts 的 env 里删掉那一行。
    """
    setup = BACKEND_ROOT.parent / "frontend" / "e2e" / "globalSetup.ts"
    assert setup.is_file(), f"缺少 {setup}"
    source = setup.read_text(encoding="utf-8")

    hits = source.count("MODEL_LOAD_ON_REQUEST: 'true',")
    assert hits == 1, (
        f"浏览器级 E2E 的 env 里应当恰好有一处 MODEL_LOAD_ON_REQUEST: 'true',"
        f"(实际 {hits} 处)\n"
        "⇒ 它显式关掉了预热, 又不放行按需加载 ⇒ 向量召回路永远不可用\n"
        "  (后端 E2E 已放行: backend/tests_e2e/conftest.py)"
    )
