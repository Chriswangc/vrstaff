"""
================================================================
测试: Phase 4 — 自建 trace 可观测 + SSE sources 引用溯源事件
对应: app/observability/tracer.py + app/api/chat.py (sources)
================================================================
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def trace_db():
    """显式 db_path — 不 patch settings (conftest 每测试重建 app.* 模块,
    patch 会打在被换掉的单例上)"""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    yield tmp.name
    try:
        os.unlink(tmp.name)
    except FileNotFoundError:
        pass


def _run_sse(gen):
    out = []

    async def collect():
        async for chunk in gen:
            out.append(chunk)

    asyncio.run(collect())
    return out


# ============================================================
# T1: TraceCallbackHandler 生命周期
# ============================================================

def test_trace_handler_records_node_llm_tool_spans(trace_db):
    """⭐ handler 管 **node + tool**, llm span 由 chat_invoke 写 (2026-10-21 契约变更)。

    为什么改契约:
      生产库实测 691 个 node span 只配 **1** 个 llm span —— langchain 的
      LLM 回调对"图节点内部直接调用的 llm.invoke()"基本不触发, 覆盖不可靠。
      而如果 handler 与 chat_invoke 都写, 同一次调用会有两行 → token 与耗时
      翻倍, 大盘数字直接失真。

    所以分工是: **handler 管节点与工具, chat_invoke 管 LLM**。
    这条用例守的就是这个分工 —— handler **不许**写 llm span。
    (llm span 本身的覆盖率由 tests/observability/test_llm_span_coverage_guard.py 守)
    """
    from app.observability.tracer import TraceCallbackHandler, query_recent_traces

    handler = TraceCallbackHandler(thread_id="conv_t1", db_path=trace_db)

    # 节点: intent_recognition
    handler.on_chain_start(None, {}, run_id="r1",
                           metadata={"langgraph_node": "intent_recognition"}, name="intent_recognition")
    time.sleep(0.01)
    handler.on_chain_end({}, run_id="r1")

    # LLM 回调 (两个钩子都触发: 新版派发 on_llm_end, 旧的 on_chat_model_end 保留兼容)
    handler.on_chat_model_start(None, [], run_id="r2", name="ChatOpenAI")
    llm_result = MagicMock()
    llm_result.llm_output = {"token_usage": {"prompt_tokens": 100, "completion_tokens": 20}}
    llm_result.generations = [[MagicMock(text="回答内容")]]
    handler.on_chat_model_end(llm_result, run_id="r2")
    handler.on_llm_end(llm_result, run_id="r2")

    # 工具
    handler.on_tool_start(None, "", run_id="r3", name="search_knowledge_tool")
    handler.on_tool_end("ok", run_id="r3")

    # 非图节点的 chain 事件 (langgraph 外层) — 应被 langgraph_node 过滤
    handler.on_chain_start(None, {}, run_id="r4", metadata={}, name="LangGraph")
    handler.on_chain_end({}, run_id="r4")

    traces = query_recent_traces(db_path=trace_db)
    assert len(traces) == 1
    row = traces[0]
    assert row["thread_id"] == "conv_t1"
    # node + tool = 2 条 (不再是 3: llm 那条不归 handler)
    assert row["span_count"] == 2, (
        f"handler 不该写 llm span (llm 归 chat_invoke), 实际 {row['span_count']} 条"
    )
    assert row["tokens_in"] == 0 and row["tokens_out"] == 0, (
        "handler 不该记 token —— token 归 chat_invoke, 否则会双计"
    )


def test_trace_handler_records_errors(trace_db):
    from app.observability.tracer import TraceCallbackHandler, query_recent_traces

    handler = TraceCallbackHandler(thread_id="conv_err", db_path=trace_db)
    handler.on_chain_start(None, {}, run_id="r1",
                           metadata={"langgraph_node": "knowledge_agent"}, name="knowledge_agent")
    handler.on_chain_error(RuntimeError("boom"), run_id="r1")

    traces = query_recent_traces(db_path=trace_db)
    assert traces[0]["errors"] == 1


def test_record_span_failure_is_silent():
    """写入失败 (库不可用) 不抛异常 — 可观测不反噬业务"""
    from app.observability import tracer
    tracer.record_span("run_x", "conv", "node", "n", 1.0, db_path="Z:/nonexistent/dir/x.db")  # 不应抛


# ============================================================
# T2: 聚合
# ============================================================

def test_aggregate_traces_summary(trace_db):
    from app.observability.tracer import aggregate_traces, record_span

    # 基线 -> 写入 -> 增量断言 (对同库其他测试的写入不敏感)
    before = aggregate_traces(days=30, db_path=trace_db)

    record_span("run_a", "c1", "node", "intent_recognition", 12.0, db_path=trace_db)
    record_span("run_a", "c1", "llm", "chat", 500.0, tokens_in=50, tokens_out=10, db_path=trace_db)
    record_span("run_b", "c2", "node", "knowledge_agent", 30.0, status="error", db_path=trace_db)

    after = aggregate_traces(days=30, db_path=trace_db)
    assert after["runs"] - before["runs"] == 2
    assert after["tokens_out"] - before["tokens_out"] == 10
    assert after["errors"] - before["errors"] == 1


# ============================================================
# T3: SSE sources 事件 (引用溯源)
# ============================================================

def test_stream_response_emits_sources_event():
    """检索节点的 merged → SSE sources 事件 (title/source/score)"""
    from app.api import chat

    async def fake_astream(*args, **kwargs):
        yield {
            "intent_recognition": {"intent": "knowledge"},
        }
        yield {
            "knowledge_agent": {
                "agent_outputs": {"knowledge": "回答"},
                "retrieval_results": {
                    "has_results": True,
                    "merged": [
                        {"content": "网关配置片段", "source": "kb://docs/gateway",
                         "title": "网关文档", "score": 0.92},
                        {"content": "回调说明", "source": "kb://docs/callback",
                         "score": 0.81},
                    ],
                },
            },
        }
        yield {"safety_compliance": {"safety_checks": {"disclaimer_added": True}}}
        yield {"answer_fusion": {"agent_outputs": {"final": "回答"}}}

    fake_graph = MagicMock()
    fake_graph.astream = fake_astream

    with patch.object(chat, "_get_graph_for_stream", return_value=fake_graph):
        events = _run_sse(chat._stream_response("网关", "conv_src"))

    parsed = [json.loads(e.replace("data: ", "").strip()) for e in events
              if e.startswith("data: ")]
    sources_events = [e for e in parsed if e.get("type") == "sources"]
    assert len(sources_events) == 1
    src = sources_events[0]["sources"]
    assert len(src) == 2
    assert src[0]["title"] == "网关文档"
    assert src[0]["source"] == "kb://docs/gateway"
    assert 0 <= src[0]["score"] <= 1
    # sources 事件应在 thinking_end 之后 (前端先收面板收起再收来源)
    types = [e["type"] for e in parsed]
    assert types.index("sources") > types.index("thinking_end")


def test_traces_router_registered():
    """traces API 挂载到主应用"""
    from app.main import app
    paths = list(app.openapi().get("paths", {}).keys())
    assert any("/api/traces/summary" in p for p in paths)
    assert any("/api/traces/recent" in p for p in paths)
