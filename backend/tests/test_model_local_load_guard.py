"""
================================================================
守卫: 本地模型加载必须**先预检目录**、**不联网**、且**可被显式禁用**
================================================================

背景 (2026-10-22 E2E 离线档首跑实测, 42 分钟挂死):

  那次 E2E 跑出 4 条 `httpx.ReadTimeout`(读超时 600s)。用服务端日志的时间线
  定位, 真相是这么一条链:

    16:50:20  一次检索走到重排 → 触发重排模型懒加载 (~2.2GB cross-encoder)
             → watchdog 起了加载线程, 预算 120s
    16:52:20  预算到期 (逻辑上) —— 但**主线程拿不到 GIL**
             (torch 反序列化在 C 层长时间独占 GIL) ⇒ 连"降级"那行日志都打不出来
    17:32:40  (42.3 分钟后) 加载线程终于松手, 主线程才把那行"放弃等待"打出来
             ⇒ 整个事件循环被冻了 42 分钟, 期间所有请求排队 ⇒ 审批 POST 600s 超时

  ⇒ **"时间预算"对 GIL 被霸占的重活无效**: 它只让调用方"放弃等待",
    而放弃之后的降级逻辑本身也要排队等 GIL。

  本守卫钉住的是**能真正止血的那几条**, 而不是假装预算能治本:

  1. **预检目录**: 本地目录不存在时, sentence_transformers / huggingface_hub
     会把这个**路径当成仓库 ID 去联网下载**。离线环境下那不是"快速失败",
     而是长时间静默重试。⇒ 进库之前先校验目录, 并禁掉联网回退。
  2. **local_files_only=True**: 第二道防线 —— 预检被绕过时也不联网。
  3. **RERANK_ENABLED=false**: 显式禁用时**完全不碰**模型(连线程都不起)。
     E2E 本来就"不验精排"(那条约定此前只写在注释里, 代码并不执行),
     现在由这个开关真正落地。
  4. **错误消息给真实路径**: 原来只报模型名("BAAI/bge-reranker-v2-m3"),
     排查者根本不知道它到底去哪儿找了 —— 42 分钟那次就是这么难定位的。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 去掉 `_load_reranker` 的预检 → test_reranker_precheck_blocks_missing_dir 变红
  · 去掉 `_load_embedder` 的预检 → test_embedder_precheck_blocks_missing_dir 变红
  · `local_files_only=True` 改成 False → test_local_only_flag_is_passed_to_libraries 变红
  · 去掉 `_get_reranker` 的 RERANK_ENABLED 判断 → test_rerank_disabled_skips_loading 变红
  · E2E conftest 里删掉 "RERANK_ENABLED": "false" → test_e2e_env_does_not_load_reranker 变红
================================================================
"""

import ast
import sys
import types
from pathlib import Path

import pytest

# ---------------------------------------------------------------- 替身


class _FakeLoader:
    """记录"模型库被调用了几次、带了什么参数"的替身。"""

    def __init__(self, calls: list[tuple]):
        self._calls = calls

    def __call__(self, *args, **kwargs):
        self._calls.append((args, kwargs))
        return object()


@pytest.fixture
def fake_model_libs(monkeypatch):
    """把 sentence_transformers 换成轻量替身, 并让 FlagEmbedding 确定性地缺失。

    ⭐ 用 sys.modules 注入而不是 monkeypatch 真实包: 真包会把 torch 拉进来
      (本机实测 ~3-5s 导入), 而这些用例根本不需要真的建模型。
    """
    calls: list[tuple] = []

    fake_st = types.ModuleType("sentence_transformers")
    fake_st.SentenceTransformer = _FakeLoader(calls)
    fake_st.CrossEncoder = _FakeLoader(calls)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)
    # None in sys.modules ⇒ import 该名字时抛 ImportError (确定性)
    monkeypatch.setitem(sys.modules, "FlagEmbedding", None)
    return calls


@pytest.fixture(autouse=True)
def _reset_embedding_state():
    """每个用例从干净状态出发 (lru_cache 会把 None 也缓存住)。"""
    from app.utils import embedding_client as ec

    ec._get_embedder.cache_clear()
    ec._get_reranker.cache_clear()
    ec._LOAD_FAILURES.clear()
    yield
    ec._get_embedder.cache_clear()
    ec._get_reranker.cache_clear()
    ec._LOAD_FAILURES.clear()


def _make_complete_model_dir(tmp_path: Path, name: str = "bge-reranker-v2-m3") -> Path:
    """造一个"完整"的本地模型目录 (有 config.json + 权重文件)。"""
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text("{}", encoding="utf-8")
    (d / "model.safetensors").write_bytes(b"x")
    return d


