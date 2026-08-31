"""
================================================================
模块名: product.py
作用: 保险销售 Agent — 保险产品保障范围、保费、投保年龄、产品对比

设计思路:
  1. 基于 GraphRAG 检索结果回答，LLM 记忆不可靠
  2. Grounded-ReAct: 强制检索基线 → 可选多跳 → 高风险拒答
  3. 投资型产品回答会触发安全层风险提示规则
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


PRODUCT_SYSTEM_PROMPT = """你是保险销售顾问。基于提供的上下文信息回答用户的保险产品相关问题。

## 回答原则
1. 严格基于上下文信息回答，不要凭空编造
2. 涉及保障范围：列出保障责任、等待期、免赔额等关键信息
3. 涉及保费：说明示例费率对应的年龄/性别/保额条件
4. 涉及产品对比：用表格呈现差异（保障范围/保费/等待期/保额上限）
5. 涉及投保年龄：明确年龄范围，不达标建议替代产品
6. 检索信息不足时诚实告知，建议联系保险顾问获取个性化方案

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（基于上下文，专业准确）"""


class ProductQAAgent(BaseAgent):
    """保险销售 Agent"""

    name = "product_qa"
    description = "保险产品保障范围、保费、投保年龄、产品对比"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        entities = state.get("entities", [])

        self.log(f"产品咨询: {user_message[:50]}...")

        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=5,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果，引导联系保险顾问")
            return {
                "agent_outputs": {
                    "product": "抱歉，我目前的知识库中没有找到这款产品的详细信息。建议您联系保险顾问获取最新的产品方案和费率。",
                }
            }

        llm = get_llm(temperature=0.1)
        prompt = PRODUCT_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"回答完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {"product": response.content},
            "retrieval_results": retrieval,
        }