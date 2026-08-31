"""
================================================================
模块名: router.py
作用: LangGraph 条件路由 — 根据意图决定后续节点

设计思路:
  1. 7 路条件路由: product/troubleshoot/order/policy/claim → 业务分支
     general → 闲聊分支（跳过安全检查）
     transfer → 直接融合（转人工）
  2. 所有业务分支强制收敛到 Safety & Compliance
  3. claim 是保险垂类核心场景，独立 Agent 处理
================================================================
"""

from langgraph.graph import StateGraph, END
from app.graph.state import AgentState
from app.agents.intent import IntentRecognitionAgent
from app.agents.entity import EntityExtractionAgent
from app.agents.product import ProductQAAgent
from app.agents.troubleshoot import TroubleshootingAgent
from app.agents.order_account import OrderAccountAgent
from app.agents.policy import PolicyComplianceAgent
from app.agents.claim import ClaimAgent
from app.agents.safety import SafetyComplianceAgent
from app.agents.fusion import AnswerFusionAgent
from app.agents.general import GeneralConversationAgent


# ============================================================
# 条件路由函数
# ============================================================

def route_after_intent(state: AgentState) -> str:
    """
    意图识别后的路由

    返回下一个节点名称:
      - product/troubleshoot/order/policy/claim → entity_extraction（业务分支）
      - general → general_conversation（闲聊分支）
      - transfer → answer_fusion（转人工分支）
    """
    intent = state.get("intent", "general")

    if intent == "general":
        return "general_conversation"
    elif intent == "transfer":
        return "answer_fusion"
    else:
        # product, troubleshoot, order, policy, claim 走业务分支
        return "entity_extraction"


def route_after_entity(state: AgentState) -> str:
    """
    实体抽取后的路由 — 根据意图分发到具体业务 Agent

    所有业务 Agent 最终强制收敛到 safety_compliance
    """
    intent = state.get("intent", "product")

    agent_map = {
        "product": "product_qa",
        "troubleshoot": "troubleshooting",
        "order": "order_account",
        "policy": "policy_compliance",
        "claim": "claim_agent",
    }

    return agent_map.get(intent, "product_qa")


# ============================================================
# 构建 LangGraph 管线
# ============================================================

def build_graph() -> StateGraph:
    """
    构建完整的 LangGraph StateGraph

    节点流程:
      intent_recognition
        ├─→ general_conversation ──→ answer_fusion ──→ END
        ├─→ transfer ──→ answer_fusion ──→ END
        └─→ entity_extraction
              └─→ product_qa / troubleshooting / order_account
                  / policy_compliance / claim_agent
                    └─→ safety_compliance（强制收敛）
                          └─→ answer_fusion ──→ END
    """
    workflow = StateGraph(AgentState)

    # 初始化 Agent 实例
    intent_agent = IntentRecognitionAgent()
    entity_agent = EntityExtractionAgent()
    product_agent = ProductQAAgent()
    troubleshoot_agent = TroubleshootingAgent()
    order_agent = OrderAccountAgent()
    policy_agent = PolicyComplianceAgent()
    claim_agent = ClaimAgent()
    safety_agent = SafetyComplianceAgent()
    fusion_agent = AnswerFusionAgent()
    general_agent = GeneralConversationAgent()

    # 添加节点
    workflow.add_node("intent_recognition", intent_agent)
    workflow.add_node("entity_extraction", entity_agent)
    workflow.add_node("product_qa", product_agent)
    workflow.add_node("troubleshooting", troubleshoot_agent)
    workflow.add_node("order_account", order_agent)
    workflow.add_node("policy_compliance", policy_agent)
    workflow.add_node("claim_agent", claim_agent)
    workflow.add_node("safety_compliance", safety_agent)
    workflow.add_node("answer_fusion", fusion_agent)
    workflow.add_node("general_conversation", general_agent)

    # 入口
    workflow.set_entry_point("intent_recognition")

    # 意图识别后的条件路由
    workflow.add_conditional_edges(
        "intent_recognition",
        route_after_intent,
        {
            "entity_extraction": "entity_extraction",
            "general_conversation": "general_conversation",
            "answer_fusion": "answer_fusion",
        },
    )

    # 实体抽取后的条件路由
    workflow.add_conditional_edges(
        "entity_extraction",
        route_after_entity,
        {
            "product_qa": "product_qa",
            "troubleshooting": "troubleshooting",
            "order_account": "order_account",
            "policy_compliance": "policy_compliance",
            "claim_agent": "claim_agent",
        },
    )

    # 所有业务 Agent → 安全合规（强制收敛）
    workflow.add_edge("product_qa", "safety_compliance")
    workflow.add_edge("troubleshooting", "safety_compliance")
    workflow.add_edge("order_account", "safety_compliance")
    workflow.add_edge("policy_compliance", "safety_compliance")
    workflow.add_edge("claim_agent", "safety_compliance")

    # 安全合规 → 答案融合
    workflow.add_edge("safety_compliance", "answer_fusion")

    # 通用对话 → 答案融合
    workflow.add_edge("general_conversation", "answer_fusion")

    # 答案融合 → 结束
    workflow.add_edge("answer_fusion", END)

    return workflow.compile()


# 全局单例
_graph = None


def get_graph() -> StateGraph:
    """获取编译后的 LangGraph 单例"""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph