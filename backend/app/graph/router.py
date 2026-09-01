"""
================================================================
模块名: router.py
作用: LangGraph 条件路由 — 6 意图 4 业务分支

路由结构:
  intent_recognition
    ├─→ general_conversation → answer_fusion → END
    ├─→ transfer → answer_fusion → END
    └─→ entity_extraction
          ├─→ knowledge_agent → safety_compliance → answer_fusion → END
          ├─→ business_agent → safety_compliance → answer_fusion → END
          ├─→ troubleshooting → safety_compliance → answer_fusion → END
          └─→ claim_agent → safety_compliance → answer_fusion → END
================================================================
"""

from langgraph.graph import StateGraph, END
from app.graph.state import AgentState
from app.agents.intent import IntentRecognitionAgent
from app.agents.entity import EntityExtractionAgent
from app.agents.knowledge import KnowledgeAgent
from app.agents.business import BusinessAgent
from app.agents.troubleshoot import TroubleshootingAgent
from app.agents.claim import ClaimAgent
from app.agents.safety import SafetyComplianceAgent
from app.agents.fusion import AnswerFusionAgent
from app.agents.general import GeneralConversationAgent


def route_after_intent(state: AgentState) -> str:
    """意图识别后的路由: 业务分支/闲聊/转人工"""
    intent = state.get("intent", "general")
    if intent == "general":
        return "general_conversation"
    elif intent == "transfer":
        return "answer_fusion"
    else:
        return "entity_extraction"


def route_after_entity(state: AgentState) -> str:
    """实体抽取后分发到具体业务 Agent"""
    intent = state.get("intent", "knowledge")
    agent_map = {
        "knowledge": "knowledge_agent",
        "business": "business_agent",
        "troubleshoot": "troubleshooting",
        "claim": "claim_agent",
    }
    return agent_map.get(intent, "knowledge_agent")


def build_graph() -> StateGraph:
    """构建 LangGraph StateGraph"""
    workflow = StateGraph(AgentState)

    # 初始化 Agent
    intent_agent = IntentRecognitionAgent()
    entity_agent = EntityExtractionAgent()
    knowledge_agent = KnowledgeAgent()
    business_agent = BusinessAgent()
    troubleshoot_agent = TroubleshootingAgent()
    claim_agent = ClaimAgent()
    safety_agent = SafetyComplianceAgent()
    fusion_agent = AnswerFusionAgent()
    general_agent = GeneralConversationAgent()

    # 添加节点
    workflow.add_node("intent_recognition", intent_agent)
    workflow.add_node("entity_extraction", entity_agent)
    workflow.add_node("knowledge_agent", knowledge_agent)
    workflow.add_node("business_agent", business_agent)
    workflow.add_node("troubleshooting", troubleshoot_agent)
    workflow.add_node("claim_agent", claim_agent)
    workflow.add_node("safety_compliance", safety_agent)
    workflow.add_node("answer_fusion", fusion_agent)
    workflow.add_node("general_conversation", general_agent)

    # 入口
    workflow.set_entry_point("intent_recognition")

    # 意图识别后条件路由
    workflow.add_conditional_edges(
        "intent_recognition",
        route_after_intent,
        {
            "entity_extraction": "entity_extraction",
            "general_conversation": "general_conversation",
            "answer_fusion": "answer_fusion",
        },
    )

    # 实体抽取后条件路由（4 业务分支）
    workflow.add_conditional_edges(
        "entity_extraction",
        route_after_entity,
        {
            "knowledge_agent": "knowledge_agent",
            "business_agent": "business_agent",
            "troubleshooting": "troubleshooting",
            "claim_agent": "claim_agent",
        },
    )

    # 所有业务 Agent → 安全合规（强制收敛）
    workflow.add_edge("knowledge_agent", "safety_compliance")
    workflow.add_edge("business_agent", "safety_compliance")
    workflow.add_edge("troubleshooting", "safety_compliance")
    workflow.add_edge("claim_agent", "safety_compliance")

    # 安全合规 → 答案融合
    workflow.add_edge("safety_compliance", "answer_fusion")

    # 通用对话 → 答案融合
    workflow.add_edge("general_conversation", "answer_fusion")

    # 答案融合 → 结束
    workflow.add_edge("answer_fusion", END)

    return workflow.compile()


_graph = None


def get_graph() -> StateGraph:
    """获取编译后的 LangGraph 单例"""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph