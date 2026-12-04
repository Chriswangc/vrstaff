"""
================================================================
模块名: test_node_span_dedup_guard.py
作用: 节点 span 必须**按节点去重** —— 同一次节点执行只写一行
级别: L0 守卫 (审计整改 B-3)
================================================================

缺陷（2026-10-22，生产库实测复核）:

    审计原结论是"node span 按嵌套 chain 重复写 → 计数虚高"。本轮**直接查了
    生产库** (C:/vrstaff-data/sqlite/conversations.db) 复核, 结论成立且比
    描述更严重:

        node span 总行数 4268 / 275 轮 = 15.5 行/轮
        (run_id, name) 出现多次的组数 = **827**
        某一次 intent_recognition 节点执行写了 **11 行**, 其中 3 行是
        ~6.4 秒(6413 / 6395 / 6344 ms) —— 而同一轮的 llm span 显示这次
        intent 的 LLM 调用是 6399.8ms, 与那 3 行几乎相等。

    ⟹ 那 3 行是**同一次节点执行**的嵌套副本。后果有三样:
      ① 大盘的 node_ms = SUM(kind='node' 的 duration) → 6.4 秒的节点被算
         3 遍, 虚高约 2.7 倍;
      ② span_count 同样虚高;
      ③ 每行一次**同步 sqlite commit** → 事件循环被同步 IO 放大三倍。

    根因: LangGraph 把节点的 metadata 传给节点**内部**的每一条链, 于是
    "节点自身的链"与"节点内部的链"带着**同一个** langgraph_node。

⭐ 本守卫断言两件事:
    · 同一次节点执行只写 **1 行** (嵌套链不重复写);
    · 节点 span 带 meta.span_version, 用来把"去重后"的新行与"去重前"的
      历史行分开 —— 不必假装老数据也是准的。

⚠️ 为什么既写真实图路径又写单元级:
    真实图路径(节点内部是 RunnableSequence)能复现生产上的嵌套结构, 但它
    依赖 LangGraph 的回调细节; 单元级直接驱动回调, 把"父链同名 → 跳过"
    这条判据钉死。两条都要: 只有一条时, 另一条退化时没人会发现。
"""

import sqlite3
from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableLambda, RunnableSequence
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages


