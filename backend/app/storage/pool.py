"""
================================================================
模块名: app/storage/pool.py
作用: PostgreSQL 连接池工厂（同步业务池 + 异步 checkpointer 池）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §目标架构 —— app/storage/ 是新的存储收口点
设计思路:
  1. 为什么两个池而不是一个?
     → 业务侧沿用**同步**驱动（现有 54 处 sqlite3 调用点是最小改造面）;
       而 AsyncPostgresSaver 读 checkpoint 行时**按列名取值**, 要求行工厂是
       dict_row; 业务侧大量代码按**下标**取（cur.fetchone()[0]）。
       一个池只有一个行工厂 ⇒ 分池, 两边各自配置、互不牵连。
  2. 为什么懒建 + 进程级单例?
     → import 期不碰网络（模块可能在 CLI / 单测 / lifespan 之前被 import）;
       连接建立有 TLS + 认证开销, 每次调用新建连接会很快打满
       PG 默认 max_connections=100。
  3. 为什么 open(wait=True)?
     → 建池时**立刻**把 min_size 条连接建起来: 连不上就在这里炸,
       而不是等到第一个业务请求才失败（那时的报错点离根因很远）。
  4. 为什么异步池镜像官方的 from_conn_string 参数?
     → langgraph 的 AsyncPostgresSaver.from_conn_string 用
       (autocommit=True, prepare_threshold=0, row_factory=dict_row)。
       我们自己建池时**逐字对齐**这三项 —— 官方路径与我们的路径
       行为一致, 避免"官方能跑, 自建池跑不通"这一类难查的分叉。
抽象映射:
  get_pool().connection()  ≈  原来每处 sqlite3.connect(...) 的位置（统一收口）
  transaction() 里的 conn.transaction() ≈ sqlite3 的**隐式**事务（此处显式化）
运行方式:
  from app.storage import transaction
  with transaction() as cur:
      cur.execute("SELECT 1")
================================================================
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, ConnectionPool

from app.config import settings

#: ⭐ 池的"锚"所在的**合成模块名** —— 它不在 `app.*` 命名空间下,
#:   所以 tests/conftest.py 的 `_reset_app_modules`（每个测试前后清空
#:   sys.modules 里的 app.*）**不会**把它清掉 ⇒ 池能跨模块重置存活。
#:
#:   为什么必须这样: 若池只活在 `app.storage.pool` 的模块变量里, 每换一个用例
#:   本模块就被重新 import ⇒ 新建一个池、旧池没人关 ⇒ 跑几百个用例就把 PG 的
#:   max_connections(100) 打满（症状: `sorry, too many clients already`,
#:   且**只在批量跑时出现**, 单跑一个文件永远是绿的 ⇒ 极难定位）。
#:   详见 get_pool 的 docstring。
_POOL_REGISTRY_KEY = "vrstaff_pg_pool_registry"


def _registry():
    """取（或建）池的注册表模块。

    ⚠️ 用 `sys.modules` 里一个**合成模块**当锚, 而不是新建一个文件:
       → 新文件要能被 import, 就得保证它在 sys.path 上 ⇒ 引入新的路径依赖
         （探针的隔离副本、CGI 式启动、某些部署形态都会踩到）;
       → sys.modules 里的合成模块**不依赖路径**, 也不受 app.* 清理影响。
    """
    import sys
    import types

    mod: Any = sys.modules.get(_POOL_REGISTRY_KEY)
    if mod is None:
        mod = types.ModuleType(_POOL_REGISTRY_KEY)
        mod.sync_pool = None
        mod.async_pool = None
        sys.modules[_POOL_REGISTRY_KEY] = mod
    return mod

#: 同步业务池（进程级单例）
_sync_pool: ConnectionPool | None = None
#: 异步 checkpointer 池（进程级单例）
_async_pool: AsyncConnectionPool | None = None
#: 建池是**有副作用**的（会真连库）⇒ 双检锁, 防止并发建出两个池
_lock = threading.Lock()
#: ⚠️ 异步池必须用 **asyncio.Lock** —— threading.Lock 不支持 `async with`
#:   （真踩过: '\_thread.lock' object does not support the asynchronous
#:   context manager protocol ⇒ 池根本建不起来）。
_async_lock = asyncio.Lock()


def get_pool() -> ConnectionPool:
    """同步业务连接池（懒建 + 单例）。

    ⚠️ 首次调用会**真连库**; 连不上会抛异常（不降级、不静默）。
    纪律: 存储层不可用必须显式报错 —— 上层才有资格决定"整体不可用"。
    """
    existing = _registry().sync_pool
    if existing is not None:
        return existing
    global _sync_pool
    if _sync_pool is None:
        with _lock:
            if _sync_pool is None:
                pool = ConnectionPool(
                    settings.PG_DSN,
                    min_size=settings.PG_POOL_MIN,
                    max_size=settings.PG_POOL_MAX,
                    open=False,
                    # ⭐ 业务侧默认 autocommit=False: 事务边界由调用点**显式**给出
                    #   （app/storage/tx.py::transaction）, 杜绝"忘了 commit"这类
                    #   sqlite3 时代被隐式事务掩盖的错误。
                    kwargs={"autocommit": False},
                )
                # wait=True: 建池即建连接 —— 连不上当场炸, 不拖到请求期
                pool.open(wait=True)
                _sync_pool = pool
                _registry().sync_pool = pool
    return _sync_pool


def _pool_loop(pool: AsyncConnectionPool) -> asyncio.AbstractEventLoop | None:
    """取池**绑定的**事件循环（没有则 None）。

    ⚠️ 为什么需要它: psycopg_pool 的 `asyncio.Lock` 在**第一次使用**时
       绑定到当时的 running loop（Python 3.10+ 的 `_LoopBoundMixin`）。
       ⇒ 一个在 loop A 里建起来的池, 在 loop B 里用 ⇒ 报
       "is bound to a different event loop"。
       测试里 `asyncio.run(...)` 每条用例一个新 loop ⇒ 必须能识别"池已过期"。

    ⚠️ 取 loop 的优先级: **worker 任务**（池一 open 就建好, 最可靠）
       → 锁的 `_loop`（可能还没绑）。
    """
    for worker in getattr(pool, "_workers", None) or []:
        try:
            return worker.get_loop()
        except Exception:  # noqa: BLE001 —— 取不到就换下一个来源
            continue
    lock = getattr(pool, "_lock", None)
    return getattr(lock, "_loop", None)


def _pool_is_usable(pool: AsyncConnectionPool, running: asyncio.AbstractEventLoop) -> bool:
    """这个池还能在当前 loop 里用吗？"""
    if getattr(pool, "_closed", True):
        return False
    bound = _pool_loop(pool)
    return bound is None or bound is running


async def get_async_pool() -> AsyncConnectionPool:
    """异步连接池（checkpointer 用; 懒建 + 单例）。

    ⚠️ 行工厂必须是 dict_row —— AsyncPostgresSaver 按**列名**读 checkpoint 行
       （它内部 `conn.cursor(binary=True, row_factory=dict_row)`）,
       行工厂不对 ⇒ saver 读到的全是键名异常的 dict, 表现为"记忆写进去读不出来"。
    ⚠️ autocommit=True / prepare_threshold=0 与官方 from_conn_string 逐字一致
       （见模块 docstring 第 4 条）。
    ⚠️ ⭐ **池是有生命周期的**: 关过的池、绑在**别的**事件循环上的池都不能复用
       （真踩过: 应用 lifespan 退出时关了池, 而 checkpointer 单例还攥着它 ⇒
       下一条用例拿到的 saver 直接 `PoolClosed: pool is already closed`）。
       ⇒ 这里做**可用性判定**, 不可用就重建。
    """
    running = asyncio.get_running_loop()
    global _async_pool
    existing = _registry().async_pool
    if existing is not None:
        if _pool_is_usable(existing, running):
            return existing
        # ⚠️ 旧池可能绑在**已关闭**的 loop 上 ⇒ 不能在当前 loop 里 await close()
        #   （会抛, 但不影响正确性 ⇒ 只尽力关, 关不掉就放着让 PG 侧回收）。
        try:
            await existing.close()
        except Exception:  # noqa: BLE001 —— 关不掉不是致命错误
            pass
        _registry().async_pool = None
        _async_pool = None
    if _async_pool is None:
        async with _async_lock:
            if _async_pool is None:
                pool = AsyncConnectionPool(
                    settings.PG_DSN,
                    min_size=settings.PG_POOL_MIN,
                    max_size=settings.PG_POOL_MAX,
                    open=False,
                    kwargs={
                        "autocommit": True,
                        "prepare_threshold": 0,
                        "row_factory": dict_row,
                    },
                )
                await pool.open(wait=True)
                _async_pool = pool
                _registry().async_pool = pool
    return _async_pool


def close_pools() -> None:
    """关闭**同步**池（进程退出前调）。

    ⚠️ 同步池的 close() 是阻塞的 —— 必须在**退出路径**里调,
       不能放在请求处理中。
    ⚠️ 异步池不在这里关: 它的 close 是协程, 而本函数是同步的 ——
       提前把 `_async_pool` 置空会让 close_async_pool() **关不到它**
       （真踩过: 池泄漏 ⇒ PG 侧 idle in transaction 堆积）。
       ⇒ 异步池由 `await close_async_pool()` 负责。
    """
    global _sync_pool
    sync_pool, _sync_pool = _sync_pool, None
    _registry().sync_pool = None
    if sync_pool is not None:
        try:
            sync_pool.close()
        except Exception:  # noqa: BLE001 —— 退出路径上的异常不该盖掉真正的退出原因
            pass


async def close_async_pool() -> None:
    """关闭异步池（进程退出前 await 它）。"""
    global _async_pool
    pool, _async_pool = _async_pool, None
    _registry().async_pool = None
    if pool is not None:
        try:
            await pool.close()
        except Exception:  # noqa: BLE001
            pass
