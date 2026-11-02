"""
================================================================
测试: 回环守卫 — 多跳编排不许失控, 也不许不发生
================================================================

⭐ 守的是"回环"这件事本身。四条:

  ① **判据是结构化的, 不是模型拍脑袋**
     要不要第二跳由 graph/escalation.py 的纯函数决定, 判据只有两条:
     引用了不存在的编号 / 有证据却一个都没引。
     守的是"**判据不依赖 LLM**"—— 换个模型、改个 prompt, 升级逻辑不变。

  ② **硬上限真的兜得住**
     SUPERVISOR_MAX_HOPS=1 时行为必须与重构前逐字一致(回滚开关);
     =2 时最多两轮, 不许出现第三轮。

  ③ **第二跳必须换人**
     supervisor 在第二跳要把已用过的 agent 从工具表里摘掉, 否则"第二跳"
     只是把第一跳重跑一遍 —— 成本翻倍, 答案一模一样。

  ④ **侧车字段真的写回去了**
     LangGraph 会**静默丢弃**未在 AgentState 声明的 key —— 这是本项目
     反复踩过的坑(supervisor_decision / status / intent_confidence)。
     所以这里守的是"**字段在 schema 里声明**"+"**节点真的返回了它**"。

⚠️ 为什么这些必须是**测试**而不是设计文档里的一句:
  回环最常见的失效方式是**静默不发生** —— 判据写了、边连了, 但某个字段
  没回传, 于是永远走单跳, 而所有功能测试照样全绿。
  "看不出来"正是这类 bug 的定义。
"""

import pytest
from app.graph.escalation import evaluate_escalation

# ============================================================
# 工具
# ============================================================

def _ctx(*ids: int) -> str:
    """造一段带行首编号的上下文 (格式同 graph_rag._build_context_text)。"""
    return "\n\n".join(f"[{i}] (向量检索) 第 {i} 条证据" for i in ids)


def _report(cited, available, has_evidence=True):
    cited_set = set(cited)
    available_set = set(available)
    return {
        "cited": sorted(cited_set),
        "available": sorted(available_set),
        "unknown": sorted(cited_set - available_set),
        "uncited": sorted(available_set - cited_set),
        "has_evidence": has_evidence,
        "cited_ratio": 1.0 if available_set else 0.0,
        "valid": not (cited_set - available_set),
    }


def _state(**overrides):
    from app.graph.state import create_initial_state

    state = create_initial_state(user_message="支付网关有哪些核心功能？")
    state.update(overrides)
    return state


# ============================================================
# ① 判据: 结构化, 不依赖 LLM
# ============================================================

class TestEscalationCriteria:
    """升级判据本身的语义。"""

    def test_unknown_citation_escalates(self):
        """引用了上下文中不存在的编号 → 幻觉 → 升级。"""
        v = evaluate_escalation(
            answer="阈值是 1000 QPS[7]",
            citation_report=_report([7], [1, 2]),
            hop=1,
            max_hops=2,
        )
        assert v.escalate is True
        assert v.reason == "unknown_citation"
        assert v.signals["unknown_citations"] == [7]

    def test_no_citation_with_evidence_escalates(self):
        """有证据却一个都没引 → 没落地 → 升级。"""
        v = evaluate_escalation(
            answer="阈值默认 1000 QPS",
            citation_report=_report([], [1, 2]),
            hop=1,
            max_hops=2,
        )
        assert v.escalate is True
        assert v.reason == "no_citation_with_evidence"

    def test_proper_citation_does_not_escalate(self):
        """引用合规 → 不升级。"""
        v = evaluate_escalation(
            answer="阈值默认 1000 QPS[1]",
            citation_report=_report([1], [1, 2]),
            hop=1,
            max_hops=2,
        )
        assert v.escalate is False
        assert v.reason == "ok"

    def test_no_evidence_is_not_an_escalation_reason(self):
        """上下文里压根没有编号 → 是**能力缺失**, 不是内容缺陷。

        ⚠️ 这条很容易被写成"没引用就升级", 于是每次都白跳一跳。
        """
        v = evaluate_escalation(
            answer="阈值默认 1000 QPS",
            citation_report=_report([], [], has_evidence=False),
            hop=1,
            max_hops=2,
        )
        assert v.escalate is False
        assert v.reason == "ok"

    def test_empty_answer_does_not_escalate(self):
        """空答案不升级 —— 升级也不会凭空变出答案。"""
        v = evaluate_escalation(
            answer="   ",
            citation_report=_report([], [1]),
            hop=1,
            max_hops=2,
        )
        assert v.escalate is False
        assert v.reason == "empty_answer"

    def test_criteria_do_not_call_llm(self):
        """⭐ 判据不许碰 LLM —— 判据的成本必须是 0。

        守法: 直接断言模块里没有 LLM 入口 (monkeypatch 一个会炸的替身,
        调用它必然抛)。
        """
        import app.graph.escalation as esc

        assert not hasattr(esc, "get_llm")
        assert not hasattr(esc, "chat_invoke")
        assert not hasattr(esc, "invoke")


