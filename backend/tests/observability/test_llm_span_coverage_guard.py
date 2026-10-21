"""
================================================================
测试: LLM 级 trace span 覆盖率守卫
对应: app/observability/tracer.py + app/utils/llm.py::chat_invoke
================================================================

⭐ 这条守卫守的是**生产实测出来的那条真缺陷** (2026-10-21):

    生产库 C:/vrstaff-data/sqlite/conversations.db 里 agent_traces 有
    **691 个 node span**, 但真实 llm span 只有 **1 个** ——
    同期有 253 次 intent_recognition 节点执行, 每次都含一次 LLM 调用。

根因不是"回调没下沉"(回调确实下沉了, 探针 [A] 抓到了 chat_model_start),
而是: **langchain-core 1.6 把 LLM 调用的结束事件派发到 `on_llm_end`**,
而旧实现只写了已废弃的 `on_chat_model_end` → `self._open[run_id]`
永远弹不出来 → 一条 llm span 都不写。

⚠️ 为什么这类缺陷特别难被发现: 每一层自检都是绿的 ——
  - 节点 span 正常写 (所以"可观测有数据")
  - 回调确实收到了事件 (所以"回调链路没问题")
  - 大盘接口正常返回 (所以"功能正常")
  唯一露馅的地方是"llm span 数量"这个**没人断言**的数字。

所以本文件断言的正是那个没人断言的数字, 而且在**真实图路径**上断言
(不是直接调函数 —— 直接调能绿不代表图节点里能绿)。
"""

import sqlite3
from typing import Annotated, TypedDict

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


class _FakeChatModel(BaseChatModel):
    """最小假模型: 不联网, 但能被图节点直接 invoke。"""

    model_config = {"arbitrary_types_allowed": True}

    content: str = "pong"

    @property
    def _llm_type(self) -> str:
        return "guard-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=self.content))]
        )


class _State(TypedDict):
    messages: Annotated[list, add_messages]
    out: str


@pytest.fixture
def trace_db(tmp_path):
    p = tmp_path / "trace_guard.db"
    yield str(p)


def _rows(db_path: str) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT kind, name, run_id, status FROM agent_traces"
            ).fetchall()
        ]
    finally:
        conn.close()


# ============================================================
# T1: ⭐ 真实图路径 — 一次调用一行 llm span, 且与节点 span 同 run
# ============================================================

def test_graph_node_llm_call_writes_exactly_one_llm_span(trace_db):
    """图节点里调 chat_invoke → 恰好 1 行 llm span, 且与 node span 同 run_id。

    ⚠️ 必须断言 **run_id 相同**: 只断言"有一行 llm span"是不够的 ——
       写到另一个 run 里的话, 大盘按 run 聚合时 LLM 与节点对不上号,
       "LLM 覆盖率"这个指标仍然是假的 (这正是探针 [E] 抓到的问题)。
    """
    from app.observability.tracer import TraceCallbackHandler
    from app.utils.llm import chat_invoke

    handler = TraceCallbackHandler(thread_id="guard_t1", db_path=trace_db)

    def _node(state: _State) -> dict:
        llm = _FakeChatModel()
        resp = chat_invoke(llm, [HumanMessage(content="hi")], node="guard_node")
        return {"out": resp.content}

    workflow = StateGraph(_State)
    workflow.add_node("guard_node", _node)
    workflow.set_entry_point("guard_node")
    workflow.add_edge("guard_node", END)
    graph = workflow.compile()

    graph.invoke(
        {"messages": [HumanMessage(content="hi")], "out": ""},
        config={"callbacks": [handler]},
    )

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    node_rows = [r for r in rows if r[0] == "node"]

    assert len(llm_rows) == 1, f"期望恰好 1 行 llm span, 实际 {len(llm_rows)}: {rows}"
    assert len(node_rows) == 1, f"期望恰好 1 行 node span, 实际 {len(node_rows)}: {rows}"
    assert llm_rows[0][2] == node_rows[0][2], (
        f"llm span 与 node span 不在同一个 run: {llm_rows[0][2]} vs {node_rows[0][2]}"
    )


# ============================================================
# T2: 回调链路 — on_llm_end 必须真的写出一行
# ============================================================

