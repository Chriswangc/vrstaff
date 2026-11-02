"""
================================================================
模块名: tests/graph/test_chief_consult_loop_guard.py
作用: 主管↔员工咨询回环 + supervisor「主管 persona」升级的守卫测试
级别: 2026-10-26 主管编排升级

守卫的性质 (每条都要能变红 —— 见 verify_e2e_catches_regressions.py):
  1. 咨询回环的**硬预算**: await_reply 派单答完后回 supervisor, 超预算
     / 开关关闭 / 预算为 0 一律不再回环 —— 没有这条, 主管与员工可以
     无限对话下去, 每轮都是一整套检索+LLM。
  2. 咨询派单的**完整性**: current_employee / consult_question /
     await_reply 三样必须同时落 —— 缺 current_employee 员工节点认不出
     自己, 缺 await_reply 回环断, 缺 consult_question 追问丢失。
  3. consult_question **消费即清**: 员工作答后必须回传空串 —— 不然
     用户下一轮问了新问题, 员工还在回答上一轮的追问 (state 更新是
     按键覆盖的, 不回传 = 残留)。
  4. 员工对话的回环轮**维度不混** (D1 修复): supervisor 必须知道
     "这是谁的对话", 系统消息里要有受理人 —— 否则第二跳会把岗位对话
     派给 IT 域业务 agent (用户在和财务专员对话, 换成知识管家作答)。
  5. intent_mismatches **不把员工节点派单记成打架** (D2 修复):
     岗位与意图是正交维度, 假告警会把真错位淹没在噪声里。
  6. 咨询工具表与员工注册表**同源**: 加员工忘生成工具 → consult 不到;
     删员工留残工具 → LLM 会调用一个路由不到的工具。
  7. 虚拟前台 (front_desk) 注册完整性。
  8. 预算用尽后 consult 工具必须从工具表摘除 (supervisor 侧的第一道闸)。
  9. 已收员工答复必须注入 supervisor prompt (综合作答的原料)。

对应产品代码: app/graph/supervisor.py / app/agents/employees.py /
             app/graph/dispatch_log.py / app/domain/employees_profiles/front_desk.py
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.graph.state import create_initial_state

# 员工节点会装配 extensions 里绑定的 MCP server(真实 stdio 子进程)。
# 本文件只验编排语义, 不需要真扩展源 ⇒ 文件级闸门(conftest mcp_guard 建议①)。
from tests._hermetic import no_extensions


@pytest.fixture(autouse=True)
def _no_extension_sources():
    with no_extensions():
        yield


def _state(**overrides) -> dict:
    state = create_initial_state(user_message="报销额度是多少?")
    state.update(overrides)
    return state


class _FakeLLM:
    """记录 bind_tools 收到哪些工具、以及 system/human 消息原文的模型替身。"""

    def __init__(self):
        self.bound_tool_names: list[str] = []
        self.calls: list[dict] = []

    def bind_tools(self, tools):
        self.bound_tool_names = [t.name for t in tools]
        return self

    def invoke(self, messages):
        self.calls.append({"messages": messages})
        return self._response

    def respond_with(self, response):
        self._response = response
        return self


class _ToolCallResponse:
    """带一个工具调用的 LLM 响应替身。"""

    def __init__(self, tool_name: str, args: dict | None = None):
        self.tool_calls = [{"name": tool_name, "args": args or {}, "id": "call_1"}]
        self.content = ""


class _ContentResponse:
    """无工具调用、纯正文作答的 LLM 响应替身 (主管综合作答)。"""

    def __init__(self, content: str):
        self.tool_calls = []
        self.content = content


def _consult_dispatch(state: dict, node: str = "finance_employee") -> dict:
    """往 state 塞一条"主管咨询员工"的派单记录 (await_reply=True)。"""
    state["dispatch_log"] = [
        {
            "hop": 1,
            "type": "dispatch",
            "decision": node,
            "intent_node": "business_agent",
            "source": "llm",
            "tool": "consult_finance",
            "employee": "finance",
            "await_reply": True,
        }
    ]
    return state


# ============================================================
# ① 咨询回环的硬预算 (route_after_safety)
# ============================================================


class TestConsultLoopBudget:
    """没有硬预算的回环 = 主管与员工可以无限对话, 每轮一整套检索+LLM。"""

    def test_await_reply_within_budget_returns_to_supervisor(self):
        from app.graph import supervisor as sup

        state = _consult_dispatch(_state())
        assert sup.route_after_safety(state) == "supervisor"

    def test_budget_exhausted_goes_to_fusion(self):
        """已用次数 > 预算 → 不再回环, 直接进融合。"""
        from app.graph import supervisor as sup

        state = _consult_dispatch(_state())
        # 第 1 次咨询已答完 (await_reply 在场), 再塞两条历史 → 共 3 次 > 2
        state["dispatch_log"] = state["dispatch_log"] + [
            {"hop": 2, "type": "dispatch", "decision": "finance_employee",
             "intent_node": "business_agent", "source": "llm",
             "tool": "consult_finance", "await_reply": True},
            {"hop": 3, "type": "dispatch", "decision": "finance_employee",
             "intent_node": "business_agent", "source": "llm",
             "tool": "consult_finance", "await_reply": True},
        ]
        assert sup.route_after_safety(state) == "answer_fusion"

    def test_max_rounds_zero_disables_loop(self):
        """CHIEF_CONSULT_MAX_ROUNDS=0 = 回滚开关: 咨询一次后直接进融合。"""
        from app.config import settings
        from app.graph import supervisor as sup

        old = settings.CHIEF_CONSULT_MAX_ROUNDS
        settings.CHIEF_CONSULT_MAX_ROUNDS = 0
        try:
            state = _consult_dispatch(_state())
            assert sup.route_after_safety(state) == "answer_fusion"
        finally:
            settings.CHIEF_CONSULT_MAX_ROUNDS = old

    def test_disabled_switch_goes_to_fusion(self):
        from app.config import settings
        from app.graph import supervisor as sup

        old = settings.CHIEF_CONSULT_ENABLED
        settings.CHIEF_CONSULT_ENABLED = False
        try:
            state = _consult_dispatch(_state())
            assert sup.route_after_safety(state) == "answer_fusion"
        finally:
            settings.CHIEF_CONSULT_ENABLED = old

    def test_business_dispatch_without_await_reply_does_not_loop(self):
        """普通业务派单没有 await_reply → 单跳行为逐字不变 (黄金集路径)。"""
        from app.graph import supervisor as sup

        state = _state(dispatch_log=[
            {"hop": 1, "type": "dispatch", "decision": "business_agent",
             "intent_node": "business_agent", "source": "llm"},
        ])
        assert sup.route_after_safety(state) == "answer_fusion"

    def test_last_dispatch_is_the_judge_not_last_entry(self):
        """判据必须是"最近一条 **dispatch**" —— escalation 记录永远是最后
        一条, 拿 entries[-1] 判会把咨询回环判没。"""
        from app.graph import supervisor as sup

        state = _consult_dispatch(_state())
        state["dispatch_log"] = state["dispatch_log"] + [
            {"hop": 1, "type": "escalation", "escalate": False, "reason": "ok"},
        ]
        assert sup.route_after_safety(state) == "supervisor"


# ============================================================
# ② 咨询派单的完整性 (supervisor 咨询分支)
# ============================================================


class TestConsultDispatchCompleteness:
    def test_consult_dispatch_carries_employee_question_await(self, monkeypatch):
        from app.graph import supervisor as sup

        fake = _FakeLLM().respond_with(
            _ToolCallResponse("consult_finance", {"question": "差旅报销上限是多少?"})
        )
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)

        out = sup.SupervisorAgent()(_state(intent="business"))
        assert out["supervisor_decision"] == "finance_employee"
        assert out["current_employee"] == "finance", (
            "咨询派单必须带受理人 —— 员工节点按它认'我是谁', 转交判定也读它"
        )
        assert out["consult_question"] == "差旅报销上限是多少?"
        last = out["dispatch_log"][-1]
        assert last["type"] == "dispatch"
        assert last.get("await_reply") is True, "缺 await_reply → 答完不回主管, 回环断"
        assert last.get("employee") == "finance"

    def test_employee_node_is_routable_after_consult(self):
        """route_after_supervisor 必须认员工节点 —— 不认的话条件边查表落空。"""
        from app.graph import supervisor as sup

        state = _state()
        state["supervisor_decision"] = "front_desk_employee"
        assert sup.route_after_supervisor(state) == "front_desk_employee"

    def test_supervisor_edges_map_all_employee_nodes(self):
        """建图期校验: supervisor 的条件边映射表必须覆盖**每一个**员工节点
        —— 漏一个就是运行期 KeyError (项目已知坑, 与业务节点同款)。"""
        from app.graph import supervisor as sup

        g = sup.build_supervisor_graph()
        sup_node = g.get_graph().nodes["supervisor"]
        targets = {e.target for e in g.get_graph().edges if e.source == "supervisor"}
        for node in sup._EMPLOYEE_BY_ID.values():
            assert node in targets, (
                f"员工节点 {node} 不在 supervisor 的条件边映射表里 —— "
                "咨询派单到它会运行期 KeyError"
            )
        assert sup_node is not None


# ============================================================
# ③ consult_question 消费即清
# ============================================================


class TestConsultQuestionConsumed:
    def test_employee_prefers_consult_question_over_messages(self, monkeypatch):
        """员工必须优先回答主管的追问, 而不是 messages 里的老问题。"""
        from app.agents import employees as emp

        seen = []
        monkeypatch.setattr(emp, "grounded_retrieve", lambda question, linked_entities=None, top_k=None, *,
                            permitted_doc_ids=None, user_id=None, user_roles=None: {
            "merged": [], "context_text": "", "has_results": False, "is_high_risk": False,
            "vector_results": [], "bm25_results": [], "graph_results": [],
            "weknora_results": [], "reranked": False,
        })
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: seen.append(q) or "答复"  # type: ignore[method-assign]

        state = _state()
        state["messages"] = []  # 无用户消息也可, 追问优先
        state["current_employee"] = "it_support"
        state["consult_question"] = "你说的是哪套审批链?"
        agent(state)
        assert seen and seen[0] == "你说的是哪套审批链?", (
            "员工没有优先回答主管的追问 —— 咨询回环会答非所问"
        )

    def test_employee_clears_consult_question_after_answering(self, monkeypatch):
        """消费即清: 不回传空串 → 追问残留到下一轮 (handoff_rejected_reason
        同款纪律)。"""
        from app.agents import employees as emp

        monkeypatch.setattr(emp, "grounded_retrieve", lambda question, linked_entities=None, top_k=None, *,
                            permitted_doc_ids=None, user_id=None, user_roles=None: {
            "merged": [], "context_text": "", "has_results": False, "is_high_risk": False,
            "vector_results": [], "bm25_results": [], "graph_results": [],
            "weknora_results": [], "reranked": False,
        })
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "答复"  # type: ignore[method-assign]

        state = _state()
        state["current_employee"] = "it_support"
        state["consult_question"] = "你说的是哪套审批链?"
        out = agent(state)
        assert out.get("consult_question") == "", (
            "员工作答后没有清空 consult_question —— 下一轮会残留上一轮的追问"
        )

    def test_self_intro_path_also_clears(self, monkeypatch):
        from app.agents import employees as emp

        agent = emp.ItSupportEmployee()
        state = _state(user_message="你是谁?")
        state["current_employee"] = "it_support"
        state["consult_question"] = "你是谁?"
        out = agent(state)
        assert out.get("consult_question") == ""

    def test_consult_question_declared_in_state(self):
        """未声明 = LangGraph 静默丢弃 = 整个追问机制消失而没有任何报错。"""
        from app.graph.state import AgentState

        assert "consult_question" in AgentState.__annotations__


# ============================================================
# ④ D1: 员工对话的回环轮维度不混
# ============================================================


class TestEmployeeConversationDimension:
    def test_supervisor_knows_who_the_conversation_is_with(self, monkeypatch):
        """员工对话回环轮: system 消息必须带受理人 —— 否则主管会把岗位对话
        派给 IT 域业务 agent (D1 缺陷: 用户在和财务专员对话, 换成知识管家)。"""
        from app.graph import supervisor as sup

        fake = _FakeLLM().respond_with(_ContentResponse("综合答复"))
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)
        monkeypatch.setattr(sup, "chat_invoke", lambda llm, msgs, node: llm.invoke(msgs))

        state = _state()
        state["current_employee"] = "finance"
        sup.SupervisorAgent()(state)

        system_text = str(fake.calls[0]["messages"][0].content)
        assert "财务专员" in system_text, (
            "员工对话回环轮的主管 prompt 没有受理人上下文 —— "
            "维度混淆 (D1) 会把岗位对话派给通用业务 agent"
        )

    def test_no_employee_context_on_plain_qa(self, monkeypatch):
        """通用问答路径**不带**员工上下文 —— 黄金集 prompt 逐字不变的前提。"""
        from app.graph import supervisor as sup

        fake = _FakeLLM().respond_with(_ContentResponse("直答"))
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)
        monkeypatch.setattr(sup, "chat_invoke", lambda llm, msgs, node: llm.invoke(msgs))

        sup.SupervisorAgent()(_state(intent="knowledge"))
        system_text = str(fake.calls[0]["messages"][0].content)
        assert "当前对话上下文" not in system_text


# ============================================================
# ⑤ D2: intent_mismatches 豁免员工节点
# ============================================================


class TestIntentMismatchExemption:
    def test_employee_node_dispatch_is_not_a_mismatch(self):
        """intent=business 派给 finance_employee 是岗位维度在正确工作,
        不是"上游分类与下游派单打架"。"""
        from app.graph.dispatch_log import intent_mismatches

        state = _state(intent="business")
        state["dispatch_log"] = [{
            "hop": 1, "type": "dispatch", "decision": "finance_employee",
            "intent_node": "business_agent", "source": "llm",
        }]
        assert intent_mismatches(state) == []

    def test_business_mismatch_still_reported(self):
        """豁免只对员工节点 —— 业务节点错位仍必须报 (守卫不能一起放掉)。"""
        from app.graph.dispatch_log import intent_mismatches

        state = _state(intent="knowledge")
        state["dispatch_log"] = [{
            "hop": 1, "type": "dispatch", "decision": "business_agent",
            "intent_node": "knowledge_agent", "source": "llm",
        }]
        assert len(intent_mismatches(state)) == 1

    def test_employee_node_set_is_derived_not_hardcoded(self):
        """豁免集合必须从注册表派生 —— 与 consult 工具同源, 加员工自动跟上。"""
        from app.domain.employees import load_employees
        from app.graph import supervisor as sup

        assert set(sup._EMPLOYEE_BY_ID.values()) == {
            spec.node for spec in load_employees().values()
        }


# ============================================================
# ⑥ 咨询工具表与注册表同源
# ============================================================


class TestConsultToolTableSync:
    def test_tool_names_cover_every_employee(self):
        from app.domain.employees import load_employees
        from app.graph import supervisor as sup

        expected = {f"consult_{eid}" for eid in load_employees()}
        actual = set(sup.CONSULT_TOOL_TO_NODE)
        assert actual == expected, (
            f"咨询工具表与员工注册表不同源: 缺 {expected - actual}, "
            f"多 {actual - expected} —— 缺则 consult 不到, 多则 LLM 会调用"
            "一个路由不到的工具"
        )

    def test_tool_targets_are_registered_employee_nodes(self):
        from app.graph import supervisor as sup

        assert set(sup.CONSULT_TOOL_TO_NODE.values()) == set(sup._EMPLOYEE_BY_ID.values())

    def test_budget_exhausted_strips_consult_tools(self, monkeypatch):
        """预算用尽后 consult 工具必须从工具表摘除 (supervisor 侧第一道闸;
        route_after_safety 是第二道)。"""
        from app.graph import supervisor as sup

        fake = _FakeLLM().respond_with(_ContentResponse("综合答复"))
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)
        monkeypatch.setattr(sup, "chat_invoke", lambda llm, msgs, node: llm.invoke(msgs))

        state = _state()
        state["dispatch_log"] = [
            {"hop": 1, "type": "dispatch", "decision": "finance_employee",
             "intent_node": "business_agent", "source": "llm",
             "tool": "consult_finance", "await_reply": True},
            {"hop": 2, "type": "dispatch", "decision": "finance_employee",
             "intent_node": "business_agent", "source": "llm",
             "tool": "consult_finance", "await_reply": True},
        ]
        sup.SupervisorAgent()(state)
        assert not any(n.startswith("consult_") for n in fake.bound_tool_names), (
            "咨询预算已用尽, consult 工具仍在工具表里 —— LLM 可以继续发起"
            "无预算的咨询, route_after_safety 的硬闸只能兜底不能预防"
        )


# ============================================================
# ⑦ 已收答复注入 + 综合作答
# ============================================================


class TestReplyInjectionAndSynthesis:
    def test_replies_are_injected_into_prompt(self, monkeypatch):
        """员工已答 → 主管 prompt 必须带答复摘要, 否则综合作答没有原料。"""
        from app.graph import supervisor as sup

        fake = _FakeLLM().respond_with(_ContentResponse("综合答复"))
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)
        monkeypatch.setattr(sup, "chat_invoke", lambda llm, msgs, node: llm.invoke(msgs))

        state = _state()
        state["agent_outputs"] = {"knowledge": "差旅报销上限是每日 400 元[1]"}
        state["dispatch_log"] = [
            {"hop": 1, "type": "dispatch", "decision": "finance_employee",
             "intent_node": "business_agent", "source": "llm",
             "tool": "consult_finance", "employee": "finance", "await_reply": True},
            {"hop": 1, "type": "produce", "node": "finance_employee",
             "output_key": "knowledge"},
        ]
        sup.SupervisorAgent()(state)
        human_text = str(fake.calls[0]["messages"][-1].content)
        assert "已收到的员工答复" in human_text
        assert "400 元" in human_text

    def test_synthesis_direct_answer_routes_to_safety(self):
        """综合作答 = direct 正文兜底 → safety → fusion 本跳产出优先选中
        supervisor 键 (零新增融合逻辑)。"""
        from app.graph import supervisor as sup

        state = _state()
        state["supervisor_decision"] = "direct"
        assert sup.route_after_supervisor(state) == "safety_compliance"

    def test_no_replies_no_injection(self, monkeypatch):
        """没有员工产出 → prompt 不带答复段 (黄金集路径的 prompt 形状不变)。"""
        from app.graph import supervisor as sup

        fake = _FakeLLM().respond_with(_ContentResponse("直答"))
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)
        monkeypatch.setattr(sup, "chat_invoke", lambda llm, msgs, node: llm.invoke(msgs))

        sup.SupervisorAgent()(_state(intent="knowledge"))
        human_text = str(fake.calls[0]["messages"][-1].content)
        assert "已收到的员工答复" not in human_text


# ============================================================
# ⑧ 虚拟前台 (front_desk) 注册完整性
# ============================================================


class TestFrontDeskRegistration:
    def test_registered_with_dispatch_targets(self):
        from app.domain.employees import load_employees

        spec = load_employees().get("front_desk")
        assert spec is not None, "虚拟前台没进注册表"
        assert spec.node == "front_desk_employee"
        assert spec.intent == "general", "员工路径不跑 intent LLM, 这个值是唯一来源"
        # 前台可转交全部业务岗位; 反向无人转回前台 (防环 + 无业务意义)
        assert set(spec.handoff_targets) == {
            "it_support", "hr_assistant", "finance", "sales", "ops", "researcher",
        }

    def test_node_is_in_graph_and_whitelist(self):
        from app.domain.loader import GRAPH_NODES
        from app.graph import supervisor as sup

        assert "front_desk_employee" in sup.EMPLOYEE_NODES
        assert "front_desk_employee" in GRAPH_NODES
        g = sup.build_supervisor_graph()
        assert "front_desk_employee" in g.get_graph().nodes

    def test_output_key_in_fusion_priority(self):
        """output_key 不在 fusion_priority = 答案永远选不中 (岗位白上岗)。"""
        from app.agents.employees import FrontDeskEmployee
        from app.domain.loader import get_profile

        assert FrontDeskEmployee.output_key in get_profile().fusion_priority

    def test_duties_non_empty(self):
        """duties 是 system_prompt 与'你能干什么'自述的唯一真相源 ——
        空 duties = 前台说不清自己是干什么的 (D 节事故同款)。"""
        from app.domain.employees import load_employees

        assert load_employees()["front_desk"].duties

    def test_handoff_back_to_front_desk_is_rejected(self):
        """任何员工转回前台都必须被拒 —— 前台不承接后续工作。"""
        from app.domain.employees import can_handoff, load_employees

        reg = load_employees()
        for eid in reg:
            if eid == "front_desk":
                continue
            assert not can_handoff(reg, eid, "front_desk"), (
                f"{eid} 能转回前台 —— 转回一个不承接工作的岗位没有业务意义, "
                "只会让转交链多一次无效弹跳"
            )
