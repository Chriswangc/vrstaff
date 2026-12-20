"""
=============================================================
守卫: `ask_user` 的**中断 → 恢复**轮必须真的能走通
=============================================================

⭐ 为什么这条必须**实测**（切片 1.7 的最后一块）

    内核的 `ask_user` 工具在 **tools 节点里**调 `interrupt()`：
    图在那一轮**挂起** → 对话接口下发 `interrupt` 事件（追问）→
    用户下一条消息用 `Command(resume=...)` 恢复 → 图从 tools 节点继续。

    ⚠️ 这条路径有三个地方可能**静默失效**，症状都不是报错：
      ① 恢复时 `interrupt()` 返回值没回到工具 ⇒ 模型拿不到用户回复；
      ② 恢复轮的 checkpoint 读不到挂起态 ⇒ 走了「新一轮」而不是「恢复」；
      ③ SSE 的 `interrupt` 事件载荷形状变了 ⇒ 前端收不到追问。

    ⇒ 三段分别钉住：**内核层**（中断与恢复）、**接口层**（SSE 载荷）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class _FakeLLM:
    """按剧本返回的假模型：第一次要 `ask_user`，恢复后给最终答案。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.payloads: list = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.calls += 1
        self.payloads.append(list(messages))
        if not self.responses:
            raise AssertionError(f"假 LLM 的剧本用完了（第 {self.calls} 次调用）")
        return self.responses.pop(0)


def _patch_llm(monkeypatch, fake):
    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: fake)


def _ask_user_response(question: str):
    from langchain_core.messages import AIMessage

    return AIMessage(
        content="",
        tool_calls=[
            {"name": "ask_user", "args": {"question": question}, "id": "call_ask_1"}
        ],
    )


def _final_response(text: str):
    from langchain_core.messages import AIMessage

    return AIMessage(content=text)


def _initial_state(question: str):
    from app.agent.kernel.state import create_kernel_state

    return create_kernel_state(
        user_message=question,
        conversation_id="conv-interrupt",
        turn_count=1,
    )


def _graph_with_checkpointer():
    from app.agent.kernel.graph import build_kernel_graph
    from langgraph.checkpoint.memory import MemorySaver

    return build_kernel_graph(checkpointer=MemorySaver())


# ------------------------------------------------------------
# 内核层：中断 → 恢复
# ------------------------------------------------------------


@pytest.mark.asyncio
async def test_ask_user_pauses_the_graph_with_the_question(monkeypatch):
    """⭐ 第一次调用 `ask_user` ⇒ 图**挂起**，挂起载荷里是那句追问。"""
    fake = _FakeLLM([_ask_user_response("是哪个系统在报错？")])
    _patch_llm(monkeypatch, fake)

    graph = _graph_with_checkpointer()
    config = {"configurable": {"thread_id": "t-interrupt-1"}}

    await graph.ainvoke(_initial_state("报错了"), config)

    snapshot = await graph.aget_state(config)
    assert snapshot.next, "图没有挂起 ⇒ ask_user 的 interrupt 没生效"

    interrupts = []
    for task in snapshot.tasks or []:
        for intr in getattr(task, "interrupts", None) or []:
            interrupts.append(getattr(intr, "value", None))
    assert interrupts, f"挂起态里没有 interrupt 载荷: {snapshot.next}"
    assert interrupts[0] == {"question": "是哪个系统在报错？"}, interrupts[0]


@pytest.mark.asyncio
async def test_resume_feeds_the_user_reply_back_to_the_model(monkeypatch):
    """⭐ 恢复轮：`interrupt()` 的返回值要回到工具结果里，并被模型看到。"""
    fake = _FakeLLM(
        [_ask_user_response("是哪个系统在报错？"), _final_response("是支付网关，按 ERR-5001 处理。")]
    )
    _patch_llm(monkeypatch, fake)

    graph = _graph_with_checkpointer()
    config = {"configurable": {"thread_id": "t-interrupt-2"}}

    await graph.ainvoke(_initial_state("报错了"), config)

    from langgraph.types import Command

    out = await graph.ainvoke(Command(resume="支付网关"), config)

    messages = out["messages"]
    tool_texts = [
        getattr(m, "content", "")
        for m in messages
        if getattr(m, "type", "") == "tool"
    ]
    assert any("支付网关" in t for t in tool_texts), (
        f"用户的回复没有回到工具结果里: {tool_texts}"
    )
    # 最终答案在最后一条消息里（合规层原地替换 ⇒ 同一个 id）
    assert "ERR-5001" in getattr(messages[-1], "content", ""), messages[-1]
    assert fake.calls == 2, f"模型应被调用两次（追问 + 收尾）, 实际 {fake.calls}"


# ------------------------------------------------------------
# 接口层：SSE 的 interrupt 事件
# ------------------------------------------------------------


@pytest.mark.asyncio
async def test_chat_stream_emits_the_interrupt_question(monkeypatch):
    """⭐ 对话接口必须把那句追问作为 `interrupt` 事件下发。"""
    import json

    from app.modules.chat import router as chat_mod

    fake = _FakeLLM([_ask_user_response("是哪个系统在报错？")])
    _patch_llm(monkeypatch, fake)

    graph = _graph_with_checkpointer()
    monkeypatch.setattr(chat_mod, "_get_graph_for_stream", lambda: _ready(graph))

    chunks: list[str] = []

    async def _drive():
        async for c in chat_mod._stream_response("报错了", "conv-interrupt"):
            chunks.append(c if isinstance(c, str) else str(c))

    await _drive()

    events = [
        json.loads(line[6:])
        for line in "".join(chunks).splitlines()
        if line.startswith("data: ")
    ]
    interrupts = [e for e in events if e.get("type") == "interrupt"]
    assert interrupts, f"没有 interrupt 事件, 实际: {sorted({e.get('type') for e in events})}"
    assert interrupts[0]["question"] == "是哪个系统在报错？", interrupts[0]


async def _ready(graph):
    return graph
