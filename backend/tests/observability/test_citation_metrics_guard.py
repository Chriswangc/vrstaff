"""
================================================================
模块名: test_citation_metrics_guard.py
作用: 引用合规率 / 幻觉引用率必须能从 trace 聚合出来
级别: L0 守卫 (审计整改 B-5)
================================================================

缺陷 (2026-10-22, 缺陷 B-5):

    app/agents/citation.py 早就能算出"引用了哪些编号 / 有没有指向不存在的
    证据", safety 节点也一直把这个结论放在 citations 侧车里 ——
    但**没有任何地方把它落盘**。于是:

      · 大盘看不到引用质量 (想看也看不到)
      · 下一轮想复算/追责时, 数据已经随状态一起没了 (侧车不落盘 = 没留痕)

    ⚠️ 更隐蔽的一半: 这个"算过了"是**纯观测**的 —— 校验器不阻断答案,
      所以缺了它, 系统照样正常跑, 只是没人知道答案里的 [n] 到底对不对。

⭐ 本守卫锁四件事:
    1. safety 节点的引用计数必须**落进节点 span 的 meta**;
    2. 聚合必须得出 citation_compliance_rate / hallucination_citation_rate;
    3. **没数据时是 None 而不是 0** —— "没测过"与"测过且没有幻觉"是两回事;
    4. 一个**非法 JSON 的 meta 行**不许让整块大盘失明 (json_valid 守卫)。

⚠️ 为什么第 1 条要跑**真实图路径**而不是只测纯函数:
    纯函数只能证明"_citation_meta 会数对", 证明不了
    "LangGraph 真的把节点返回值交给 on_chain_end"。探针实测: 节点链的
    on_chain_end 收到的 outputs **就是节点的返回值**; 图级链也会触发
    on_chain_end, 但它没有 langgraph_node 元数据 → 不会多写一行 span。
    这条结构只有真跑一遍图才知道, 所以这里真跑。
"""

import os
import sys
from typing import Any, TypedDict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import UTC

from app.observability.tracer import (
    TraceCallbackHandler,
    _citation_meta,
    aggregate_traces,
    record_span,
)
from langgraph.graph import END, START, StateGraph

# ============================================================
# 1. 纯函数: 计数口径
# ============================================================

def test_citation_meta_counts_valid_and_unknown():
    """
    ⭐ 口径: 合规引用 / 幻觉引用 / 可用证据。

    ⭐ unknown 的条目**不计入 available** —— 它指向的证据根本不存在,
       说"上下文里有这条可用证据"是在撒谎。
    """
    outputs = {
        "citations": [
            {"index": 1, "source": "向量检索", "cited": True, "unknown": False},
            {"index": 3, "source": "关键词检索", "cited": False, "unknown": False},
            {"index": 7, "source": "", "cited": True, "unknown": True},
        ]
    }
    meta = _citation_meta(outputs)
    assert meta == {
        "citation_cited": 1,
        "citation_unknown": 1,
        "citation_available": 2,
    }


def test_citation_meta_none_when_no_citations_key():
    """没有 citations 键 → None (不是全 0): "没有引用信息"与"引用数为 0"是两回事。"""
    assert _citation_meta({"agent_outputs": {}}) is None
    assert _citation_meta("not a dict") is None
    assert _citation_meta(None) is None


def test_citation_meta_none_when_citations_not_list():
    assert _citation_meta({"citations": "x"}) is None
    assert _citation_meta({"citations": None}) is None


# ============================================================
# 2. 真实图路径: 计数落进节点 span meta
# ============================================================

class _S(TypedDict, total=False):
    citations: list[dict[str, Any]]


def _safety_node(state: _S) -> dict[str, Any]:
    return {
        "citations": [
            {"index": 1, "source": "向量检索", "cited": True, "unknown": False},
            {"index": 7, "source": "", "cited": True, "unknown": True},
        ],
    }


