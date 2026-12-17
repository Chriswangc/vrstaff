"""
================================================================
守卫: 内核的**工具循环**真的能跑通（端到端 · 假 LLM）
================================================================
背景(规约决策 5 / 8 / 用户故事 23):
    agent 内部是「模型一步 ↔ 工具一步」的循环；
    工具预算触顶时**不报错、不静默截断**，而是让模型直接作答。

为什么这条必须是守卫:
    内核的其它守卫都是"零件级"的（形状、契约、条款）。
    这条是**装配级**的：它证明
        模型要调工具 → tools 节点执行 → 结果回到模型 → 模型收尾 → 合规层出场
    这条链真的接上了。
    ⇒ 零件都在但接错（路由指向空气、工具结果没回灌、最后一步绕过合规层），
      零件级守卫**一条都不会红**。

⚠️ 用**假 LLM 剧本**驱动，不打真实 API：
    结果确定、可离线跑，且能精确构造"第几次调用返回什么"。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _api():
    from app.agent.kernel import graph

    return graph


class _FakeLLM:
    """按剧本返回的假模型（记录调用次数）。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.bound_tools: list = []
        #: 每次调用的输入（按次序）
        self.payloads: list = []

    def bind_tools(self, tools):
        self.bound_tools = list(tools)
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


def _patch_retrieval(monkeypatch, entries=("支付网关有哪些核心功能？",)):
    """把检索换成确定性的假结果（不碰 Milvus）。"""
    import app.agent.kernel.knowledge as knowledge

    def _fake_search(question, *, permitted_doc_ids, top_k=5, max_chars=500):
        result = knowledge.SearchResult(
            entries=[
                knowledge.SearchEntry(
                    index=1,
                    source_id="pkg_it_support_doc_abcdef12_chunk_0",
                    title="支付网关",
                    content="支付网关的核心功能包括下单、支付回调与对账。",
                    doc_id="pkg_it_support_doc_abcdef12",
                )
            ],
            total_candidates=1,
        )
        return result

    monkeypatch.setattr(knowledge, "search_documents", _fake_search)


def _initial_state(question: str):
    from app.agent.kernel.state import create_kernel_state

    return create_kernel_state(question, conversation_id="t-1")


# ========== 性质 1: 工具循环 ==========


def test_tool_call_runs_then_model_answers(monkeypatch):
    """模型要工具 → 工具执行 → 结果回灌 → 模型收尾 → 合规层出场。"""
    from langchain_core.messages import AIMessage

    g = _api()
    _patch_retrieval(monkeypatch)

    first = AIMessage(
        content="",
        id="m1",
        tool_calls=[{
            "name": "knowledge_search",
            "args": {"query": "支付网关有哪些核心功能？"},
            "id": "call-1",
            "type": "tool_call",
        }],
    )
    second = AIMessage(content="支付网关的核心功能包括下单、支付回调与对账。[1]", id="m2")
    fake = _FakeLLM([first, second])
    _patch_llm(monkeypatch, fake)

    import asyncio

    graph = g.build_kernel_graph()
    out = asyncio.run(graph.ainvoke(_initial_state("支付网关有哪些核心功能？")))

    assert fake.calls == 2, f"应当是两轮模型调用，实际 {fake.calls}"
    assert out["tool_calls_count"] == 1, "工具调用计数没记上"
    assert out["tool_events"], "工具活动时间线是空的"
    names = [e["name"] for e in out["tool_events"]]
    assert "knowledge_search" in names, f"工具活动里没有 knowledge_search: {names}"
    stages = {e["stage"] for e in out["tool_events"]}
    assert {"tool_call", "tool_result"} <= stages, f"工具事件缺少阶段: {stages}"

    # 最终答案 = 模型的收尾答案 **加上** 合规层补的常驻条款
    final = out["messages"][-1].content
    assert "支付网关的核心功能" in final
    assert "仅作辅助参考" in final, "合规层没有出场 —— 答案绕过了 safety 节点"