# ---------------------------------------------------------------- 守卫 1-4: 预检


def test_reranker_precheck_blocks_missing_dir(monkeypatch, tmp_path, fake_model_libs):
    """本地目录不存在 → **在进库之前**失败, 且模型库一次都没被调用。

    变红方式: 去掉 _load_reranker 里的 _assert_local_model_ready 调用。
    """
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "MODELS_DIR", str(tmp_path))

    with pytest.raises(RuntimeError):
        ec._load_reranker()

    assert fake_model_libs == [], (
        f"预检没有拦住, 模型库仍被调用了 {len(fake_model_libs)} 次 —— "
        "那会去联网下载(离线环境 = 长时间静默挂起)"
    )


def test_embedder_precheck_blocks_missing_dir(monkeypatch, tmp_path, fake_model_libs):
    """嵌入模型同理: 目录不存在时不得进库。

    变红方式: 去掉 _load_embedder 里的 _assert_local_model_ready 调用。
    """
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "MODELS_DIR", str(tmp_path))

    with pytest.raises(RuntimeError):
        ec._load_embedder()

    assert fake_model_libs == [], "嵌入模型的预检没有拦住进库"


def test_precheck_rejects_incomplete_dir(monkeypatch, tmp_path, fake_model_libs):
    """目录存在但**不完整**(缺 config.json) → 同样不得进库。

    只有 config.json 缺失这一档不够: 目录存在 ≠ 模型可用。
    """
    from app.utils import embedding_client as ec

    d = tmp_path / "bge-reranker-v2-m3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "model.safetensors").write_bytes(b"x")  # 有权重, 没 config.json
    monkeypatch.setattr(ec.settings, "MODELS_DIR", str(tmp_path))

    with pytest.raises(RuntimeError):
        ec._load_reranker()

    assert fake_model_libs == [], "不完整的目录仍然进了库"


def test_precheck_rejects_dir_without_weights(monkeypatch, tmp_path, fake_model_libs):
    """目录有 config.json 但**没有权重文件** → 同样不得进库。

    这一档最阴: HF 看到 config.json 会以为"这是个本地模型", 缺了权重再去找
    远端补 —— 又是联网。
    """
    from app.utils import embedding_client as ec

    d = tmp_path / "bge-reranker-v2-m3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ec.settings, "MODELS_DIR", str(tmp_path))

    with pytest.raises(RuntimeError):
        ec._load_reranker()

    assert fake_model_libs == [], "缺权重的目录仍然进了库"


# ---------------------------------------------------------------- 守卫 5-6: 离线加载


def test_local_only_flag_is_passed_to_libraries(monkeypatch, tmp_path, fake_model_libs):
    """目录完整时正常加载, 且**必须**带 local_files_only=True。

    变红方式: 把 local_files_only=True 改成 False / 删掉该参数。
    """
    from app.utils import embedding_client as ec

    _make_complete_model_dir(tmp_path, "bge-reranker-v2-m3")
    _make_complete_model_dir(tmp_path, "bge-m3")
    monkeypatch.setattr(ec.settings, "MODELS_DIR", str(tmp_path))

    ec._load_reranker()
    ec._load_embedder()

    assert len(fake_model_libs) == 2, f"应调用两次(重排+嵌入), 实际 {len(fake_model_libs)} 次"
    for _args, kwargs in fake_model_libs:
        assert kwargs.get("local_files_only") is True, (
            f"模型库调用没有带 local_files_only=True: kwargs={kwargs}"
        )


def test_missing_dir_error_message_contains_real_path(monkeypatch, tmp_path):
    """错误消息必须给出**真实的本地目录**, 而不是只有模型名。

    变红方式: 把消息里的路径换回 settings.RERANK_MODEL_NAME。
    """
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "MODELS_DIR", str(tmp_path))

    with pytest.raises(RuntimeError) as ei:
        ec._load_reranker()

    msg = str(ei.value)
    assert str(tmp_path) in msg, f"错误消息没给出真实本地目录: {msg}"
    assert "BAAI/bge-reranker-v2-m3" not in msg, (
        f"错误消息只有模型名(排查者不知道它去哪儿找了): {msg}"
    )


# ---------------------------------------------------------------- 守卫 7-8: 显式禁用


def test_rerank_disabled_skips_loading_entirely(monkeypatch):
    """RERANK_ENABLED=false → 返回 None 且**一个加载线程都不起**。

    变红方式: 去掉 _get_reranker 里的 RERANK_ENABLED 判断。
    """
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "RERANK_ENABLED", False)
    calls: list[int] = []
    monkeypatch.setattr(ec, "call_with_budget", lambda *a, **k: calls.append(1))

    assert ec._get_reranker() is None
    assert calls == [], f"禁用后仍然起了 {len(calls)} 次加载线程"