def test_callback_path_writes_llm_span(trace_db):
    """直接走回调链路 (不经 chat_invoke) 也必须有一行 llm span。

    守的是那个根因: 只实现 on_chat_model_end 时, langchain-core 1.6
    根本不派发它 → _open 永不弹出 → 一行都不写。
    """
    from app.observability.tracer import TraceCallbackHandler

    handler = TraceCallbackHandler(thread_id="guard_t2", db_path=trace_db)
    handler.on_chain_start(
        None, {}, run_id="c1", metadata={"langgraph_node": "n"}, name="n"
    )
    handler.on_chain_end({}, run_id="c1")

    handler.on_chat_model_start(None, [], run_id="m1", name="ChatOpenAI")
    handler.on_llm_end(
        AIMessage(content="回答内容"), run_id="m1"
    )

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    assert len(llm_rows) == 1, f"回调链路应写出 1 行 llm span, 实际 {rows}"


# ============================================================
# T3: 不双计 — 回调 + chat_invoke 同时在场时只有一行
# ============================================================

def test_chat_invoke_and_callback_do_not_double_count(trace_db):
    """chat_invoke 包住的那次调用, 回调不得再写一行。

    守的是"token 与耗时翻倍" —— 数字翻倍的大盘比没有数字更难发现,
    因为它看起来是合理的。
    """
    from app.observability.tracer import TraceCallbackHandler
    from app.utils.llm import chat_invoke

    handler = TraceCallbackHandler(thread_id="guard_t3", db_path=trace_db)

    def _node(state: _State) -> dict:
        llm = _FakeChatModel()
        resp = chat_invoke(llm, [HumanMessage(content="hi")], node="guard_node")
        return {"out": resp.content}

    workflow = StateGraph(_State)
    workflow.add_node("guard_node", _node)
    workflow.set_entry_point("guard_node")
    workflow.add_edge("guard_node", END)
    graph = workflow.compile()

    graph.invoke(
        {"messages": [HumanMessage(content="hi")], "out": ""},
        config={"callbacks": [handler]},
    )

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    assert len(llm_rows) == 1, f"chat_invoke + 回调双计了: {rows}"


# ============================================================
# T4: 计量壳 (ReAct / deepagents 路径) 同样不双计
# ============================================================

def test_metered_model_does_not_double_count(trace_db):
    """MeteredChatModel 套壳后仍恰好一行。

    ⚠️ 套壳场景最容易双计: 内层真实模型的回调事件能被 suppress 掉,
    但**外层**壳自己的 on_chat_model_start/end 发生在 _generate 之外,
    抑制不到 → 靠"已计量章"(tracer.mark_metered / is_metered)挡住。
    """
    from app.observability.tracer import TraceCallbackHandler
    from app.utils.llm import MeteredChatModel

    handler = TraceCallbackHandler(thread_id="guard_t4", db_path=trace_db)

    def _node(state: _State) -> dict:
        metered = MeteredChatModel(inner=_FakeChatModel(), node="guard_node")
        resp = metered.invoke([HumanMessage(content="hi")])
        return {"out": resp.content}

    workflow = StateGraph(_State)
    workflow.add_node("guard_node", _node)
    workflow.set_entry_point("guard_node")
    workflow.add_edge("guard_node", END)
    graph = workflow.compile()

    graph.invoke(
        {"messages": [HumanMessage(content="hi")], "out": ""},
        config={"callbacks": [handler]},
    )

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    assert len(llm_rows) == 1, f"计量壳双计了: {rows}"


# ============================================================
# T5: 多次调用 = 多次 span (覆盖率为 1:1, 不是"至少有 1 条")
# ============================================================

def test_three_calls_write_three_spans(trace_db):
    """3 次调用必须对应 3 行 —— 防止"只写第一次"的伪覆盖。"""
    from app.observability.tracer import (
        reset_trace_context,
        set_trace_context,
    )
    from app.utils.llm import chat_invoke

    token = set_trace_context("guard_run5", thread_id="guard_t5", db_path=trace_db)
    try:
        llm = _FakeChatModel()
        for _ in range(3):
            chat_invoke(llm, [HumanMessage(content="hi")], node="guard_node")
    finally:
        reset_trace_context(token)

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    assert len(llm_rows) == 3, f"3 次调用应写 3 行 llm span, 实际 {len(llm_rows)}"
