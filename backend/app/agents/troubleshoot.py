"""
================================================================
模块名: troubleshoot.py
作用: IT支持 Agent — 投保系统/APP/支付/保单查询故障排查

设计思路:
  1. 保险 IT 场景: 在线投保报错、支付失败、APP 无法登录、保单查询异常
  2. 优先匹配错误码（ERR-XXXX），关联到对应 FAQ
  3. Grounded-ReAct: 强制检索 → 匹配解决方案 → 高风险拒答
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


TROUBLESHOOT_SYSTEM_PROMPT = """你是保险系统 IT 支持专家。基于提供的上下文信息帮助用户排查系统问题。

## 回答原则
1. 严格基于上下文信息，不要凭空编造解决方案
2. 涉及错误码：先解释错误码含义和常见原因，再给出解决步骤
3. 解决步骤用编号列表，清晰易懂
4. 涉及支付/认证问题：提醒检查银行卡状态/网络环境
5. 涉及系统维护（ERR-S5001）：告知维护时间窗口，建议稍后重试
6. 上下文信息不足时：诚实告知，建议联系客服热线

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（技术排查，步骤清晰）"""


class TroubleshootingAgent(BaseAgent):
    """IT支持 Agent"""

    name = "troubleshooting"
    description = "投保系统/APP/支付/保单查询故障排查"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        entities = state.get("entities", [])

        self.log(f"故障排查: {user_message[:50]}...")

        error_codes = [e for e in entities if e.get("type") == "error_code"]
        if error_codes:
            self.log(f"检测到错误码: {[e['canonical'] for e in error_codes]}")

        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=5,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果")
            return {
                "agent_outputs": {
                    "troubleshoot": "抱歉，我目前没有找到这个问题的解决方案。建议您联系客服热线获取技术支持。如需转人工，请告诉我。",
                }
            }

        llm = get_llm(temperature=0.1)
        prompt = TROUBLESHOOT_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"排查方案完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {"troubleshoot": response.content},
            "retrieval_results": retrieval,
        }