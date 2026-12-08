"""
================================================================
模块名: app/kernel/router.py
作用: 内核图的编译入口 + Checkpointer 单例
================================================================
设计思路:
  1. ⭐ **异步 checkpointer**（沿用旧 `app/graph/router.py` 的纪律）：
     图以 `ainvoke` / `astream_events` 异步执行，同步 `SqliteSaver`
     在异步执行下直接 `NotImplementedError`。
     ⇒ 生产入口一律 `await get_kernel_graph_async()`。

  2. ⭐ 库文件按**包**隔离（`app/packs/storage.py::checkpoint_db_path`）：
     切包不该把上一个包的会话状态带过来。

  3. ⚠️ 关闭 checkpointer 必须在进程退出前调（aiosqlite 的连接是非守护线程，
     不关的话进程永远不退出 —— 旧 router.py 里记着这个坑，这里沿用）。
================================================================
"""

from __future__ import annotations

from app.config import settings
from app.kernel.graph import build_kernel_graph

#: 编译图缓存（异步 / 同步分开，见下）
_graph_async = None
_graph_sync = None
_checkpointer = None


async def get_checkpointer():
    """`AsyncSqliteSaver` 进程级单例（懒初始化）。"""
    global _checkpointer
    if _checkpointer is None:
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        path = _checkpoint_path()
        conn = await aiosqlite.connect(path)
        saver = AsyncSqliteSaver(conn)
        await saver.setup()
        _checkpointer = saver
    return _checkpointer


def _checkpoint_path() -> str:
    """checkpoint 库路径（按包隔离）。"""
    try:
        from app.packs.runtime import active_paths

        paths = active_paths(settings.VRSTAFF_DATA_DIR)
        return paths["checkpoint"]
    except Exception:
        # ⚠️ 兜底到机器级路径：包加载失败时也要能起进程
        #   （真正的包错误会在别处 fail fast，这里只保证 checkpointer 有地方写）。
        return settings.CHECKPOINT_DB_PATH


async def get_kernel_graph_async():
    """生产入口：编译带 checkpointer 的内核图。"""
    global _graph_async
    if _graph_async is None:
        cp = await get_checkpointer()
        _graph_async = build_kernel_graph(checkpointer=cp)
    return _graph_async


def get_kernel_graph():
    """同步获取编译图（无 checkpointer；仅测试用）。"""
    global _graph_sync
    if _graph_sync is None:
        _graph_sync = build_kernel_graph()
    return _graph_sync


def reset_graph_cache() -> None:
    """清掉缓存（测试用：换包/换替身后必须重建）。"""
    global _graph_async, _graph_sync, _checkpointer
    _graph_async = None
    _graph_sync = None
    _checkpointer = None


async def close_checkpointer() -> None:
    """关闭 checkpointer 的连接（进程退出前必须调）。"""
    global _checkpointer
    saver = _checkpointer
    _checkpointer = None
    if saver is None:
        return
    conn = getattr(saver, "conn", None)
    if conn is None:
        return
    try:
        await conn.close()
    except Exception:
        pass
