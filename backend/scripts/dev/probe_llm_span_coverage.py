"""
================================================================
模块名: probe_llm_span_coverage.py
作用: 探针 — 为什么 LLM 级 trace span 几乎不产生 (节点 span 正常, LLM span 几乎没有)
级别: 诊断探针 (scripts/dev/, 不参与生产链路)

⭐⭐ 切片 5.5：trace 账本从 SQLite 迁到 **PostgreSQL** ⇒
   · "每个探针段一个 .db 文件"这个隔离手段**不存在了** ⇒
     隔离改成 **① 独立的探针库**（`<库名>_probe`，绝不允许写生产库）
     + **② 每段一个 thread_id**（读回时按 thread_id 过滤）；
   · `TraceCallbackHandler` / `set_trace_context` 的 `db_path=` 形参**已退役**。
   ⚠️ 不做第 ① 条的后果很贵：探针会把采样行写进**生产库**，
     而"生产库里有几条 span"正是它要回答的问题 ⇒ 证据被自己污染。

要回答的问题 (2026-10-21):
  生产库 (当时的 SQLite 账本) 里 agent_traces 有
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
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


def _probe_dsn() -> str:
    """探针专用库（`<库名>_probe`）—— **绝不写生产库**。

    ⚠️ 必须**在任何 app.* import 之前**调用并把结果写进环境变量：
       `app.config.settings` 在 import 期就读 `PG_DSN`。
    """
    from urllib.parse import urlsplit, urlunsplit

    base = (
        os.environ.get("PG_DSN")
        or "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"
    ).strip()
    parts = urlsplit(base)
    name = parts.path.lstrip("/") or "vrstaff"
    probe = name if name.endswith("_probe") else name + "_probe"
    dsn = urlunsplit((parts.scheme, parts.netloc, "/" + probe, parts.query, parts.fragment))

    # 建库 + 跑迁移（幂等）⇒ agent_traces 这张表存在
    from tests._pg_isolation import ensure_test_database

    ensure_test_database(dsn)
    os.environ["PG_DSN"] = dsn
    return dsn


def _rows_by_thread(thread_id: str, sql: str) -> list[tuple]:
    """按 thread_id 读回这一段探针写的行（隔离靠 thread_id，不靠库文件）。"""
    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute(sql, (thread_id,)).fetchall()
    finally:
        conn.close()
    return [tuple(r) for r in rows]


def _clear_thread(thread_id: str) -> None:
    """清掉这一段探针的旧行（探针必须能重复跑出同一结论）。"""
    from app.storage import dbx

    conn = dbx.connect()
    try:
        conn.execute("DELETE FROM agent_traces WHERE thread_id = ?", (thread_id,))
        conn.commit()
    finally:
        conn.close()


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


def _probe_callback_path(thread_id: str) -> dict:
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

    _clear_thread(thread_id)
    handler = _CountingHandler(thread_id=thread_id)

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

    rows = _rows_by_thread(
        thread_id, "SELECT kind, COUNT(*) FROM agent_traces WHERE thread_id = ? GROUP BY kind"
    )

    return {
        "events": events,
        "span_rows": {r[0]: r[1] for r in rows},
        "note": "chat_model_* 出现 = 回调下沉成功; 只有 chain_* = 回调没到 LLM 层",
    }


def _probe_metered_path(thread_id: str) -> dict:
    """B. 计量壳链路: chat_invoke 落 span 是否可靠, 且**不与回调双计**。"""
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import MeteredChatModel

    _clear_thread(thread_id)
    token = set_trace_context("probe_run", thread_id=thread_id)
    try:
        llm = _FakeChatModel()
        metered = MeteredChatModel(inner=llm, node="probe_node")
        resp = metered.invoke([HumanMessage(content="hi")])
    finally:
        reset_trace_context(token)

    rows = _rows_by_thread(
        thread_id,
        "SELECT kind, name, tokens_out, token_source FROM agent_traces WHERE thread_id = ?",
    )

    llm_rows = [tuple(r) for r in rows if r[0] == "llm"]
    return {
        "answer": resp.content,
        "span_rows": [tuple(r) for r in rows],
        "llm_row_count": len(llm_rows),
        "no_double_count": len(llm_rows) == 1,
        "note": "llm_row_count == 1 = 计量壳与回调没有双计; 2 = 双计了",
    }


def _probe_double_count(thread_id: str) -> dict:
    """D. 直接 chat_invoke 的调用: 必须**恰好一行** llm span。

    这是最容易出"双计"的地方 —— 回调写一行、chat_invoke 再写一行 →
    token 与耗时翻倍, 大盘数字失真。
    """
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import chat_invoke

    _clear_thread(thread_id)
    token = set_trace_context("probe_run2", thread_id=thread_id)
    try:
        llm = _FakeChatModel()
        for _ in range(3):
            chat_invoke(llm, [HumanMessage(content="hi")], node="probe_node")
    finally:
        reset_trace_context(token)

    rows = _rows_by_thread(
        thread_id, "SELECT COUNT(*) FROM agent_traces WHERE thread_id = ? AND kind='llm'"
    )
    count = int(rows[0][0]) if rows else 0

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


def _probe_real_graph_path(thread_id: str) -> dict:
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

    _clear_thread(thread_id)
    handler = TraceCallbackHandler(thread_id=thread_id)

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

    rows = _rows_by_thread(
        thread_id, "SELECT kind, name, run_id FROM agent_traces WHERE thread_id = ?"
    )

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

    # ⭐⭐ 必须**先**把 PG_DSN 指到探针库，再 import 任何 app.* 模块
    #   （app.config.settings 在 import 期就读环境变量）。
    probe_dsn = _probe_dsn()
    print(f"[probe] 探针库: {probe_dsn.rsplit('/', 1)[-1]}（不写生产库）")

    # ⚠️ 每段用**独立的 thread_id**: 共用时, 上一段留下的行会被下一段
    #   读成"双计", 证据就说不清了 —— 探针自己必须能证伪。
    a = _probe_callback_path("probe_a")
    print("\n[A] 回调链路 (handler 收到的事件)")
    for k, v in a.items():
        print(f"  {k}: {v}")

    b = _probe_metered_path("probe_b")
    print("\n[B] 计量壳链路 (chat_invoke 自己写 span)")
    for k, v in b.items():
        print(f"  {k}: {v}")

    d = _probe_double_count("probe_d")
    print("\n[D] 双计检查 (3 次 chat_invoke)")
    for k, v in d.items():
        print(f"  {k}: {v}")

    e = _probe_real_graph_path("probe_e")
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
