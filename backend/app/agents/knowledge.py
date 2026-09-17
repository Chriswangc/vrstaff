"""
================================================================
模块名: knowledge.py
作用: 知识管家 Agent — 内部系统文档/配置/功能查询

设计思路:
  1. knowledge vs business 边界:
     → knowledge: "系统有什么功能""怎么配置""这个参数是什么"
     → business: "业务流程怎么跑的""端到端链路是怎样的"
  2. 基于 GraphRAG 检索结果回答，不凭记忆编造
  3. Grounded-ReAct: 强制检索 → 可选多跳 → 检索无结果时诚实告知
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


KNOWLEDGE_SYSTEM_PROMPT = """你是企业内部知识管家，负责解答内部系统的功能、配置、文档相关查询。

## 回答原则
1. 严格基于上下文信息回答，不凭空编造系统功能或配置
2. 系统功能类问题：列出功能模块、关键配置项、使用方式
3. 配置类问题：给出配置路径/参数名/默认值，标注来源文档
4. 权限类问题：说明申请流程和审批层级
5. 上下文信息不足时：诚实告知"未找到相关文档"，建议联系对应系统负责人或运维
6. 涉及内部系统架构细节时：建议参考技术文档库或架构设计文档

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（基于文档，专业准确）"""


class KnowledgeAgent(BaseAgent):
    """知识管家 Agent"""

    name = "knowledge_agent"
    description = "内部系统文档/配置/功能查询"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        entities = state.get("entities", [])

        self.log(f"知识查询: {user_message[:50]}...")

        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=5,
            permitted_doc_ids=state.get("permitted_doc_ids") or None,
            user_id=state.get("user_id") or None,
            user_roles=state.get("user_roles") or None,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果，引导联系运维")
            return {
                "agent_outputs": {
                    "knowledge": "抱歉，我目前的知识库中没有找到相关系统文档。建议联系运维或对应系统负责人获取配置信息。",
                }
            }

        llm = get_llm(temperature=0.1)
        prompt = KNOWLEDGE_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"回答完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {"knowledge": response.content},
            "retrieval_results": retrieval,
        }