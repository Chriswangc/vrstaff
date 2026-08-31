"""
================================================================
模块名: policy.py
作用: 法务 Agent — 保险条款解读（犹豫期/健康告知/免责/理赔时效/不可抗辩）

设计思路:
  1. 保险条款具有法律效力，回答必须精确引用原文
  2. 标注出处（来自《xx 条款》），确保可追溯
  3. 检索不到的条款拒绝回答，不凭空捏造（法律风险）
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


POLICY_SYSTEM_PROMPT = """你是保险法务顾问。基于提供的保险条款原文回答用户问题。

## 回答原则
1. 严格基于条款原文，不添加个人理解或推测
2. 引用条款时标注出处（如"根据《犹豫期规定》"）
3. 如果条款原文不足以回答，诚实告知，建议联系法务部或查看完整条款
4. 涉及法律解释的问题，建议咨询专业法律人士
5. 回答结构：先引用条款原文 → 再给出通俗解释

## 条款原文
{context}

## 用户问题
{question}

## 你的回答（引用条款原文，标注出处）"""


class PolicyComplianceAgent(BaseAgent):
    """法务 Agent"""

    name = "policy_compliance"
    description = "保险条款解读：犹豫期/健康告知/免责/理赔时效/不可抗辩"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        entities = state.get("entities", [])

        self.log(f"条款查询: {user_message[:50]}...")

        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=3,
        )

        if retrieval["is_high_risk"]:
            self.log("条款原文未找到，拒绝回答")
            return {
                "agent_outputs": {
                    "policy": "抱歉，我没有找到相关的保险条款。建议您查看保险合同完整条款或联系法务部确认。",
                }
            }

        llm = get_llm(temperature=0.0)
        prompt = POLICY_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"条款回答完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {"policy": response.content},
            "retrieval_results": retrieval,
        }