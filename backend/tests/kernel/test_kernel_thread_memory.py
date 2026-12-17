"""
================================================================
守卫: 多轮记忆（thread_id 隔离 + checkpoint 持久化）必须真的生效
================================================================

来源（迁移）:
    旧守卫 `tests/test_graph_router.py::test_build_supervisor_graph_with_checkpointer_persists_messages`
    （切片 1 随旧编排删除）。
    不变量本身**没有**随功能消失 —— 新内核仍用
    `AsyncPostgresSaver`（`app/agent/kernel/router.py` → `app/agent/kernel/checkpointer.py`），
    `thread_id = conversation_id`（PG 时代 saver 层会自动加包前缀）。

为什么这条必须存在:
    "多轮记忆静默失效"是本项目最贵的一类 bug：**没有任何报错**，
    只是模型突然"忘了"上一轮说过什么。
    两条最常见的成因都已被守卫钉住：
      ① 生产图挂了**裸图**（同步路径抢先建好缓存）⇒ 没有 checkpointer
         （另见 `tests/kernel/test_kernel_router_cache_separation.py`）
      ② thread_id 传错 / 恒定 ⇒ 所有会话共用一份状态，互相污染

⭐ 这里守的是**运行期**事实（真的 invoke、真的 checkpoint 落库），
   不是"配置看起来对"。

⚠️ 用假 LLM（不打网络、不花钱）：本守卫只关心"消息有没有进上下文 /
   有没有落进 checkpoint"，不关心模型答得好不好。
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


class _RecordingLLM:
    """记录每次收到的消息（用来证明"上一轮真的进了上下文"）。"""

    def __init__(self) -> None:
        self.payloads: list[list] = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        from langchain_core.messages import AIMessage

        self.payloads.append(list(messages))
        return AIMessage(content="这是本轮答案")


@pytest.fixture()
def memory_env(monkeypatch, tmp_path):
    """隔离的数据根 + 假 LLM + 真实 PG checkpointer 图。

    ⚠️ 切片 5.4：checkpoint 现在落在 **PostgreSQL**（测试库 `vrstaff_test`，
       由 tests/conftest.py 统一指过去）⇒ 隔离靠**换库**，不再靠数据根。
       这里仍然把数据根指到 tmp_path —— 因为 BM25 索引等**词法路**资产
       还在数据根下。
    """
    import app.utils.llm as llm_mod

    fake = _RecordingLLM()
    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: fake)

    from app.config import settings
    from app.agent.kernel import router
    from app.packs.runtime import active_pack_id
    from app.packs.storage import ensure_pack_dirs

    monkeypatch.setattr(settings, "VRSTAFF_DATA_DIR", str(tmp_path))
    ensure_pack_dirs(settings.VRSTAFF_DATA_DIR, active_pack_id())
    router.reset_graph_cache()
    yield router, fake

    async def _close():
        await router.close_checkpointer()

    asyncio.run(_close())
    router.reset_graph_cache()


def _state(question: str, conversation_id: str):
    from app.agent.kernel.state import create_kernel_state

    return create_kernel_state(question, conversation_id=conversation_id, turn_count=1)


def _texts(payload) -> list[str]:
    out: list[str] = []
    for msg in payload:
        content = getattr(msg, "content", "")
        if isinstance(content, str):
            out.append(content)
    return out


@pytest.mark.asyncio
async def test_same_thread_remembers_the_previous_turn(memory_env):
    """⭐ 同 thread_id 的第二轮：上一轮的问题**既进了模型上下文，也进了 checkpoint**。"""
    router, fake = memory_env
    graph = await router.get_kernel_graph_async()
    config = {"configurable": {"thread_id": "conv-mem-1"}}

    await graph.ainvoke(_state("第一轮问题", "conv-mem-1"), config)
    out = await graph.ainvoke(_state("第二轮问题", "conv-mem-1"), config)

    # (1) 模型上下文里看得到上一轮
    assert len(fake.payloads) >= 2, f"模型只被调了 {len(fake.payloads)} 次"
    second_turn_text = " ".join(_texts(fake.payloads[-1]))
    assert "第一轮问题" in second_turn_text, (
        f"第二轮的上下文里没有第一轮的问题 —— 多轮记忆失效: {second_turn_text[:200]}"
    )

    # (2) checkpoint 里的消息链含两轮
    contents = [str(getattr(m, "content", "")) for m in out["messages"]]
    assert any("第一轮问题" in c for c in contents), contents
    assert any("第二轮问题" in c for c in contents), contents


@pytest.mark.asyncio
async def test_different_threads_do_not_leak(memory_env):
    """⭐ 不同 thread_id（= 不同会话）之间**互不可见**。

    症状若是"串味"，用户看到的是上一个会话的内容 —— 那比"失忆"更严重。
    """
    router, fake = memory_env
    graph = await router.get_kernel_graph_async()

    await graph.ainvoke(
        _state("甲会话的机密内容", "conv-mem-a"),
        {"configurable": {"thread_id": "conv-mem-a"}},
    )
    await graph.ainvoke(
        _state("乙会话的问题", "conv-mem-b"),
        {"configurable": {"thread_id": "conv-mem-b"}},
    )

    last_payload = " ".join(_texts(fake.payloads[-1]))
    assert "甲会话的机密内容" not in last_payload, (
        "乙会话的上下文里出现了甲会话的内容 —— 会话之间串味了"
    )


@pytest.mark.asyncio
async def test_state_snapshot_is_persisted_for_the_thread(memory_env):
    """⭐ checkpoint 真的落了库（不是只在内存里转了一圈）。

    ⭐ 为什么这条不是"多此一举": checkpoint 落盘如果指错了地方
    （PG 时代 = 写到了另一个库 / 建表失败被吞），失败方式是**静默降级**
    ——用完内存里的状态就扔，进程重启后多轮记忆全丢。
    这里直接查**真 PG** 里的 checkpoint 行数。
    """
    router, _fake = memory_env
    graph = await router.get_kernel_graph_async()
    config = {"configurable": {"thread_id": "conv-mem-c"}}

    await graph.ainvoke(_state("要记住的一句", "conv-mem-c"), config)

    from app.agent.kernel.checkpointer import current_pack_scope, scope_thread_id
    from app.storage import dbx

    scoped = scope_thread_id("conv-mem-c", current_pack_scope())
    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT count(*) FROM checkpoints WHERE thread_id = ?", (scoped,)
        ).fetchall()
        count = int(rows[0][0]) if rows else 0
    finally:
        conn.rollback()
        conn.close()
    assert count > 0, f"PG 里 thread_id={scoped!r} 没有任何 checkpoint 行 —— 没有落库"

    snapshot = await graph.aget_state(config)
    contents = [str(getattr(m, "content", "")) for m in (snapshot.values or {}).get("messages", [])]
    assert any("要记住的一句" in c for c in contents), contents
