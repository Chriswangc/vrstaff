"""
================================================================
模块名: probe_llm_span_coverage.py
作用: 探针 — 为什么 LLM 级 trace span 几乎不产生 (节点 span 正常, LLM span 几乎没有)
级别: 诊断探针 (scripts/dev/, 不参与生产链路)

要回答的问题 (2026-10-21):
  生产库 (C:/vrstaff-data/sqlite/conversations.db) 里 agent_traces 有
  **691 个 node span**, 但真实 llm span 只有 **1 个** —— 同期有 253 次
  intent_recognition 节点执行, 每次都含一次 LLM 调用。
  也就是说: TraceCallbackHandler.on_chat_model_start/end 对
  "图节点内部**直接调用**的 llm.invoke()" 基本不触发。

三个候选根因:
  ① callback 上下文没下沉到节点内部直接调用的 Runnable
  ② handler 只在"有 checkpointer"时才挂载 (api/chat.py:814)
  ③ handler 内部 self._open 以 run_id 为键, 被别的回调覆盖

本探针用**真实 StateGraph + 假模型**跑一遍, 分别打印:
  A. 回调链路 (handler 收到哪些事件) —— 定位 ①③
  B. 计量壳链路 (MeteredChatModel / chat_invoke) —— 证明"自己写 span"这条路可行

运行方式:
  python -m scripts.dev.probe_llm_span_coverage
================================================================
"""

import os
import sqlite3
import tempfile
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


class _FakeChatModel(BaseChatModel):
    """最小假模型: 不联网, 但**实现 bind_tools** —— create_react_agent 需要它。"""

    model_config = {"arbitrary_types_allowed": True}

    content: str = "pong"

    @property
    def _llm_type(self) -> str:
        return "probe-fake"

    def bind_tools(self, tools, **kwargs):
        self._bound_tool_count = len(tools) if tools else 0
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=self.content))]
        )


class _State(TypedDict):
    messages: Annotated[list, add_messages]
    out: str


def _probe_callback_path(db_path: str) -> dict:
    """A. 回调链路: handler 到底收到哪些事件。"""
    from app.observability.tracer import TraceCallbackHandler

    events: list[str] = []

    class _CountingHandler(TraceCallbackHandler):
        def on_chain_start(self, *a, **kw):
            events.append("chain_start")
            return super().on_chain_start(*a, **kw)

        def on_chain_end(self, *a, **kw):
            events.append("chain_end")
            return super().on_chain_end(*a, **kw)

        def on_chat_model_start(self, *a, **kw):
            events.append("chat_model_start")
            return super().on_chat_model_start(*a, **kw)

        def on_chat_model_end(self, *a, **kw):
            events.append("chat_model_end")
            return super().on_chat_model_end(*a, **kw)

    handler = _CountingHandler(thread_id="probe", db_path=db_path)

    def _node(state: _State) -> dict:
        # ⚠️ 关键: **直接** llm.invoke(), 不经过任何 Runnable 组合 ——
        #   这正是生产 agent 的写法 (agents/knowledge.py 等)。
        llm = _FakeChatModel()
        resp = llm.invoke([HumanMessage(content="hi")])
        return {"out": resp.content}

    workflow = StateGraph(_State)
    workflow.add_node("probe_node", _node)
    workflow.set_entry_point("probe_node")
    workflow.add_edge("probe_node", END)
    graph = workflow.compile()

    graph.invoke(
        {"messages": [HumanMessage(content="hi")], "out": ""},
        config={"callbacks": [handler]},
    )

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT kind, COUNT(*) FROM agent_traces GROUP BY kind"
        ).fetchall()
    finally:
        conn.close()

    return {
        "events": events,
        "span_rows": dict(rows),
        "note": "chat_model_* 出现 = 回调下沉成功; 只有 chain_* = 回调没到 LLM 层",
    }


def _probe_metered_path(db_path: str) -> dict:
    """B. 计量壳链路: chat_invoke 落 span 是否可靠, 且**不与回调双计**。"""
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import MeteredChatModel

    token = set_trace_context("probe_run", thread_id="probe", db_path=db_path)
    try:
        llm = _FakeChatModel()
        metered = MeteredChatModel(inner=llm, node="probe_node")
        resp = metered.invoke([HumanMessage(content="hi")])
    finally:
        reset_trace_context(token)

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT kind, name, tokens_out, token_source FROM agent_traces"
        ).fetchall()
    finally:
        conn.close()

    llm_rows = [tuple(r) for r in rows if r[0] == "llm"]
    return {
        "answer": resp.content,
        "span_rows": [tuple(r) for r in rows],
        "llm_row_count": len(llm_rows),
        "no_double_count": len(llm_rows) == 1,
        "note": "llm_row_count == 1 = 计量壳与回调没有双计; 2 = 双计了",
    }


def _probe_double_count(db_path: str) -> dict:
    """D. 直接 chat_invoke 的调用: 必须**恰好一行** llm span。

    这是最容易出"双计"的地方 —— 回调写一行、chat_invoke 再写一行 →
    token 与耗时翻倍, 大盘数字失真。
    """
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import chat_invoke

    token = set_trace_context("probe_run2", thread_id="probe", db_path=db_path)
    try:
        llm = _FakeChatModel()
        for _ in range(3):
            chat_invoke(llm, [HumanMessage(content="hi")], node="probe_node")
    finally:
        reset_trace_context(token)

    conn = sqlite3.connect(db_path)
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM agent_traces WHERE kind='llm'"
        ).fetchone()[0]
    finally:
        conn.close()

    return {
        "calls": 3,
        "llm_rows": count,
        "exactly_one_per_call": count == 3,
        "note": "3 次调用必须对应 3 行; 6 = 双计",
    }


