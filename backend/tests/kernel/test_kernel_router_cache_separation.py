"""
================================================================
守卫: 内核 router 的**同步/异步图缓存必须隔离**
================================================================

来源（迁移）:
    旧守卫 `tests/graph/test_router_cache_separation.py`（切片 1 随旧编排删除）。
    不变量本身**没有**随功能消失 —— 新内核 `app/kernel/router.py` 同样是
    "同步裸图 + 异步带 checkpointer"两条路，只要还共用一份缓存就会复发。

历史缺陷（迁移原因）:
    `_graph` 缓存被同步 `get_graph()`（无 checkpointer）与异步
    `get_graph_async()`（带 AsyncSqliteSaver）共享 —— 同步路径先调用
    （任何早于生产请求的同步测试 / import 副作用），异步路径就拿到**裸图**：
    thread_id 查不到 checkpoint ⇒ **多轮记忆静默失效**，无任何报错。

两个方向都必须隔离:
    先同步后异步 → 生产图缺 checkpointer（最危险，摧毁多轮记忆）；
    先异步后同步 → 同步测试场景意外写 checkpoint 库。

⚠️ 与旧守卫的口径差异（**不是弱化**）:
    旧实现把 checkpoint 库钉在 `settings.CHECKPOINT_DB_PATH`；
    新实现的库路径按**包**隔离（`app/packs/storage.py::checkpoint_db_path`，
    见 `app/kernel/router.py::_checkpoint_path`）。
    ⇒ 本守卫改钉 `settings.VRSTAFF_DATA_DIR`（包目录的根），
      并额外断言"库路径确实按包隔离"——那是新架构更强的纪律。

能红证明:
    把 `app/kernel/router.py` 还原成共享 `_graph` → 本文件红
    （见 `scripts/dev/probe_slice1_triage_b_red.py`）。
================================================================
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _has_checkpointer(graph) -> bool:
    """langgraph 编译产物把 checkpointer 挂在公开属性 .checkpointer 上"""
    return getattr(graph, "checkpointer", None) is not None


@pytest.fixture()
def isolated_router(monkeypatch, tmp_path):
    """checkpoint 库钉到 tmp + 双缓存复位；收尾必须关连接。

    ⚠️ aiosqlite 连接背后是非守护线程，不 close 进程退不出去
    （`app/kernel/router.py::close_checkpointer` 的 docstring 有完整事故记录）。

    ⚠️ 这里用 `monkeypatch.setattr` 打**数据根**（VRSTAFF_DATA_DIR）而不是
    打私有函数 —— 包目录是派生的（`packs/<pack_id>/checkpoints.db`），
    所以要先 `ensure_pack_dirs` 把目录建出来，否则 sqlite 连不上。
    """
    from app.config import settings
    from app.kernel import router
    from app.packs.runtime import active_pack_id
    from app.packs.storage import ensure_pack_dirs

    monkeypatch.setattr(settings, "VRSTAFF_DATA_DIR", str(tmp_path))
    ensure_pack_dirs(settings.VRSTAFF_DATA_DIR, active_pack_id())

    # ⭐ 记录所有被创建过的 checkpointer：reset_graph_cache() 会把模块变量
    #   置空（拿不到句柄），那些连接必须由本 fixture 兜底关闭，
    #   否则 aiosqlite 的非守护线程会让 pytest 进程**退不出去**。
    created: list = []
    original_get = router.get_checkpointer

    async def _tracking_get_checkpointer():
        saver = await original_get()
        if saver not in created:
            created.append(saver)
        return saver

    monkeypatch.setattr(router, "get_checkpointer", _tracking_get_checkpointer)
    router.reset_graph_cache()
    yield router

    async def _close_all():
        for saver in created:
            conn = getattr(saver, "conn", None)
            if conn is None:
                continue
            try:
                await conn.close()
            except Exception:  # noqa: BLE001 - 收尾清理, 不许把测试搞红
                pass

    asyncio.run(_close_all())
    router.reset_graph_cache()


# ============================================================
# 1. 两个方向的缓存隔离
# ============================================================


def test_sync_first_async_still_gets_checkpointer(isolated_router):
    """先同步后异步（历史上最危险的顺序）：异步图必须带 checkpointer，且与同步图不是同一张"""
    g_sync = isolated_router.get_kernel_graph()
    assert _has_checkpointer(g_sync) is False
    g_async = asyncio.run(isolated_router.get_kernel_graph_async())
    assert g_async is not g_sync
    assert _has_checkpointer(g_async) is True


def test_async_first_sync_stays_bare(isolated_router):
    """先异步后同步：同步图必须无 checkpointer（防另一方向分叉）"""
    g_async = asyncio.run(isolated_router.get_kernel_graph_async())
    assert _has_checkpointer(g_async) is True
    g_sync = isolated_router.get_kernel_graph()
    assert g_sync is not g_async
    assert _has_checkpointer(g_sync) is False


def test_both_caches_memoize_independently(isolated_router):
    """两份缓存各自单例"""
    a1 = isolated_router.get_kernel_graph()
    a2 = isolated_router.get_kernel_graph()
    b1 = asyncio.run(isolated_router.get_kernel_graph_async())
    b2 = asyncio.run(isolated_router.get_kernel_graph_async())
    assert a1 is a2
    assert b1 is b2
    assert a1 is not b1


def test_reset_clears_both_caches(isolated_router):
    """reset_graph_cache() 必须同时清双缓存 —— 漏清任何一个，替身装不上旧图仍在"""
    g_sync_1 = isolated_router.get_kernel_graph()
    g_async_1 = asyncio.run(isolated_router.get_kernel_graph_async())
    isolated_router.reset_graph_cache()
    g_sync_2 = isolated_router.get_kernel_graph()
    g_async_2 = asyncio.run(isolated_router.get_kernel_graph_async())
    assert g_sync_2 is not g_sync_1
    assert g_async_2 is not g_async_1


# ============================================================
# 2. 生产图的 checkpointer 必须是**异步** saver
# ============================================================


def test_production_graph_uses_async_sqlite_checkpointer(isolated_router):
    """⭐ 生产图必须挂 `AsyncSqliteSaver`。

    同步 `SqliteSaver` 在 `ainvoke` / `astream_events` 下直接
    `NotImplementedError` —— 而"同步图"是给测试用的裸图。
    ⇒ 挂错 saver 的症状是**运行期才炸**，加载期全绿。
    """
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    g_async = asyncio.run(isolated_router.get_kernel_graph_async())
    saver = getattr(g_async, "checkpointer", None)
    assert saver is not None, "生产图没有 checkpointer ⇒ 多轮记忆不会生效"
    assert isinstance(saver, AsyncSqliteSaver), (
        f"生产图挂的不是 AsyncSqliteSaver，而是 {type(saver).__name__} —— "
        "同步 saver 在异步执行下直接 NotImplementedError"
    )


# ============================================================
# 3. checkpoint 库按**包**隔离
# ============================================================


def test_checkpoint_db_is_isolated_per_pack(isolated_router):
    """库文件必须落在 `<数据根>/packs/<包 id>/` 下 —— 切包不该把上一个包的会话状态带过来。"""
    from app.packs.runtime import active_pack_id

    path = isolated_router._checkpoint_path()
    assert active_pack_id() in str(path), (
        f"checkpoint 库路径 {path} 里没有包 id {active_pack_id()!r} —— "
        "切包会把上一个包的会话状态带过来"
    )
    assert "packs" in Path(path).parts, (
        f"checkpoint 库路径 {path} 不在包目录下 —— 库的命名空间必须按包隔离"
    )
