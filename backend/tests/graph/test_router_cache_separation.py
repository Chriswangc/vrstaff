"""
守卫: router 同步/异步图缓存隔离 (SPEC orchestration-review-fix-spec S1 · A1/P0)

历史缺陷: `_graph` 缓存被同步 `get_graph()` (无 checkpointer) 与异步
`get_graph_async()` (带 AsyncSqliteSaver) 共享 —— 同步路径先调用 (任何早于
生产请求的同步测试 / import 副作用), 异步路径就拿到**裸图**: thread_id 查不到
checkpoint → 多轮记忆静默失效, 无任何报错。

两个方向都必须隔离:
  先同步后异步 → 生产图缺 checkpointer (最危险, 摧毁多轮记忆);
  先异步后同步 → 同步测试场景意外写 checkpoint 库。

能红证明: 把 router.py 还原成共享 _graph → 本文件红
(登记于 scripts/dev/verify_e2e_catches_regressions.py)。
"""

import asyncio

import pytest
from app.graph import router


def _has_checkpointer(graph) -> bool:
    """langgraph 编译产物把 checkpointer 挂在公开属性 .checkpointer 上"""
    return getattr(graph, "checkpointer", None) is not None


@pytest.fixture()
def isolated_router(monkeypatch, tmp_path):
    """checkpoint 库钉到 tmp + 双缓存复位; 收尾必须关连接。

    ⚠️ aiosqlite 连接背后是非守护线程, 不 close 进程退不出去
    (router.close_checkpointer docstring 有完整事故记录)。
    """
    monkeypatch.setattr(router.settings, "CHECKPOINT_DB_PATH", str(tmp_path / "cp.db"))
    router.reset_graph_cache()
    yield router
    asyncio.run(router.close_checkpointer())
    router.reset_graph_cache()


def test_sync_first_async_still_gets_checkpointer(isolated_router):
    """先同步后异步 (历史上最危险的顺序): 异步图必须带 checkpointer, 且与同步图不是同一张"""
    g_sync = isolated_router.get_graph()
    assert _has_checkpointer(g_sync) is False
    g_async = asyncio.run(isolated_router.get_graph_async())
    assert g_async is not g_sync
    assert _has_checkpointer(g_async) is True


def test_async_first_sync_stays_bare(isolated_router):
    """先异步后同步: 同步图必须无 checkpointer (防另一方向分叉)"""
    g_async = asyncio.run(isolated_router.get_graph_async())
    assert _has_checkpointer(g_async) is True
    g_sync = isolated_router.get_graph()
    assert g_sync is not g_async
    assert _has_checkpointer(g_sync) is False


def test_both_caches_memoize_independently(isolated_router):
    """两份缓存各自单例 (原 test_get_graph_singleton 的双缓存版)"""
    a1 = isolated_router.get_graph()
    a2 = isolated_router.get_graph()
    b1 = asyncio.run(isolated_router.get_graph_async())
    b2 = asyncio.run(isolated_router.get_graph_async())
    assert a1 is a2
    assert b1 is b2
    assert a1 is not b1


def test_reset_clears_both_caches(isolated_router):
    """reset_graph_cache() 必须同时清双缓存 —— 漏清任何一个, 替身装不上旧图仍在"""
    g_sync_1 = isolated_router.get_graph()
    g_async_1 = asyncio.run(isolated_router.get_graph_async())
    isolated_router.reset_graph_cache()
    g_sync_2 = isolated_router.get_graph()
    g_async_2 = asyncio.run(isolated_router.get_graph_async())
    assert g_sync_2 is not g_sync_1
    assert g_async_2 is not g_async_1
