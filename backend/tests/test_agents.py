"""
================================================================
测试: Agent 层
================================================================
"""

import pytest
from app.agents.safety import SafetyComplianceAgent
from app.graph.state import AgentState, create_initial_state
from langchain_core.messages import HumanMessage


def test_create_initial_state():
    """测试创建初始状态"""
    state = create_initial_state("支付网关报 ERR-SYS5001 怎么处理？")
    assert state["intent"] == ""
    assert len(state["messages"]) == 1
    assert state["messages"][0].content == "支付网关报 ERR-SYS5001 怎么处理？"


def test_safety_agent_disclaimer():
    """测试安全 Agent 追加信息声明"""
    agent = SafetyComplianceAgent()
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="knowledge",
        entities=[],
        retrieval_results={},
        agent_outputs={"knowledge": "支付网关负责处理支付请求的回调"},
        safety_checks={},
        conversation_id="test",
        turn_count=0,
        unresolved_count=0,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("knowledge", "")
    assert "技术文档" in output or "系统实际配置" in output
    assert result["safety_checks"]["disclaimer_added"]


def test_safety_agent_ticket_timeline():
    """测试安全 Agent 工单时效提示"""
    agent = SafetyComplianceAgent()
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="claim",
        entities=[],
        retrieval_results={},
        agent_outputs={"claim": "工单提交后由运维值班人员处理"},
        safety_checks={},
        conversation_id="test",
        turn_count=0,
        unresolved_count=0,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("claim", "")
    assert "P1" in output or "4" in output  # 工单时效提示
    assert result["safety_checks"].get("ticket_timeline_added")


def test_safety_agent_confidential_notice():
    """测试安全 Agent 保密提示"""
    agent = SafetyComplianceAgent()
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="knowledge",
        entities=[],
        retrieval_results={},
        agent_outputs={"knowledge": "内部系统的架构设计和生产环境部署拓扑"},
        safety_checks={},
        conversation_id="test",
        turn_count=0,
        unresolved_count=0,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("knowledge", "")
    assert "内部资料" in output or "不得外传" in output
    assert result["safety_checks"].get("confidential_notice_added")


def test_safety_agent_transfer():
    """测试安全 Agent 转人工判定"""
    agent = SafetyComplianceAgent()
    # ⚠️ 未解决轮次不再是"外部喂进来的输入", 而是由 safety 依据**本轮回答**
    #   结算出来的连续计数。这里模拟"连续 5 轮都没答上来"的真实形态:
    #   上一轮已累计 5, 且**本轮回答同样是没答上来**。
    #   (旧测试给的是 5 + 一个正常回答 —— 那是个自相矛盾的状态:
    #    说"连续 5 轮未解决", 本轮却答上来了。计数器的语义是"连续",
    #    答上来就清零, 所以那种组合在生产里不会, 也不该被当成有效用例。)
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="knowledge",
        entities=[],
        retrieval_results={},
        agent_outputs={"knowledge": "抱歉，我未找到相关的配置文档。"},
        safety_checks={},
        conversation_id="test",
        turn_count=5,
        unresolved_count=5,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("knowledge", "")
    assert "转" in output or "联系" in output
    assert result["safety_checks"]["should_transfer"]