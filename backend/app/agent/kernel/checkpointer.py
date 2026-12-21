"""
================================================================
模块名: app/agent/kernel/checkpointer.py
作用: PostgreSQL 版会话记忆载体（AsyncPostgresSaver + 包前缀隔离）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.4 —— checkpointer 迁 PG
设计思路:
  1. 为什么单独一个模块而不是直接写在 router.py 里?
     → checkpointer 有**三件事**缠在一起: ① 连接池 ② 包前缀隔离
       ③ saver 生命周期。塞进 router.py 会让 router 同时管"图缓存"
       和"存储命名空间"，而这两件事的失效原因完全不同。
  2. ⭐ 为什么用**包前缀**而不是"每个包一个库"?
     → 切片 5 的总体决定是**单库 + pack_id 列**。checkpointer 的表是
       **库级共享**的（langgraph 自己定义 schema），我们改不了它的表结构
       ⇒ 只能把 pack_id 编码进 **thread_id**：`{pack_id}:{conversation_id}`。
       效果与 SQLite 时代"每包一个 checkpoint 文件"等价:
       切包后旧包的会话状态**读不到**（不是"读得到但不该读到"）。
  3. 为什么前缀加在**saver 层**而不是调用点?
     → 调用点有 4 处以上（chat 进图、conversation 删会话时的 adelete_thread、
       列表接口的 aget_state…）。前缀加在调用点 = 每处都要记得加，
       漏一处 ⇒ "删会话没删干净 checkpoint"这种**只在特定路径出现**的 bug。
       加在 saver 层 ⇒ 调用点**一个字都不改**，前缀永远一致。
  4. ⚠️ 为什么 checkpoint 的表**不**由 Alembic 建？
     → 这四张表（checkpoints / checkpoint_blobs / checkpoint_writes /
       checkpoint_migrations）的 DDL 属于 **langgraph-checkpoint-postgres
       这个库的版本**（它内部按 MIGRATIONS 列表逐条升级，还用
       CREATE INDEX CONCURRENTLY —— Alembic 的事务块里跑不了）。
       我们把它**照抄**进 Alembic，等于把某个版本的 DDL 冻结下来：
       库一升级，schema 就对不上，而错配的报错在现场很难看懂。
       ⇒ 决定：**库自己 setup()，Alembic 只管我们自己的表**。
       （这是对「Alembic 是唯一真相源」的一处**有意偏离**，已记在
        docs/baseline/slice5-3-migration-notes.md 与切片台账里。）
  5. 为什么前缀在**每次调用时**现算，而不是构造时定死?
     → 激活包是运行期可变的（app/packs/runtime.py）。现算 ⇒ 切包后
       立刻读写新命名空间，旧命名空间自然变成"不可达"。
       构造时定死 ⇒ 切包后仍写进旧包的空间 ⇒ 隔离形同虚设。
抽象映射:
  AsyncSqliteSaver(conn=aiosqlite 连接到 <root>/sqlite/checkpoints.db)
    ≈ AsyncPostgresSaver(conn=异步连接池) + PackScopedSaver
运行方式:
  from app.agent.kernel.checkpointer import get_pg_checkpointer
  saver = await get_pg_checkpointer()
================================================================
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple

#: 线程 id 前缀分隔符（`{pack_id}:{conversation_id}`）
PACK_SCOPE_SEP = ":"


def current_pack_scope() -> str:
    """当前激活包的 id（前缀的第一段）。

    ⚠️ 兜底: 包加载失败时也要能起进程 —— 真正的包错误会在别处
       fail fast（loader 字段级校验不一致 = 拒绝加载），
       这里只保证 checkpointer 有地方写。
    """
    try:
        from app.packs.runtime import active_pack_id

        return str(active_pack_id())
    except Exception:  # noqa: BLE001 —— 兜底不是静默降级，见 docstring 第 5 条
        return "unknown"


def scope_thread_id(thread_id: str, pack_id: str | None = None) -> str:
    """给 thread_id 加上包前缀。

    ⭐ 幂等: 已经带前缀的**不再重复加** —— 否则二次调用会变成
       `it_support:it_support:conv_1`，而那会让"按前缀过滤"的查询失配。
    """
    if not thread_id:
        return thread_id
    scope = pack_id if pack_id is not None else current_pack_scope()
    prefix = f"{scope}{PACK_SCOPE_SEP}"
    if thread_id.startswith(prefix):
        return thread_id
    return prefix + thread_id


class PackScopedSaver(BaseCheckpointSaver[str]):
    """给 thread_id 加包前缀的 saver 包装（其余行为全部透传给真 saver）。

    ⭐ 为什么继承 `BaseCheckpointSaver` 而不是裸对象?
       → LangGraph 内部有 `isinstance(checkpointer, BaseCheckpointSaver)`
         之类的判断（不同版本位置不同）⇒ 继承它最省心，
         而 `aget` / `aget_tuple` 这些公共逻辑由基类兜住。
    """

    def __init__(self, saver: Any, scope_fn: Callable[[], str] | None = None) -> None:
        self._saver = saver
        self._scope_fn = scope_fn or current_pack_scope

    # -- 内部: 改写 config --
    def _scoped_config(self, config: Any) -> Any:
        """把 config 里的 thread_id 加上包前缀。"""
        if not config:
            return config
        configurable = dict(config.get("configurable") or {})
        thread_id = configurable.get("thread_id")
        if thread_id is not None:
            configurable["thread_id"] = scope_thread_id(str(thread_id), self._scope_fn())
        return {**config, "configurable": configurable}

    # -- BaseCheckpointSaver 的四个必实现方法 --
    async def aget_tuple(self, config: Any) -> Any:
        return await self._saver.aget_tuple(self._scoped_config(config))

    async def aput(
        self,
        config: Any,
        checkpoint: Any,
        metadata: Any = None,
        new_versions: Any = None,
    ) -> Any:
        return await self._saver.aput(
            self._scoped_config(config), checkpoint, metadata, new_versions
        )

    async def aput_writes(
        self, config: Any, writes: Any, task_id: str, task_path: str = ""
    ) -> Any:
        return await self._saver.aput_writes(
            self._scoped_config(config), writes, task_id, task_path
        )

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,  # noqa: A002 - 与基类签名逐字一致
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        async for item in self._saver.alist(
            self._scoped_config(config) if config else None,
            filter=filter,
            before=before,
            limit=limit,
        ):
            yield item

    # -- 线程级删除（删会话时必须连带删 checkpoint）--
    async def adelete_thread(self, thread_id: str) -> Any:
        return await self._saver.adelete_thread(scope_thread_id(thread_id, self._scope_fn()))

    # -- 其余属性透传（serde / conn / put 等）--
    def __getattr__(self, name: str) -> Any:
        # ⚠️ `self._saver` 一定在 __dict__ 里（__init__ 先设），
        #   但万一在 __init__ 之前就访问到（反序列化等），会无限递归 ⇒ 加这道闸。
        if name == "_saver":
            raise AttributeError(name)
        return getattr(self.__dict__["_saver"], name)


async def get_pg_checkpointer() -> PackScopedSaver:
    """PG 版 checkpointer（进程级单例，懒初始化）。

    ⚠️ `saver.setup()` 是**幂等**的（内部按 checkpoint_migrations 记账），
       每次启动调一次即可，不需要额外判断表在不在。
    ⚠️ ⭐ saver 与**池**是绑定的: 池被关掉（应用 lifespan 退出）或被换掉
       （事件循环换了 ⇒ 池重建）之后, 缓存里的 saver 还攥着旧池 ⇒
       `PoolClosed: the pool ... is already closed`。
       ⇒ 这里比对「当前池」与「saver 用的池」, 不是同一个就重建 saver。
    """
    global _saver, _saver_pool
    from app.storage.pool import get_async_pool

    pool = await get_async_pool()
    if _saver is not None and _saver_pool is not pool:
        _saver = None
    if _saver is None:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        raw = AsyncPostgresSaver(conn=cast(Any, pool))
        await raw.setup()
        _saver = PackScopedSaver(raw)
        _saver_pool = pool
    return _saver


#: 进程级单例（**不是**池级 —— saver 持有池, 池由 app/storage/pool.py 管）
_saver: PackScopedSaver | None = None

#: ⭐ saver 用的那个池 —— 池被换掉时据此判断 saver 是否过期
_saver_pool: Any | None = None


def reset_checkpointer_cache() -> None:
    """清掉单例（测试用：换包 / 换替身后必须重建）。"""
    global _saver, _saver_pool
    _saver = None
    _saver_pool = None
