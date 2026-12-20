"""
================================================================
测试: 模型预热 (性能快赢包 TDD)
================================================================
背景:
  bge-m3 (~2GB) 与 bge-reranker-v2-m3 (~2GB) 是进程内懒加载, 首次触发点在
  用户对话请求内 → 首请求 TTFT ~25s+(两次大模型加载串联)。
  （向量库那侧的"集合 index 等待 + load"随 Milvus 一起退役 ——
    pgvector 的 HNSW 索引由 Alembic 建好, 没有 load 这一步。）

不变量:
  1. embedding_client.warmup_models() 存在: 预热嵌入 + 重排各一次,
     返回状态 dict, **永不抛异常** (约定 #14: 预热是增强, 失败不反噬启动)
  2. 嵌入失败不得阻断重排预热 (两模型独立, 部分可用优于整体不可用)
  3. main._start_background_warmup(): daemon 线程后台执行, 不阻塞 lifespan
  4. ⭐ 切片 5.5（Milvus 退役）: 向量库预热 = 确认 chunks 表就位
     (vector_store.ensure_schema())，失败只降级告警
     —— 旧的「建索引 + load 集合」随 Milvus 一起退休（PG 侧索引由
        Alembic 建好，事务提交即可见，不需要 load）
================================================================
"""

import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_warmup_models_exists_and_reports_status(monkeypatch):
    """预热函数存在, 正常路径返回双 OK 状态"""
    from app.utils import embedding_client as ec

    calls = []
    monkeypatch.setattr(ec, "embed_texts", lambda texts: calls.append("embed") or [[0.0] * 4])
    monkeypatch.setattr(ec, "rerank", lambda q, docs, top_n=None: calls.append("rerank") or [])

    status = ec.warmup_models()

    assert status["embed_ok"] is True
    assert status["rerank_ok"] is True
    assert calls == ["embed", "rerank"], f"应各预热一次, 实际: {calls}"


def test_warmup_models_embed_failure_does_not_block_rerank(monkeypatch):
    """嵌入模型加载失败 → 记录 embed_ok=False, 但重排预热照常执行 (约定 #14)"""
    from app.utils import embedding_client as ec

    calls = []

    def _boom(texts):
        raise RuntimeError("模型加载失败(模拟)")

    monkeypatch.setattr(ec, "embed_texts", _boom)
    monkeypatch.setattr(ec, "rerank", lambda q, docs, top_n=None: calls.append("rerank"))

    status = ec.warmup_models()  # 不得抛

    assert status["embed_ok"] is False
    assert calls == ["rerank"], "嵌入失败不应阻断重排预热"


def test_warmup_models_rerank_failure_does_not_raise(monkeypatch):
    """重排失败同样静默降级 (重排是增强项不是硬依赖)"""
    from app.utils import embedding_client as ec

    monkeypatch.setattr(ec, "embed_texts", lambda texts: [[0.0] * 4])

    def _boom(q, docs, top_n=None):
        raise RuntimeError("重排失败(模拟)")

    monkeypatch.setattr(ec, "rerank", _boom)

    status = ec.warmup_models()  # 不得抛

    assert status["embed_ok"] is True
    assert status["rerank_ok"] is False


def test_main_spawns_daemon_warmup_thread(monkeypatch):
    """main 启动时起 daemon 线程预热, 不阻塞 lifespan (强制开启路径)"""
    import app.main as main_mod
    from app.utils import embedding_client as ec

    done = threading.Event()
    monkeypatch.setattr(main_mod, "_warmup_disabled", lambda: False)
    monkeypatch.setattr(ec, "warmup_models", lambda: (done.set(), {"embed_ok": True, "rerank_ok": True})[1])

    thread = main_mod._start_background_warmup()

    assert thread is not None
    assert thread.daemon is True, "预热线程必须是 daemon (不阻止进程退出)"
    assert done.wait(timeout=10), "预热线程应在启动后执行 warmup_models"