# ============================================================
# ② 硬上限
# ============================================================

class TestHopBudget:
    """跳数上限 —— 预算用完就不该再谈"该不该升级"。"""

    def test_max_hops_one_disables_escalation_entirely(self):
        """⭐ 回滚开关: SUPERVISOR_MAX_HOPS=1 → 永远单跳。

        这条是整个回环改造的**逃生舱**: 出问题把它改回 1, 行为就回到
        重构前。所以它必须被测, 且必须是"一条判据都不触发"。
        """
        for report, answer in (
            (_report([9], [1]), "引用了不存在的[9]"),
            (_report([], [1]), "一个都没引"),
            (_report([1], [1]), "引用正常"),
        ):
            v = evaluate_escalation(
                answer=answer, citation_report=report, hop=1, max_hops=1
            )
            assert v.escalate is False
            assert v.reason == "hop_limit_disabled"

    def test_hop_limit_reached_blocks_second_escalation(self):
        """第 2 轮已经用完预算 → 不许再升级。"""
        v = evaluate_escalation(
            answer="引用了不存在的[9]",
            citation_report=_report([9], [1]),
            hop=2,
            max_hops=2,
        )
        assert v.escalate is False
        assert v.reason == "hop_limit_reached"

    def test_budget_is_checked_before_signals(self):
        """预算用完时, 不该再报"建议升级"这种自相矛盾的结论。"""
        v = evaluate_escalation(
            answer="引用了不存在的[9]",
            citation_report=_report([9], [1]),
            hop=5,
            max_hops=2,
        )
        assert v.escalate is False
        assert "unknown_citations" not in v.signals

    def test_no_agent_left_blocks_escalation(self):
        """没人可接了 → 不升级 (升级了也派不出去)。"""
        v = evaluate_escalation(
            answer="一个都没引",
            citation_report=_report([], [1]),
            hop=1,
            max_hops=2,
            used_agents=["knowledge_agent", "business_agent"],
            available_agents=["knowledge_agent", "business_agent"],
        )
        assert v.escalate is False
        assert v.reason == "no_agent_left"


# ============================================================
# ③ 第二跳必须换人
# ============================================================

class _FakeResponse:
    def __init__(self, tool_name: str):
        self.tool_calls = [{"name": tool_name, "args": {}, "id": "call_1"}]
        self.content = ""


class _FakeLLM:
    """记录 bind_tools 收到哪些工具的模型替身。"""

    def __init__(self):
        self.bound_tool_names: list[str] = []

    def bind_tools(self, tools):
        self.bound_tool_names = [t.name for t in tools]
        return self