def test_tool_result_is_fed_back_to_the_model(monkeypatch):
    """工具结果必须回到模型的输入里（否则模型看不到自己检索到了什么）。"""
    from langchain_core.messages import AIMessage

    g = _api()
    _patch_retrieval(monkeypatch)

    first = AIMessage(
        content="",
        id="m1",
        tool_calls=[{
            "name": "knowledge_search",
            "args": {"query": "支付网关"},
            "id": "call-1",
            "type": "tool_call",
        }],
    )
    second = AIMessage(content="好的。[1]", id="m2")
    fake = _FakeLLM([first, second])
    _patch_llm(monkeypatch, fake)

    import asyncio

    graph = g.build_kernel_graph()
    asyncio.run(graph.ainvoke(_initial_state("支付网关")))

    second_call_payload = fake.payloads[1]
    tool_messages = [m for m in second_call_payload if getattr(m, "type", "") == "tool"]
    assert tool_messages, "第二次模型调用的输入里没有工具消息"
    assert "支付网关的核心功能" in tool_messages[0].content, "工具结果没回灌给模型"


def test_tool_result_is_plain_text_not_a_message_repr(monkeypatch):
    """工具结果必须是**纯文本**，不能是 ToolMessage 的 repr。

    ⭐ 踩过的坑：`BaseTool.invoke` 收到 ToolCall 形态的入参时返回的是
       `ToolMessage` 对象，直接 `str()` 它 ⇒ 模型收到
       "content='[1] (标题) 正文' name='knowledge_search' tool_call_id='…'"。
       症状很隐蔽：检索照常命中、引用编号还在，但模型读起来多一层噪声，
       而且任何"答案里出现了工具名"的断言都会被这条 repr 污染。
    """
    from langchain_core.messages import AIMessage

    g = _api()
    _patch_retrieval(monkeypatch)

    first = AIMessage(
        content="",
        id="m1",
        tool_calls=[{
            "name": "knowledge_search",
            "args": {"query": "支付网关"},
            "id": "call-1",
            "type": "tool_call",
        }],
    )
    second = AIMessage(content="好的。[1]", id="m2")
    fake = _FakeLLM([first, second])
    _patch_llm(monkeypatch, fake)

    import asyncio

    graph = g.build_kernel_graph()
    out = asyncio.run(graph.ainvoke(_initial_state("支付网关")))

    tool_messages = [m for m in out["messages"] if getattr(m, "type", "") == "tool"]
    assert tool_messages
    content = tool_messages[0].content
    assert content.startswith("[1]"), f"工具结果不是纯正文，而是一段 repr：{content[:120]!r}"
    assert "tool_call_id=" not in content, "工具结果里混进了 ToolMessage 的 repr"


# ========== 性质 2: 工具预算 ==========


def test_tool_budget_exhaustion_stops_binding_tools(monkeypatch):
    """预算触顶 ⇒ **不再给模型绑工具**，并提示它立即作答。

    ⭐ 断言的是"不再绑工具"而不是"抛异常"：
       规约要求触顶时**不报错、不静默截断**，
       而是把决定权交回模型（提示里写明"请立即作答"）。
    """
    from langchain_core.messages import AIMessage

    g = _api()
    _patch_retrieval(monkeypatch)

    fake = _FakeLLM([AIMessage(content="最终答案。[1]", id="m2")])
    _patch_llm(monkeypatch, fake)

    from app.config import settings

    state = _initial_state("支付网关")
    state["tool_calls_count"] = int(settings.AGENT_MAX_TOOL_STEPS) + 1

    import asyncio

    graph = g.build_kernel_graph()
    out = asyncio.run(graph.ainvoke(state))

    assert fake.bound_tools == [], "预算触顶后仍然绑了工具"
    final = out["messages"][-1].content
    assert "预算" in final or "仅作辅助参考" in final


def test_unknown_tool_does_not_break_the_turn(monkeypatch):
    """模型调了不存在的工具 ⇒ 工具节点给出错误提示，**整轮不崩**。"""
    from langchain_core.messages import AIMessage

    g = _api()
    _patch_retrieval(monkeypatch)

    first = AIMessage(
        content="",
        id="m1",
        tool_calls=[{
            "name": "no_such_tool",
            "args": {},
            "id": "call-x",
            "type": "tool_call",
        }],
    )
    second = AIMessage(content="我不知道。[1]", id="m2")
    fake = _FakeLLM([first, second])
    _patch_llm(monkeypatch, fake)

    import asyncio

    graph = g.build_kernel_graph()
    out = asyncio.run(graph.ainvoke(_initial_state("随便")))

    tool_messages = [m for m in out["messages"] if getattr(m, "type", "") == "tool"]
    assert tool_messages, "未知工具没有留下工具消息"
    assert "TOOL_ERROR" in tool_messages[0].content
