"""
================================================================
守卫: 模型加载必须有**时间预算**与**失败冷却**
================================================================

背景 (2026-10-19 外接盘故障实测):
  模型目录在一条不稳定的介质上 (外接 USB 盘, UASP 链路每 16 秒复位一次),
  于是"读 2GB 权重"的表现是**永不返回**, 不是抛异常。后果有三条:

    1. 调用方的 except 降级分支永远不触发 —— 降级写得再好也只在
       依赖"肯失败"时才成立。
    2. 检索请求整个挂死: 五路召回用 ThreadPoolExecutor, `with` 退出时
       shutdown(wait=True) 会等那个卡死的 worker。
    3. 卡在内核 I/O 里的线程**回收不掉**(连进程都杀不掉), 每泄漏一个
       约 1GB 内存; 反复重试加载 = 反复泄漏。

所以这里钉住三条不变量:
  · 加载超时 → 在预算内失败 (抛 RuntimeError / 返回 None), 不把调用方拖住
  · 失败后进入冷却 → 不再重复起线程 (否则就是线程泄漏器)
  · 降级契约不变: 嵌入失败抛 RuntimeError (上层标 failed 降级),
    重排失败返回 None (上层保序)

⚠️ 这些用例必须能**变红**才算有效守卫:
  把 embedding_client._get_embedder 里的 call_with_budget 去掉,
  test_embedder_timeout_fails_within_budget 会因"耗时超过断言上限"而失败;
  把冷却逻辑去掉, test_failed_load_is_not_retried_during_cooldown 会失败。
"""

import time

import pytest


@pytest.fixture(autouse=True)
def _allow_load_on_request(monkeypatch):
    """本文件测的是**加载机制本身**(预算/冷却/单例) ⇒ 必须放行加载。

    ⭐ 批次 7-I 之后加载的唯一合法入口是"启动期预加载", 请求路径默认
      不许加载 ⇒ 不放行的话这些用例会停在**闸门**上(RuntimeError),
      "加载超时有没有在预算内失败"根本不会被测到 —— 而报错看着像
      "加载失败", 正是最隐蔽的假绿。
      ⇒ 显式打开逃生舱; 闸门自身由 tests/test_model_preload_gate_guard.py 钉住。
    """
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec.settings, "MODEL_LOAD_ON_REQUEST", True)


@pytest.fixture(autouse=True)
def _reset_embedding_state():
    """每个用例从干净状态出发 (模块级缓存 + 失败记录)。"""
    from app.utils import embedding_client as ec

    ec._get_embedder.cache_clear()
    ec._get_reranker.cache_clear()
    ec._EMBED_CACHE.clear()
    ec._LOAD_FAILURES.clear()
    yield
    ec._get_embedder.cache_clear()
    ec._get_reranker.cache_clear()
    ec._EMBED_CACHE.clear()
    ec._LOAD_FAILURES.clear()


def _hang(seconds: float = 5.0):
    """模拟"读 2GB 权重时介质卡住" —— 不抛异常, 只是不返回。"""
    time.sleep(seconds)


def test_embedder_timeout_fails_within_budget(monkeypatch):
    """加载不返回时, 必须在预算内抛 RuntimeError, 而不是把调用方一起挂住。"""
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec, "_load_embedder", lambda: _hang(5.0))
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_BUDGET_SECONDS", 0.2)

    t0 = time.monotonic()
    with pytest.raises(RuntimeError):
        ec.embed_texts(["卡住的模型"])
    elapsed = time.monotonic() - t0

    # 预算 0.2s; 断言上限 2s 远小于"不设预算时"的 5s —— 去掉预算即变红
    assert elapsed < 2.0, f"加载超时没有在预算内失败, 耗时 {elapsed:.1f}s"


def test_health_check_never_triggers_a_load(monkeypatch):
    """health_check **不触发加载** —— 它的意义是回答"我还能用吗"。

    ⭐ 2026-10-23(批次 7-I) 之前, 这条断言的是"加载挂死时健康检查仍能返回"
      (靠 health_check 自己加载 → 超时降级)。但那正是问题本身: 健康检查
      会把 ~2GB 模型加载起来(冷加载 ~25s, 坏介质上还会**永不返回**)。
      现在 health_check 只读预加载状态 ⇒ 天然不会被拖住, 也不会误加载。
    """
    from app.utils import embedding_client as ec

    calls: list[int] = []
    # ⚠️ 探针挂在**真加载器**(_load_embedder)上, 不是 _get_embedder ——
    #   后者被本文件的 autouse fixture 在 teardown 里 cache_clear(), 换掉它
    #   会让 fixture 自己的收尾炸掉(报错与被测性质无关, 极难定位)。
    monkeypatch.setattr(ec, "_load_embedder", lambda: calls.append(1))
    ec._set_preload_state("embedder", ec.PRELOAD_NOT_STARTED)

    t0 = time.monotonic()
    assert ec.health_check() is False
    assert time.monotonic() - t0 < 2.0
    assert calls == [], f"健康检查触发了模型加载 {len(calls)} 次"