class TestSecondHopMustChangeAgent:
    def test_used_agent_is_removed_from_tool_table(self, monkeypatch):
        """⭐ 第二跳不许再派同一个 agent。

        不摘的后果: "第二跳"只是把第一跳重跑一遍 —— 成本翻倍,
        答案一模一样, 而 trace 里看着像"确实跑了两跳"。
        """
        from app.graph import supervisor as sup

        fake = _FakeLLM()
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)

        target_tool = ""
        for name, node in sup.TOOL_TO_NODE.items():
            if node == "business_agent":
                target_tool = name
                break
        assert target_tool, "profile 里必须有 business_agent 的派单工具"

        monkeypatch.setattr(
            sup, "chat_invoke", lambda *a, **k: _FakeResponse(target_tool)
        )

        state = _state(
            intent="knowledge",
            dispatch_log=[
                {"hop": 1, "type": "dispatch", "decision": "knowledge_agent",
                 "source": "llm"}
            ],
        )
        out = sup.SupervisorAgent()(state)

        used_tool = ""
        for name, node in sup.TOOL_TO_NODE.items():
            if node == "knowledge_agent":
                used_tool = name
                break
        assert used_tool not in fake.bound_tool_names, (
            "第二跳仍把上一跳用过的 agent 挂在工具表里 —— "
            "LLM 很可能再挑它, 于是第二跳只是重跑第一跳"
        )
        assert out["supervisor_decision"] == "business_agent"

    def test_first_hop_keeps_full_tool_table(self, monkeypatch):
        """对照组: 第一跳**不能**摘工具 —— 否则永远只有一个候选。

        2026-10-26: 工具表 = 业务派单工具 + 咨询工具(预算未用尽时)。
        断言改为"恰好等于两者之和" —— 少了说明第一跳在摘工具(本守卫的
        原意), 多了说明工具表混进了不该有的东西。
        """
        from app.graph import supervisor as sup

        fake = _FakeLLM()
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)
        target_tool = next(
            n for n, node in sup.TOOL_TO_NODE.items() if node == "business_agent"
        )
        monkeypatch.setattr(
            sup, "chat_invoke", lambda *a, **k: _FakeResponse(target_tool)
        )

        out = sup.SupervisorAgent()(_state(intent="knowledge"))
        expected = len(sup.SUPERVISOR_AGENT_TOOLS) + len(sup.CHIEF_CONSULT_TOOLS)
        assert len(fake.bound_tool_names) == expected
        assert out["supervisor_decision"] == "business_agent"


# ============================================================
# ④ 侧车字段
# ============================================================

class TestSidecarFields:
    def test_sidecar_keys_are_declared_in_agent_state(self):
        """⭐ 未在 AgentState 声明的 key 会被 LangGraph **静默丢弃**。

        这条是本项目反复踩过的坑 —— 症状永远是"功能不生效但没有报错"。
        """
        from app.graph.state import AgentState

        for key in ("dispatch_log", "citations", "degradations"):
            assert key in AgentState.__annotations__, (
                f"AgentState 没声明 {key} —— LangGraph 会静默丢弃它"
            )

    def test_safety_node_writes_sidecar_fields(self):
        """安全层必须把引用/降级/升级判定**写回 state**。"""
        from app.agents.safety import SafetyComplianceAgent

        state = _state(
            intent="knowledge",
            agent_outputs={"knowledge": "支付网关默认 1000 QPS[1]"},
            retrieval_results={"context_text": _ctx(1, 2), "merged": [{"a": 1}]},
        )
        out = SafetyComplianceAgent()(state)

        assert out["citations"], "citations 没写回"
        assert out["citations"][0]["index"] == 1
        assert out["citations"][0]["cited"] is True
        assert out["citations"][0]["source"] == "向量检索"
        assert out["dispatch_log"], "dispatch_log 没写回"
        assert out["dispatch_log"][-1]["type"] == "escalation"

    def test_safety_node_records_unknown_citation_as_degradation(self):
        """引用了不存在的编号 → 必须**同时**是降级记录。"""
        from app.agents.safety import SafetyComplianceAgent

        state = _state(
            intent="knowledge",
            agent_outputs={"knowledge": "阈值 1000[9]"},
            retrieval_results={"context_text": _ctx(1, 2), "merged": [{"a": 1}]},
        )
        out = SafetyComplianceAgent()(state)

        reasons = {(d["stage"], d["reason"]) for d in out["degradations"]}
        assert ("citation", "unknown_citation") in reasons
        unknown = [c for c in out["citations"] if c.get("unknown")]
        assert unknown and unknown[0]["index"] == 9

    def test_safety_escalation_uses_unmodified_answer(self):
        """⭐ 升级判据必须读**原文**, 不能读安全层改写后的文本。

        安全层追加的免责声明含"联系运维", 那是转人工关键词 ——
        拿改写后的文本判定就会自触发升级。
        """
        from app.agents.safety import DISCLAIMER, SafetyComplianceAgent

        assert "联系运维" in DISCLAIMER, (
            "前置假设变了: 免责声明里不再含转人工关键词, "
            "这条守卫就测不到它想测的东西"
        )

        state = _state(
            intent="knowledge",
            agent_outputs={"knowledge": "支付网关默认 1000 QPS[1]"},
            retrieval_results={"context_text": _ctx(1), "merged": [{"a": 1}]},
        )
        out = SafetyComplianceAgent()(state)

        last = out["dispatch_log"][-1]
        assert last["escalate"] is False, (
            "答案引用合规却被判升级 —— 判据很可能读的是安全层改写后的文本"
        )

    def test_dispatch_log_append_returns_full_list(self):
        """⭐ LangGraph 的 state 更新是覆盖式的: 只能回传**完整列表**。

        回传增量 = 把历史清空 —— 症状是"第二跳不知道自己第一跳派过谁",
        于是又派同一个 agent, 而 trace 里只看得见一条记录。
        """
        from app.graph.dispatch_log import append, current_hop, entries, used_agents

        state = _state(
            dispatch_log=[
                {"hop": 1, "type": "dispatch", "decision": "knowledge_agent",
                 "source": "llm"},
            ]
        )
        assert len(entries(state)) == 1
        assert current_hop(state) == 1
        assert used_agents(state) == ["knowledge_agent"]

        new_log = append(state, {"hop": 1, "type": "escalation", "escalate": False})
        assert len(new_log) == 2, "append 必须返回完整列表"
        assert new_log[0]["decision"] == "knowledge_agent"

    def test_route_after_safety_reads_escalation_entry(self):
        """路由只看**最后一条**是不是"要升级"的升级判定记录。"""
        from app.graph.supervisor import route_after_safety

        escalating = _state(
            dispatch_log=[
                {"hop": 1, "type": "dispatch", "decision": "knowledge_agent"},
                {"hop": 1, "type": "escalation", "escalate": True},
            ]
        )
        assert route_after_safety(escalating) == "supervisor"

        not_escalating = _state(
            dispatch_log=[
                {"hop": 1, "type": "dispatch", "decision": "knowledge_agent"},
                {"hop": 1, "type": "escalation", "escalate": False},
            ]
        )
        assert route_after_safety(not_escalating) == "answer_fusion"

    def test_route_after_safety_ignores_dispatch_entry(self):
        """最后一条是"派单"而不是"升级判定"时 → 进融合, 不许误判成回环。"""
        from app.graph.supervisor import route_after_safety

        state = _state(
            dispatch_log=[
                {"hop": 1, "type": "escalation", "escalate": True},
                {"hop": 2, "type": "dispatch", "decision": "business_agent"},
            ]
        )
        assert route_after_safety(state) == "answer_fusion"