def _probe_react_compat() -> dict:
    """C. create_react_agent 能否接受计量壳 (决定诊断路径能不能计量)。"""
    from app.utils.llm import MeteredChatModel
    from langchain_core.tools import tool
    from langgraph.prebuilt import create_react_agent

    @tool
    def probe_ping(x: str) -> str:
        """探针工具"""
        return "pong:" + x

    llm = _FakeChatModel()
    metered = MeteredChatModel(inner=llm, node="diagnostic")
    try:
        agent = create_react_agent(model=metered, tools=[probe_ping], prompt="p")
        out = agent.invoke({"messages": [HumanMessage(content="hi")]})
        return {"ok": True, "last": str(out["messages"][-1].content)[:80]}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}


def _probe_real_graph_path(db_path: str) -> dict:
    """E. ⭐ 真实图路径: 节点里调 chat_invoke, handler 挂在 config 上。

    这是生产链路的**精确复刻**: 图节点 → 直接 llm.invoke → 回调链路。
    要证明两件事:
      ① LLM span 与 node span 落在**同一个 run_id** 下
         (否则大盘按 run 聚合时, LLM 与节点对不上号, 覆盖率又是假的)
      ② 恰好一行 llm span (不多不少)
    ⚠️ 这里**故意不设** trace context —— 生产里 contextvar 是否随线程
      传播到图节点内部是不确定的, 真正保证归属的是"回调上下文反查"。
      所以这条探针就是在验证那条路。
    """
    from app.observability.tracer import TraceCallbackHandler
    from app.utils.llm import chat_invoke

    handler = TraceCallbackHandler(thread_id="probe_e", db_path=db_path)

    def _node(state: _State) -> dict:
        llm = _FakeChatModel()
        resp = chat_invoke(llm, [HumanMessage(content="hi")], node="probe_node")
        return {"out": resp.content}

    workflow = StateGraph(_State)
    workflow.add_node("probe_node", _node)
    workflow.set_entry_point("probe_node")
    workflow.add_edge("probe_node", END)
    graph = workflow.compile()

    graph.invoke(
        {"messages": [HumanMessage(content="hi")], "out": ""},
        config={"callbacks": [handler]},
    )

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT kind, name, run_id FROM agent_traces"
        ).fetchall()
    finally:
        conn.close()

    kinds = [r[0] for r in rows]
    llm_rows = [r for r in rows if r[0] == "llm"]
    node_rows = [r for r in rows if r[0] == "node"]
    same_run = bool(llm_rows) and bool(node_rows) and (
        llm_rows[0][2] == node_rows[0][2]
    )
    return {
        "kinds": kinds,
        "llm_count": len(llm_rows),
        "node_count": len(node_rows),
        "same_run": same_run,
        "llm_run_id": llm_rows[0][2] if llm_rows else "",
        "node_run_id": node_rows[0][2] if node_rows else "",
        "ok": len(llm_rows) == 1 and same_run,
        "note": "ok=True → 一次调用一行 span, 且与节点 span 同 run",
    }


def main() -> None:
    print("=" * 68)
    print("探针: LLM 级 trace span 的覆盖率")
    print("=" * 68)

    with tempfile.TemporaryDirectory() as tmp:
        # ⚠️ 每段用**独立的库**: 共用一个库时, 上一段留下的行会被下一段
        #   读成"双计", 证据就说不清了 —— 探针自己必须能证伪。
        db_a = os.path.join(tmp, "probe_a.db")
        db_b = os.path.join(tmp, "probe_b.db")
        db_d = os.path.join(tmp, "probe_d.db")
        db_e = os.path.join(tmp, "probe_e.db")

        a = _probe_callback_path(db_a)
        print("\n[A] 回调链路 (handler 收到的事件)")
        for k, v in a.items():
            print(f"  {k}: {v}")

        b = _probe_metered_path(db_b)
        print("\n[B] 计量壳链路 (chat_invoke 自己写 span)")
        for k, v in b.items():
            print(f"  {k}: {v}")

        d = _probe_double_count(db_d)
        print("\n[D] 双计检查 (3 次 chat_invoke)")
        for k, v in d.items():
            print(f"  {k}: {v}")

        e = _probe_real_graph_path(db_e)
        print("\n[E] ⭐ 真实图路径 (节点内 chat_invoke + 挂载 handler)")
        for k, v in e.items():
            print(f"  {k}: {v}")

        c = _probe_react_compat()
        print("\n[C] create_react_agent 与计量壳的兼容性")
        for k, v in c.items():
            print(f"  {k}: {v}")

    print("\n结论 (人读):")
    print("  [A] span_rows 里有 llm → 回调链路已修好")
    print("      (根因: langchain-core 1.6 把结束事件派发到 on_llm_end,")
    print("       而旧实现只写了已废弃的 on_chat_model_end → _open 永不弹出)")
    print("  [B] no_double_count=True → 计量壳与回调没有双计")
    print("  [D] exactly_one_per_call=True → 3 次调用 = 3 行")
    print("  [E] ok=True → 真实图路径: 一次调用一行, 且与节点 span 同 run")
    print("  [C] ok=True → ReAct 路径可以套计量壳")


if __name__ == "__main__":
    main()