def test_main_warmup_skipped_under_pytest(monkeypatch):
    """pytest 进程内必须跳过预热 —— 否则每个 TestClient 的 lifespan 都会
    在 CPU 上加载 ~4GB 模型, 整个套件被拖垮 (2026-10-01 实测)"""
    import app.main as main_mod
    from app.utils import embedding_client as ec

    called = threading.Event()
    monkeypatch.setattr(ec, "warmup_models", lambda: called.set())

    assert main_mod._warmup_disabled() is True, "pytest 进程内应判定为禁用"
    assert main_mod._start_background_warmup() is None
    assert not called.is_set()


def test_main_spawns_daemon_entity_provenance_backfill(monkeypatch):
    """启动时起 daemon 线程回填存量实体来源 (2026-12-05 评审修复 P0)。

    没有这一步, 图谱实体可见性的修复对**已导入的文档**不生效 ——
    它们抽出的实体在图里没有来源属性, 会被当成内置种子放行。
    """
    import app.main as main_mod
    from app.knowledge.kg import entity_provenance as ep

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    done = threading.Event()
    seen: dict = {}

    def _fake_ensure(driver=None, attempts=1, delay=0.0):
        seen.update(attempts=attempts, delay=delay)
        done.set()
        return True

    monkeypatch.setattr(ep, "ensure_entity_sources_backfilled", _fake_ensure)

    thread = main_mod._start_entity_provenance_backfill()

    assert thread is not None
    assert thread.daemon is True, "回填线程必须是 daemon (不阻止进程退出)"
    assert done.wait(timeout=10), "线程启动后应执行 ensure_entity_sources_backfilled"
    assert seen["attempts"] >= 3 and seen["delay"] > 0, (
        f"Neo4j 可能还没就绪, 必须带重试: {seen}"
    )


def test_main_entity_provenance_backfill_skipped_under_pytest(monkeypatch):
    """pytest 进程内必须跳过回填线程 —— 否则每个起 app 的用例都去连 Neo4j。"""
    import app.main as main_mod
    from app.knowledge.kg import entity_provenance as ep

    called = threading.Event()
    monkeypatch.setattr(ep, "ensure_entity_sources_backfilled", lambda **kw: called.set())
    assert "PYTEST_CURRENT_TEST" in __import__("os").environ, "pytest 应设置该环境变量"

    assert main_mod._start_entity_provenance_backfill() is None
    assert not called.is_set()


def test_main_entity_provenance_backfill_failure_does_not_escape(monkeypatch, capsys):
    """线程内意外异常只打印, 不抛出 (启动期约定 #14: 非致命)。"""
    import app.main as main_mod
    from app.knowledge.kg import entity_provenance as ep

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    boom = threading.Event()

    def _boom(**kw):
        boom.set()
        raise AssertionError("模拟的意外异常")

    monkeypatch.setattr(ep, "ensure_entity_sources_backfilled", _boom)

    thread = main_mod._start_entity_provenance_backfill()
    assert thread is not None and boom.wait(timeout=10)
    thread.join(timeout=10)
    assert "存量实体来源回填意外失败" in capsys.readouterr().out


def test_vector_store_warmup_confirms_schema_is_in_place(monkeypatch):
    """⭐ 启动期向量库预热 = 确认 chunks 表就位（切片 5.5：Milvus 退役）。

    ⚠️ 为什么不再有"建索引 + load 集合"：Milvus 那套是**异步持久化**，
       不 flush 就搜不到（"写进去了但搜不到"的静默失败源）；
       PG 侧 HNSW 索引由 Alembic 建好，事务提交即可见 ⇒
       预热只需确认 schema 在位（`ensure_schema`），
       **不建表**（静默建表 = "迁移忘了跑"永远没症状）。
    """
    from app.knowledge.retrieval import vector_store as vector_mod

    from tests._retrieval_doubles import FakeVectorStore

    store = FakeVectorStore()
    monkeypatch.setattr(vector_mod, "get_vector_store", lambda: store)

    store.ensure_schema()

    assert store.schema_ready is True, "预热没有确认 schema 就位"