# ============================================================
# 图拓扑
# ============================================================

class TestGraphTopology:
    def test_safety_has_conditional_edge_to_supervisor(self):
        """安全层之后必须能回到 supervisor —— 回环得有路可走。"""
        from app.graph.supervisor import build_supervisor_graph

        graph = build_supervisor_graph()
        edges = {
            (e.source, e.target)
            for e in graph.get_graph().edges
        }
        assert ("safety_compliance", "supervisor") in edges
        assert ("safety_compliance", "answer_fusion") in edges


# ============================================================
# 引用校验器 (侧车 citations 的数据源)
# ============================================================

class TestCitationValidator:
    def test_reports_unknown_and_uncited(self):
        from app.agents.citation import validate_citations

        report = validate_citations("引用了[1]和[9]", _ctx(1, 2))
        assert report["cited"] == [1, 9]
        assert report["available"] == [1, 2]
        assert report["unknown"] == [9]
        assert report["uncited"] == [2]
        assert report["valid"] is False

    def test_context_entries_expose_source_label(self):
        from app.agents.citation import context_citation_sources

        sources = context_citation_sources(_ctx(1, 2))
        assert sources == {1: "向量检索", 2: "向量检索"}

    def test_build_entries_marks_cited_and_uncited(self):
        from app.agents.citation import build_citation_entries, validate_citations

        report = validate_citations("引用了[1]", _ctx(1, 2))
        entries = build_citation_entries(report, _ctx(1, 2))
        by_index = {e["index"]: e for e in entries}
        assert by_index[1]["cited"] is True
        assert by_index[2]["cited"] is False, (
            "未引用的证据也要列出来 —— 否则'召回了8条只引了2条'这个信号消失了"
        )


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-v"])