def test_safety_node_span_meta_carries_citation_counts(trace_db):
    """
    ⭐ 真跑一张最小图, 断言节点 span 的 meta 里带引用计数。

    走真实图路径 (而不是直接调回调) 才能证明:
      · LangGraph 真的把节点返回值交给 on_chain_end;
      · 图级链**不会**多写一行 span (它没有 langgraph_node 元数据)。

    ⚠️ 切片 5.5: trace 账本在 PostgreSQL ⇒ 隔离靠 `trace_db` 夹具**清表**,
       不再是"每个用例一个 .db 文件"; 读行走 dbx 适配层。
    """
    g = StateGraph(_S)
    g.add_node("safety_compliance", _safety_node)
    g.add_edge(START, "safety_compliance")
    g.add_edge("safety_compliance", END)
    graph = g.compile()

    handler = TraceCallbackHandler(thread_id="t")
    graph.invoke({}, config={"configurable": {"thread_id": "t"}, "callbacks": [handler]})

    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT name, meta FROM agent_traces WHERE kind='node'"
        ).fetchall()
    finally:
        conn.close()

    assert len(rows) == 1, f"应只写 1 行节点 span, 实际 {len(rows)} 行 (图级链不该写)"
    name, meta = rows[0]
    assert name == "safety_compliance"
    assert '"citation_cited": 1' in meta, f"span meta 缺少引用计数: {meta}"
    assert '"citation_unknown": 1' in meta, f"span meta 缺少幻觉计数: {meta}"
    assert '"citation_available": 1' in meta, f"span meta 缺少可用证据数: {meta}"


# ============================================================
# 3. 聚合: 两个比率
# ============================================================

def _seed(cited: int, unknown: int, run: str = "run_x") -> None:
    record_span(
        run, "t", "node", "safety_compliance", 1.0,
        meta={
            "citation_cited": cited,
            "citation_unknown": unknown,
            "citation_available": cited,
            "span_version": 2,
        },
    )


def test_aggregate_reports_compliance_and_hallucination(trace_db):
    """
    ⭐ 两个比率的口径: 分母 = 合规引用 + 幻觉引用。

    造 3 条合规 + 1 条幻觉 → 合规率 0.75, 幻觉率 0.25。
    """
    _seed(cited=2, unknown=1)
    _seed(cited=1, unknown=0, run="run_y")

    out = aggregate_traces(days=30)
    assert out["citation_cited"] == 3
    assert out["citation_unknown"] == 1
    assert out["citation_total"] == 4
    assert out["citation_compliance_rate"] == 0.75
    assert out["hallucination_citation_rate"] == 0.25


def test_aggregate_returns_none_when_no_citations(trace_db):
    """
    ⭐ 没数据 → **None**, 不是 0。

    0% 是在断言"没有幻觉", 而 None 说的是"还没测过"。
    混为一谈会让大盘给出一个虚假的安心信号 —— 这正是这个指标最容易
    骗人的地方, 所以守卫必须钉死 None。
    """
    record_span("run_a", "t", "node", "intent_recognition", 1.0)

    out = aggregate_traces(days=30)
    assert out["citation_total"] == 0
    assert out["citation_compliance_rate"] is None
    assert out["hallucination_citation_rate"] is None


def test_aggregate_ignores_spans_without_citation_meta(trace_db):
    """普通节点 span (没有引用计数) 不得被当成"0 条引用"计入。"""
    record_span("run_a", "t", "node", "intent_recognition", 1.0)
    _seed(cited=2, unknown=0, run="run_b")

    out = aggregate_traces(days=30)
    assert out["citation_cited"] == 2
    assert out["citation_unknown"] == 0
    assert out["hallucination_citation_rate"] == 0.0  # 有分母 → 0% 是对的


def test_aggregate_survives_malformed_meta(trace_db):
    """
    ⭐ 一个**非法 JSON** 的 meta 行不许让整块大盘失明。

    meta 是 TEXT 列, 理论上可能被手改过或被别的写入方写坏。
    而 json_extract 遇到非法 JSON 会直接抛错 → 整个聚合查询失败 →
    大盘所有指标归零。一个坏行不该让整块大盘失明。

    ⚠️ 切片 5.5: 坏行现在直接写 PG (TEXT 列存非法 JSON 文本是合法的);
       时间戳用 PG 的 `now()` (SQLite 的 `datetime('now','localtime')` 在 PG 不存在)。
    """
    record_span("run_ok", "t", "node", "safety_compliance", 1.0,
                meta={"citation_cited": 2, "citation_unknown": 0})

    from datetime import datetime

    from app.storage import dbx

    conn = dbx.connect()
    try:
        conn.execute(
            "INSERT INTO agent_traces (run_id, thread_id, kind, name, duration_ms,"
            " status, tokens_in, tokens_out, meta, created_at, token_source)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            ("run_bad", "t", "node", "x", 1.0, "ok", None, None, "{not json",
             datetime.now(UTC), "unknown"),
        )
        conn.commit()
    finally:
        conn.close()

    out = aggregate_traces(days=30)
    assert out["citation_cited"] == 2, "坏行让聚合整体失败了 —— 大盘不该因此失明"
    assert out["runs"] >= 2