def test_vector_store_warmup_failure_does_not_escape(monkeypatch, capsys):
    """预热失败只跳过并告警, 不得让启动线程崩掉 (约定 #14)

    ⭐ 这条守的是**启动期**的真实路径：`main._start_background_warmup()`
      里的向量库预热（确认 chunks 表就位）失败时，必须降级 + 打印，
      而不是把异常抛到线程外。
    """
    import app.main as main_mod
    from app.knowledge.retrieval import vector_store as vector_mod
    from app.utils import embedding_client as ec

    class _BrokenStore:
        def ensure_schema(self):
            raise ConnectionError("PostgreSQL 未就绪(模拟)")

    monkeypatch.setattr(main_mod, "_warmup_disabled", lambda: False)
    monkeypatch.setattr(ec, "warmup_models", lambda: {"embed_ok": True, "rerank_ok": True})
    monkeypatch.setattr(vector_mod, "get_vector_store", lambda: _BrokenStore())

    thread = main_mod._start_background_warmup()
    assert thread is not None
    thread.join(timeout=10)
    assert not thread.is_alive(), "预热线程卡住了 —— 失败没有就地降级"
    out = capsys.readouterr().out
    assert "向量库预热意外失败" in out, f"预热失败没有降级告警: {out!r}"


def test_wait_for_preload_blocks_until_preload_done():
    """wait_for_preload 必须等到预加载置位才返回终端状态（闸门启用的前提）。"""
    import time

    from app.utils import embedding_client as ec

    ec._PRELOAD_DONE.clear()  # noqa: SLF001 - 测试内直接摆状态
    ec._set_preload_state("embedder", ec.PRELOAD_PENDING)  # noqa: SLF001
    finished: list[float] = []

    def _finish():
        time.sleep(0.15)
        ec._set_preload_state("embedder", ec.PRELOAD_READY)  # noqa: SLF001
        ec._PRELOAD_DONE.set()  # noqa: SLF001
        finished.append(time.monotonic())

    waiter = threading.Thread(target=_finish, daemon=True)
    waiter.start()
    started = time.monotonic()
    state = ec.wait_for_preload(timeout=5)
    elapsed = time.monotonic() - started
    waiter.join(timeout=5)

    assert state["embedder"] == ec.PRELOAD_READY
    assert state["done"] is True
    assert finished and elapsed >= 0.1, "wait_for_preload 没等预加载置位就返回了"


def test_pack_vector_import_waits_for_preload_before_importing(monkeypatch):
    """⭐ 启动期包文档向量导入不得抢跑：先等预加载结论，再调导入器。

    根因: 向量导入线程与预热线程同时启动时, 嵌入接口在 not_started 状态被
    闸门拒绝 ⇒ 启动期向量导入恒失败, 检索静默退化成只有 BM25。
    """
    import time

    import app.main as main_mod
    from app.agent.kernel import importer as importer_mod
    from app.packs import runtime as pack_runtime
    from app.utils import embedding_client as ec

    order: list[str] = []
    release = threading.Event()

    class _Report:
        def summary(self) -> str:
            return "vectors=imported"

    def fake_wait():
        release.wait(timeout=5)
        order.append("warmup")
        return {"embedder": ec.PRELOAD_READY, "reranker": ec.PRELOAD_READY, "reason": {}, "done": True}

    def fake_import(pack, stages=None):
        order.append("import")
        return _Report()

    monkeypatch.setattr(main_mod, "_pack_import_stages", lambda: ("vectors",))
    monkeypatch.setattr(pack_runtime, "get_active_pack", lambda: object())
    monkeypatch.setattr(ec, "wait_for_preload", fake_wait)
    monkeypatch.setattr(importer_mod, "import_pack_documents", fake_import)

    main_mod._import_pack_documents()
    time.sleep(0.2)
    assert order == [], "预热还没给出结论, 导入器就被调用了（抢跑）"
    release.set()
    deadline = time.monotonic() + 5
    while "import" not in order and time.monotonic() < deadline:
        time.sleep(0.05)
    assert order == ["warmup", "import"]
