"""
================================================================
模块名: app/agent/kernel/router.py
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
from app.agent.kernel.graph import build_kernel_graph

#: 编译图缓存（异步 / 同步分开，见下）
_graph_async = None
_graph_sync = None
_checkpointer = None


async def get_checkpointer():
    """PG 版 checkpointer 单例（懒初始化）。

    ⭐ 切片 5.4: 从 `AsyncSqliteSaver`（SQLite 文件）换成
       `AsyncPostgresSaver` + **包前缀**隔离（见 app/agent/kernel/checkpointer.py）。
       ⇒ 隔离语义与 SQLite 时代等价（切包后读不到旧包的会话状态），
         但实现从"每包一个文件"变成"单库 + thread_id 前缀"。
    """
    global _checkpointer
    if _checkpointer is None:
        from app.agent.kernel.checkpointer import get_pg_checkpointer

        _checkpointer = await get_pg_checkpointer()
    return _checkpointer


def _checkpoint_path() -> str:
    """checkpoint 库路径 —— **已随 SQLite 退役**（切片 5.4/5.5）。

    ⛔ checkpointer 现在落在 PostgreSQL 里，"库文件路径"这个概念不存在了。
       保留这个函数只为兼容仍在引用它的旧代码/测试；
       它**不再**是任何真实路径（返回空串 ⇒ 调用方拿不到路径就一定走不通）。
    """
    try:
        from app.packs.runtime import active_paths

        paths = active_paths(settings.VRSTAFF_DATA_DIR)
        return paths.get("checkpoint", "")
    except Exception:
        return ""


async def get_kernel_graph_async():
    """生产入口：编译带 checkpointer 的内核图。"""
    global _graph_async
    if _graph_async is None:
        cp = await get_checkpointer()
        _graph_async = build_kernel_graph(checkpointer=cp)
    return _graph_async


async def get_kernel_graph_for(checkpointer=None):
    """按调用方持有的 checkpointer 取图：命中异步单例 ⇒ 复用缓存图。

    - 传入的就是单例 checkpointer（生产路径 `await get_checkpointer()` 拿到的那份）
      ⇒ 复用 `get_kernel_graph_async()` 的编译缓存，避免每次运行重建图；
    - 其他显式 checkpointer（测试夹具 / 自定义 saver）⇒ 临时构建；
    - None ⇒ 无 checkpointer 图（测试用）。
    """
    if checkpointer is not None and checkpointer is _checkpointer:
        return await get_kernel_graph_async()
    return build_kernel_graph(checkpointer=checkpointer)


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
    """释放 checkpointer 单例（进程退出前必须调）。

    ⚠️ PG 时代**不需要**在这里关连接: saver 持有的是**连接池**，
       池的关闭是 `await app.storage.pool.close_async_pool()`
       （SQLite 时代 saver.conn 是 aiosqlite 连接, 不关进程永远不退出 ——
        那个坑在 PG 时代不存在了, 但池仍然必须关）。
    """
    global _checkpointer
    _checkpointer = None
    try:
        from app.agent.kernel.checkpointer import reset_checkpointer_cache

        reset_checkpointer_cache()
    except Exception:  # noqa: BLE001 —— 退出路径不该盖掉真正的退出原因
        pass