def test_failed_load_is_not_retried_during_cooldown(monkeypatch):
    """失败后进入冷却: 第二次调用不再起线程 (卡死的线程回收不掉, 反复起=泄漏)。"""
    from app.utils import embedding_client as ec

    calls: list[int] = []

    def _slow_load():
        calls.append(1)
        time.sleep(5.0)

    monkeypatch.setattr(ec, "_load_embedder", _slow_load)
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_BUDGET_SECONDS", 0.2)
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_RETRY_COOLDOWN_SECONDS", 300.0)

    with pytest.raises(RuntimeError):
        ec.embed_texts(["第一次"])
    with pytest.raises(RuntimeError):
        ec.embed_texts(["第二次"])

    assert len(calls) == 1, f"冷却期内不该重复起加载线程, 实际起了 {len(calls)} 次"


def test_reranker_timeout_degrades_to_stable_order(monkeypatch):
    """重排模型加载不返回时 → 返回 None → 保序降级 (不是抛异常, 契约不能变)。"""
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec, "_load_reranker", lambda: _hang(5.0))
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_BUDGET_SECONDS", 0.2)

    t0 = time.monotonic()
    out = ec.rerank("q", ["docA", "docB", "docC"])
    elapsed = time.monotonic() - t0

    assert elapsed < 2.0, f"重排加载超时没有在预算内降级, 耗时 {elapsed:.1f}s"
    assert [item["index"] for item in out] == [0, 1, 2]
    assert all(item["score"] == 0.0 for item in out)


def test_reranker_failure_does_not_clear_embedder_failure(monkeypatch):
    """一个模型失败不该顺手抹掉另一个模型的失败记录 (否则又开始重复起线程)。"""
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec, "_load_embedder", lambda: _hang(5.0))
    monkeypatch.setattr(ec, "_load_reranker", lambda: _hang(5.0))
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_BUDGET_SECONDS", 0.2)
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_RETRY_COOLDOWN_SECONDS", 300.0)

    with pytest.raises(RuntimeError):
        ec.embed_texts(["x"])
    assert ec._in_cooldown("嵌入模型") is True

    ec.rerank("q", ["a"])  # 重排也失败
    assert ec._in_cooldown("嵌入模型") is True, "重排的失败把嵌入的失败记录清掉了"


def test_successful_load_does_not_clear_other_model_failure(monkeypatch):
    """反向: 嵌入加载**成功**也不该清掉重排的失败记录。

    ⚠️ 这条与上一条不是同一个方向: 上一条是"两个都失败", 走不到
    _note_load_success; 这条是"一个成功一个失败", 才会经过成功分支。
    少了它, "成功时顺手 clear() 全部失败记录" 这种改法能混过守卫。
    """
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec, "_load_reranker", lambda: _hang(5.0))
    monkeypatch.setattr(ec, "_load_embedder", lambda: object())
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_BUDGET_SECONDS", 0.2)
    monkeypatch.setattr(ec.settings, "MODEL_LOAD_RETRY_COOLDOWN_SECONDS", 300.0)

    ec.rerank("q", ["a"])  # 重排失败 → 进入冷却
    assert ec._in_cooldown("重排模型") is True

    ec._get_embedder()  # 嵌入成功
    assert ec._in_cooldown("重排模型") is True, "嵌入加载成功把重排的失败记录清掉了"


def test_successful_load_is_cached(monkeypatch):
    """加载成功时仍然是进程内单例 (lru_cache 语义不能被这次改动破坏)。"""
    from app.utils import embedding_client as ec

    calls: list[int] = []

    def _ok_load():
        calls.append(1)
        return object()

    monkeypatch.setattr(ec, "_load_embedder", _ok_load)

    ec._get_embedder()
    ec._get_embedder()
    assert len(calls) == 1, "成功加载后不该重复加载 (lru_cache 被破坏了)"


def test_budget_settings_exist_and_are_sane():
    """预算常量必须存在且大于实测冷加载时间 (~20s), 否则形同虚设。"""
    from app.config import settings

    assert settings.MODEL_LOAD_BUDGET_SECONDS >= 30.0, (
        "预算必须显著大于实测冷加载 ~20s, 否则正常的慢机器也会被判为不可用"
    )
    assert settings.MODEL_LOAD_RETRY_COOLDOWN_SECONDS >= 30.0