def _node_rows(db_path) -> list[dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT run_id, name, duration_ms, meta FROM agent_traces WHERE kind='node'"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ============================================================
# ① 单元级: 精确驱动回调, 钉死"父链同名 → 不写"
# ============================================================


class TestNestedChainDedup:
    def _handler(self, db_path):
        from app.observability.tracer import TraceCallbackHandler

        return TraceCallbackHandler(thread_id="t1", run_id="run_dedup", db_path=str(db_path))

    def test_same_name_nested_chain_writes_one_row(self, tmp_path):
        """⭐ 核心: 节点自身 + 两层同名内层链 → 只写 1 行。"""
        h = self._handler(tmp_path / "t.db")

        # 节点自身的链(顶层, 无父)
        h.on_chain_start({}, {}, run_id="r1", metadata={"langgraph_node": "alpha"})
        # 节点内部的两层链, metadata 继承同一个 langgraph_node
        h.on_chain_start({}, {}, run_id="r2", parent_run_id="r1",
                         metadata={"langgraph_node": "alpha"})
        h.on_chain_start({}, {}, run_id="r3", parent_run_id="r2",
                         metadata={"langgraph_node": "alpha"})
        # 内层先结束
        h.on_chain_end({}, run_id="r3", parent_run_id="r2")
        h.on_chain_end({}, run_id="r2", parent_run_id="r1")
        h.on_chain_end({}, run_id="r1")

        rows = _node_rows(tmp_path / "t.db")
        assert len(rows) == 1, (
            f"同一次节点执行写了 {len(rows)} 行(应为 1 行): "
            f"{[(r['name'], r['duration_ms']) for r in rows]} —— "
            "嵌套链被重复记录, 大盘的 node_ms 会按层数虚高"
        )
        assert rows[0]["name"] == "alpha"

    def test_different_name_nested_chain_is_still_recorded(self, tmp_path):
        """
        ⭐ 不能"过度去重": 父链是**别的**节点(子图/别的节点名)时,
        那是一次不同的节点执行, 必须照记。
        """
        h = self._handler(tmp_path / "t.db")

        h.on_chain_start({}, {}, run_id="r1", metadata={"langgraph_node": "alpha"})
        h.on_chain_start({}, {}, run_id="r2", parent_run_id="r1",
                         metadata={"langgraph_node": "beta"})
        h.on_chain_end({}, run_id="r2", parent_run_id="r1")
        h.on_chain_end({}, run_id="r1")

        rows = _node_rows(tmp_path / "t.db")
        names = sorted(r["name"] for r in rows)
        assert names == ["alpha", "beta"], (
            f"不同名的嵌套链被误去重了: {names} —— "
            "那样会把真实的另一次节点执行从大盘里抹掉"
        )

    def test_top_level_node_is_recorded(self, tmp_path):
        """没有父链的节点必须照记(去重不能把正常节点吃掉)。"""
        h = self._handler(tmp_path / "t.db")
        h.on_chain_start({}, {}, run_id="r1", metadata={"langgraph_node": "alpha"})
        h.on_chain_end({}, run_id="r1")

        rows = _node_rows(tmp_path / "t.db")
        assert len(rows) == 1, f"顶层节点没被记录: {rows}"

    def test_node_span_carries_span_version(self, tmp_path):
        """
        节点 span 必须带 meta.span_version —— 用来把"去重后"的新行与
        "去重前"的历史行分开(历史行没有这个标记)。
        """
        import json

        h = self._handler(tmp_path / "t.db")
        h.on_chain_start({}, {}, run_id="r1", metadata={"langgraph_node": "alpha"})
        h.on_chain_end({}, run_id="r1")

        rows = _node_rows(tmp_path / "t.db")
        assert rows, "没有节点 span"
        meta = json.loads(rows[0]["meta"] or "{}")
        assert meta.get("span_version") == 2, (
            f"节点 span 缺 meta.span_version: {meta} —— "
            "聚合时无法区分'去重前'与'去重后'的行"
        )

    def test_tool_span_is_not_affected(self, tmp_path):
        """工具 span 不受影响 —— 去重只针对节点链。"""
        h = self._handler(tmp_path / "t.db")
        h.on_tool_start({}, "{}", run_id="t1", name="search_code_tool")
        h.on_tool_end("ok", run_id="t1")

        conn = sqlite3.connect(tmp_path / "t.db")
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT kind, name FROM agent_traces WHERE kind='tool'"
            ).fetchall()
        finally:
            conn.close()
        assert len(rows) == 1, f"工具 span 被去重误伤了: {[dict(r) for r in rows]}"


# ============================================================
# ② 真实图路径: 节点内部是 RunnableSequence → 会产生嵌套链
# ============================================================


class _State(TypedDict):
    messages: Annotated[list, add_messages]
    out: str


def test_real_graph_node_writes_one_span_per_execution(tmp_path):
    """
    真实图路径: 节点内部是一条 RunnableSequence —— LangGraph 会把节点的
    metadata 传给内部每一条链, 于是产生"同名嵌套链"。

    ⭐ 断言的是**每个节点名只有一行**, 而不是"总行数是 N" ——
       前者才是"同一次执行写一行"的准确表述, 后者会随图结构变化而漂移。
    """
    from app.observability.tracer import TraceCallbackHandler

    def _inner(payload: dict) -> dict:
        return payload

    # 节点内部是链 → 会有嵌套的 chain 事件
    seq_node = RunnableSequence(RunnableLambda(_inner), RunnableLambda(_inner))

    def _plain(payload: dict) -> dict:
        return payload

    builder = StateGraph(_State)
    builder.add_node("alpha", seq_node)
    builder.add_node("beta", _plain)
    builder.add_edge(START, "alpha")
    builder.add_edge("alpha", "beta")
    builder.add_edge("beta", END)
    graph = builder.compile()

    db = tmp_path / "graph.db"
    handler = TraceCallbackHandler(thread_id="t1", run_id="run_graph", db_path=str(db))

    graph.invoke(
        {"messages": [], "out": ""},
        config={"callbacks": [handler]},
    )

    rows = _node_rows(db)
    assert rows, "真实图路径一个节点 span 都没写 —— 守卫本身失效"

    by_name: dict[str, int] = {}
    for r in rows:
        by_name[r["name"]] = by_name.get(r["name"], 0) + 1
    duplicated = {k: v for k, v in by_name.items() if v > 1}
    assert not duplicated, (
        f"这些节点在一次执行里写了多行: {duplicated} —— "
        "node_ms 会按层数虚高(生产库实测虚高约 2.7 倍)"
    )
    assert set(by_name) >= {"alpha", "beta"}, f"节点名对不上: {sorted(by_name)}"