def test_rerank_disabled_error_is_explicit(monkeypatch):
    """禁用时对外的错误必须说清"是显式禁用", 而不是"加载失败"。

    两种情形的处置完全不同(一个是配置选择, 一个是故障), 混成一句话
    会把排查者引到错误的方向。
    """
    from app.knowledge.retrieval import reranker
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "RERANK_ENABLED", False)
    ec._get_reranker.cache_clear()

    with pytest.raises(RuntimeError, match="显式禁用"):
        reranker.rerank("q", ["a"])


def test_warmup_reports_rerank_disabled_honestly(monkeypatch):
    """预热报告在重排被禁用时**不能**谎称 rerank_ok=True。

    rerank() 在模型不可用时返回全 0 分保序, **不抛异常** ⇒ 不显式区分的话,
    预热报告会说"重排可用", 而实际上整层精排是缺的。
    """
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "RERANK_ENABLED", False)
    monkeypatch.setattr(ec, "embed_texts", lambda texts: [[0.0]])

    status = ec.warmup_models()

    assert status["rerank_ok"] is False, (
        f"重排被禁用却报告 rerank_ok=True: {status}"
    )


def test_rerank_enabled_default_is_true():
    """默认必须开着 —— 这个开关是"受限环境的显式降级", 不是默认行为变更。"""
    from app.config import Settings

    assert Settings().RERANK_ENABLED is True


# ---------------------------------------------------------------- 守卫 9: E2E 侧


def test_e2e_env_does_not_load_reranker():
    """E2E 的隔离后端必须显式关掉重排加载。

    ⭐ 用 AST 而不是字符串扫描: conftest 里有一大段注释**正是拿这个坑当反面
    教材**讲的, 字符串扫描会被注释里的 "RERANK_ENABLED" 骗过去。

    变红方式: 从 tests_e2e/conftest.py 的 env 字典里删掉 "RERANK_ENABLED" 那行。
    """
    # ⭐ 切片 2: 隔离 env 的**构造**搬到了 `tests_e2e/_isolated_server.py`
    conftest_path = (
        Path(__file__).resolve().parents[1] / "tests_e2e" / "_isolated_server.py"
    )
    tree = ast.parse(conftest_path.read_text(encoding="utf-8"))

    values: list[ast.Constant] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=True):
            if isinstance(key, ast.Constant) and key.value == "RERANK_ENABLED":
                values.append(value)

    assert values, (
        "tests_e2e/_isolated_server.py 的 env 里没有 RERANK_ENABLED —— "
        "重排模型会在请求路径上被懒加载(GIL 争抢 ⇒ 事件循环饿死)"
    )
    for value in values:
        assert isinstance(value, ast.Constant) and value.value == "false", (
            f"RERANK_ENABLED 必须是字符串 'false', 实际 {ast.dump(value)}"
        )


def test_browser_e2e_env_does_not_load_reranker():
    """⭐ 浏览器级 E2E 也要关掉重排加载 —— 两级 E2E 必须是**同一口径**。

    后端 E2E 已经关了(见上一条), 浏览器级这一侧原先没关 ⇒ 它在内存允许时
    会把真实模型目录挂进隔离后端, **两个 ~2GB 模型都进进程** ⇒ 重排那一路
    冷加载时 torch 反序列化独占 GIL ⇒ 事件循环饿死(后端 E2E 实测冻了 42 分钟)。

    ⚠️ 用**精确字面量**计数而不是"含 RERANK_ENABLED": 注释里也会提到这个名字
    (守卫自指 + 原因说明), 粗匹配会把注释当成配置。

    变红方式: 从 frontend/e2e/globalSetup.ts 的 env 里删掉那一行。
    """
    setup = Path(__file__).resolve().parents[2] / "frontend" / "e2e" / "globalSetup.ts"
    assert setup.is_file(), f"缺少 {setup}"
    source = setup.read_text(encoding="utf-8")

    hits = source.count("RERANK_ENABLED: 'false',")
    assert hits == 1, (
        f"浏览器级 E2E 的 env 里应当恰好有一处 RERANK_ENABLED: 'false',（实际 {hits} 处）\n"
        "⇒ 重排模型会在请求路径上被加载: torch 反序列化独占 GIL ⇒ 事件循环饿死\n"
        "  (后端 E2E 实测: 预算早就到期, 但主线程拿不到 GIL 连降级日志都打不出来,\n"
        "   整个请求冻了 42 分钟, 审批 POST 排队到 600s 读超时)"
    )
