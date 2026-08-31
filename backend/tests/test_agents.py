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
    state = create_initial_state("重疾理赔需要什么材料？")
    assert state["intent"] == ""
    assert len(state["messages"]) == 1
    assert state["messages"][0].content == "重疾理赔需要什么材料？"


def test_safety_agent_disclaimer():
    """测试安全 Agent 追加保险合同声明"""
    agent = SafetyComplianceAgent()
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="product",
        entities=[],
        retrieval_results={},
        agent_outputs={"product": "康宁终身重疾险覆盖120种重大疾病"},
        safety_checks={},
        conversation_id="test",
        turn_count=0,
        unresolved_count=0,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("product", "")
    assert "具体保障内容" in output or "保险合同条款" in output
    assert result["safety_checks"]["disclaimer_added"]


def test_safety_agent_claim_timeline():
    """测试安全 Agent 理赔时效提示"""
    agent = SafetyComplianceAgent()
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="claim",
        entities=[],
        retrieval_results={},
        agent_outputs={"claim": "重疾理赔需要诊断证明和病理报告"},
        safety_checks={},
        conversation_id="test",
        turn_count=0,
        unresolved_count=0,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("claim", "")
    assert "30" in output  # 理赔时效提示含"30日"
    assert result["safety_checks"].get("claim_timeline_added")


def test_safety_agent_investment_risk():
    """测试安全 Agent 投资型产品风险提示"""
    agent = SafetyComplianceAgent()
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="product",
        entities=[],
        retrieval_results={},
        agent_outputs={"product": "福禄年金保险60岁起每年领取年金，万能账户复利增值"},
        safety_checks={},
        conversation_id="test",
        turn_count=0,
        unresolved_count=0,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("product", "")
    assert "不保证收益" in output or "风险提示" in output
    assert result["safety_checks"].get("risk_warning_added")


def test_safety_agent_transfer():
    """测试安全 Agent 转人工判定"""
    agent = SafetyComplianceAgent()
    state = AgentState(
        messages=[HumanMessage(content="test")],
        intent="product",
        entities=[],
        retrieval_results={},
        agent_outputs={"product": "康宁终身重疾险覆盖120种重大疾病"},
        safety_checks={},
        conversation_id="test",
        turn_count=0,
        unresolved_count=5,
    )

    result = agent(state)
    output = result.get("agent_outputs", {}).get("product", "")
    assert "转" in output or "联系" in output
    assert result["safety_checks"]["should_transfer"]