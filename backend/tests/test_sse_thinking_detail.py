"""
================================================================
模块名: test_sse_thinking_detail.py
作用: 思考过程可观测性测试 — 判定详情下发给前端 + 动态单行不吞 step
级别: L0 单元测试
对应 SPEC: 验收标准 — 意图识别/a2a/jev 各环节都要在对话里可见
================================================================
"""

import pytest
from app.api.chat import _AGENT_LABELS, _build_step_payload


class TestIntentStepPayload:
    """意图识别: 来源 + 置信度 + 完整概率分布都要下发"""

    def test_decision_source_exposed(self):
        d = _build_step_payload("intent_recognition", {
            "intent": "business", "intent_source": "decision",
            "intent_confidence": 0.93,
            "intent_probabilities": {"business": 0.94, "knowledge": 0.05},
        })
        assert d["intent"] == "business"
        assert d["source"] == "decision"
        assert d["confidence"] == pytest.approx(0.93)
        assert len(d["probabilities"]) == 2

    def test_fallback_path_defaults(self):
        """DeepSeek 路径没有判定字段 → 必须给出可渲染的默认值, 不能让前端拿到 undefined"""
        d = _build_step_payload("intent_recognition", {"intent": "general"})
        assert d["source"] == "deepseek"
        assert d["confidence"] == 0.0
        assert d["probabilities"] == {}

    def test_empty_output_is_safe(self):
        assert _build_step_payload("intent_recognition", {})["intent"] == "general"


class TestA2AStepPayload:
    """a2a: 派单去向要能读出"谁把活派给了谁" + 判定式工具建议"""

    def test_from_to_and_kind(self):
        d = _build_step_payload("supervisor", {"supervisor_decision": "troubleshooting"})
        assert d["kind"] == "a2a"
        # ⭐ 2026-10-26: supervisor 是「主管」, a2a 的 from 亮明身份
        assert d["from_agent"] == "主管"
        assert d["to_agent"] == "IT 工程师"

    def test_every_node_has_a_label(self):
        for node in _AGENT_LABELS:
            d = _build_step_payload("supervisor", {"supervisor_decision": node})
            assert d["to_agent"] == _AGENT_LABELS[node]

    def test_unknown_node_falls_back_to_raw(self):
        d = _build_step_payload("supervisor", {"supervisor_decision": "weird_node"})
        assert d["to_agent"] == "weird_node", "未登记节点应回显原值, 不能变空"

    def test_tool_suggestion_passthrough(self):
        d = _build_step_payload("supervisor", {
            "supervisor_decision": "troubleshooting",
            "judgment_tool_suggestion": {
                "tool": "search_code_tool", "arguments": {"repo_scope": "all"},
                "confidence": 0.88, "trusted": True,
            },
        })
        assert d["tool_suggestion"]["tool"] == "search_code_tool"
        assert d["tool_suggestion"]["trusted"] is True

    def test_no_suggestion_key_is_empty_not_missing(self):
        d = _build_step_payload("supervisor", {"supervisor_decision": "claim_agent"})
        assert d["tool_suggestion"] == {}


class TestRetrievalGateStepPayload:
    """检索: 段落门控统计要可见"""

    def test_gate_stats_surfaced(self):
        d = _build_step_payload("knowledge_agent", {"retrieval_results": {
            "merged": [1, 2, 3], "weknora_results": [],
            "judgment_gate_stats": {"include": 2, "drop": 1, "unscored": 0},
        }})
        assert d["result_count"] == 3
        assert d["judgment_gate"]["include"] == 2

    def test_absent_gate_omitted(self):
        """判定层关闭时不该出现空壳字段"""
        d = _build_step_payload("knowledge_agent", {"retrieval_results": {
            "merged": [1], "weknora_results": []}})
        assert "judgment_gate" not in d


class TestSafetyStepPayload:
    """安全层: 4 条规则 + 判定护栏(只记录不阻断)"""

    def test_rules_and_guardrail(self):
        d = _build_step_payload("safety_compliance", {"safety_checks": {
            "disclaimer_added": True, "sensitive_masked": False, "should_transfer": False,
            "judgment_guardrail": {"action": "block", "severity": 2.3, "available": True},
        }})
        assert d["disclaimer"] is True
        assert d["guardrail"]["action"] == "block"
        assert d["guardrail"]["available"] is True

    def test_guardrail_absent_ok(self):
        d = _build_step_payload("safety_compliance", {"safety_checks": {
            "disclaimer_added": False}})
        assert "guardrail" not in d


class TestReasoningDoesNotSwallowStep:
    """
    ⭐ on_chain_start 与 on_chain_end 必须用**两个独立集合**。

    曾经共用 seen_nodes, 结果 start 分支先把节点标记掉, 随后的 end 分支
    发不出 step 事件 —— 思考面板会永远停在"正在思考"而没有结果。
    下面用真图路径(events) 与回退路径(updates) 两条都验一遍。
    """

    @pytest.mark.asyncio
    async def test_compiled_graph_emits_both(self):
        from app.api import chat as chat_mod
        from langgraph.graph.state import CompiledStateGraph

        class _FakeCompiled(CompiledStateGraph):
            def __init__(self):  # noqa: D107 - 测试替身, 绕过 compile
                pass

            async def astream_events(self, state, version=None, config=None):
                for ev in (
                    {"event": "on_chain_start", "name": "tools",
                     "metadata": {"langgraph_node": "tools"}},
                    {"event": "on_chain_end", "name": "tools",
                     "metadata": {"langgraph_node": "tools"},
                     "data": {"output": {
                         "tool_events": [
                             {"stage": "tool_call", "name": "knowledge_search",
                              "detail": "q=报销", "ms": 3},
                         ]
                     }}},
                ):
                    yield ev

        graph = _FakeCompiled()
        # 直接走 CompiledStateGraph 分支 (isinstance 判定)
        assert isinstance(graph, CompiledStateGraph)
        events = [e async for e in chat_mod._iter_graph_events(graph, {})]
        kinds = [k for k, _, _ in events]
        # ⭐ 内核路径还会多一条 "state"（节点返回值）⇒ 只断言**含**这两类，
        #   不锁死完整序列（锁死序列 ⇒ 以后加一类事件就得改测试，反而容易漏）
        assert "reasoning" in kinds and "step" in kinds, (
            f"必须有 reasoning 也有 step, 实际 {kinds}"
        )

    @pytest.mark.asyncio
    async def test_fallback_path_emits_both(self):
        from app.api import chat as chat_mod

        class _FakeGraph:
            async def astream(self, state, stream_mode=None, **kw):
                yield {"tools": {"tool_events": [
                    {"stage": "tool_call", "name": "knowledge_search",
                     "detail": "q=报销", "ms": 3},
                ]}}

        events = [e async for e in chat_mod._iter_graph_events(_FakeGraph(), {})]
        kinds = [k for k, _, _ in events]
        assert "reasoning" in kinds and "step" in kinds, kinds

    @pytest.mark.asyncio
    async def test_unknown_node_no_reasoning(self):
        """不在 KERNEL_NODE_INFO 里的节点不发 reasoning (避免噪音)"""
        from app.api import chat as chat_mod

        class _FakeGraph:
            async def astream(self, state, stream_mode=None, **kw):
                yield {"__internal__": {"x": 1}}

        events = [e async for e in chat_mod._iter_graph_events(_FakeGraph(), {})]
        assert "reasoning" not in [k for k, _, _ in events]
