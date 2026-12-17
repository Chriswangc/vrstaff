"""
================================================================
模块名: backend/tests/test_checkpointer_pack_scope.py
作用: 会话记忆载体（PG checkpointer）的包前缀隔离守卫
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.4 —— checkpointer 迁 PG
设计思路:
  ⭐ 这条守卫守的是**切片 5.4 最核心的那条语义**:
     迁到单库之后, "切包读不到旧包的会话状态" 不再由"库文件路径不同"
     保证, 而是由 **thread_id 前缀** 保证。
     ⇒ 前缀一旦漏加/加错/重复加, 症状是"切包后还能看到上一个包的会话"
     —— 而这**没有任何报错**, 只是数据串了 ⇒ 必须有守卫钉住。
  分两层:
    · 纯函数层: 前缀的拼法、幂等性、config 改写
    · 真库层:   经 saver 写入的 checkpoint, 换前缀后**读不到**
================================================================
"""

from __future__ import annotations

import pytest
from app.agent.kernel.checkpointer import (
    PackScopedSaver,
    current_pack_scope,
    scope_thread_id,
)

# ------------------------------------------------------------------
# 纯函数层
# ------------------------------------------------------------------


def test_scope_thread_id_adds_pack_prefix():
    assert scope_thread_id("conv_1", "it_support") == "it_support:conv_1"


def test_scope_thread_id_is_idempotent():
    """⭐ 二次加前缀会变成 `it_support:it_support:conv_1` ⇒ 失配。"""
    once = scope_thread_id("conv_1", "it_support")
    assert scope_thread_id(once, "it_support") == once


def test_scope_thread_id_keeps_empty_thread_id():
    assert scope_thread_id("", "it_support") == ""


def test_scope_thread_id_uses_current_pack_by_default():
    scope = current_pack_scope()
    assert scope_thread_id("conv_1").startswith(f"{scope}:")


class _FakeSaver:
    """只记录调用, 不碰库 —— 用来验"config 被改写了"。"""

    def __init__(self) -> None:
        self.seen: list[dict] = []

    async def aget_tuple(self, config):
        self.seen.append(config)
        return None

    async def aput(self, config, checkpoint, metadata=None, new_versions=None):
        self.seen.append(config)
        return None

    async def aput_writes(self, config, writes, task_id, task_path=""):
        self.seen.append(config)
        return None

    async def alist(self, config=None, **kwargs):
        self.seen.append(config or {})
        return []

    async def adelete_thread(self, thread_id):
        self.seen.append({"thread_id": thread_id})
        return None


@pytest.mark.asyncio
async def test_scoped_saver_rewrites_thread_id_in_config():
    fake = _FakeSaver()
    saver = PackScopedSaver(fake, scope_fn=lambda: "it_support")
    await saver.aget_tuple({"configurable": {"thread_id": "conv_1"}})
    assert fake.seen[0]["configurable"]["thread_id"] == "it_support:conv_1"


@pytest.mark.asyncio
async def test_scoped_saver_keeps_other_config_keys():
    fake = _FakeSaver()
    saver = PackScopedSaver(fake, scope_fn=lambda: "it_support")
    await saver.aget_tuple(
        {"configurable": {"thread_id": "conv_1", "checkpoint_ns": ""}, "tags": ["x"]}
    )
    cfg = fake.seen[0]
    assert cfg["configurable"]["checkpoint_ns"] == ""
    assert cfg["tags"] == ["x"]


@pytest.mark.asyncio
async def test_scoped_saver_prefixes_delete_thread():
    """⭐ 删会话时必须连带删 checkpoint ⇒ 删除路径也要带前缀。"""
    fake = _FakeSaver()
    saver = PackScopedSaver(fake, scope_fn=lambda: "it_support")
    await saver.adelete_thread("conv_1")
    assert fake.seen[0]["thread_id"] == "it_support:conv_1"


# ------------------------------------------------------------------
# 真库层
# ------------------------------------------------------------------

pytestmark_pg = pytest.mark.pg


@pytest.mark.pg
@pytest.mark.asyncio
async def test_checkpoint_written_through_saver_is_scoped():
    """经 saver 写入的 checkpoint, 用**裸 thread_id** 读不到（只有带前缀的读得到）。"""
    import uuid

    from app.agent.kernel.checkpointer import get_pg_checkpointer
    from app.storage.pool import get_async_pool

    saver = await get_pg_checkpointer()
    raw = saver._saver  # noqa: SLF001 —— 测试里要看"没加前缀时读不到"

    from app.packs.runtime import active_pack_id

    thread_id = f"conv_{uuid.uuid4().hex[:10]}"
    scoped = f"{active_pack_id()}:{thread_id}"

    checkpoint = {
        "v": 1,
        "id": uuid.uuid4().hex,
        "ts": "2026-12-10T00:00:00+00:00",
        "channel_values": {},
        "channel_versions": {},
        "versions_seen": {},
        "pending_sends": [],
    }
    await saver.aput(
        {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}},
        checkpoint,
        {},
        {},
    )

    # 裸 thread_id 读不到（因为 saver 写的时候加了前缀）
    assert (
        await raw.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
        is None
    )
    # 带前缀读得到
    assert (
        await raw.aget_tuple({"configurable": {"thread_id": scoped, "checkpoint_ns": ""}})
        is not None
    )

    await saver.adelete_thread(thread_id)
    pool = await get_async_pool()
    assert (
        await raw.aget_tuple({"configurable": {"thread_id": scoped, "checkpoint_ns": ""}})
        is None
    )
    await pool.close()
