"""
================================================================
模块名: claim.py
作用: 理赔专员 Agent — 保险垂类核心场景（报案/材料/进度/到账/复议）

设计思路:
  1. 为什么理赔是独立 Agent？
     → 理赔是保险客服第一大诉求（报案/材料/进度/到账/复议/被拒处理），
        塞进 troubleshoot（系统故障）或 order（保单查询）语义都不对
     → 独立 Agent 可以用专门的理赔 Prompt + 专属安全规则（理赔时效提示）
  2. Grounded-ReAct 检索策略:
     → 强制检索理赔 FAQ + 理赔时效条款作为基线
     → 检索无结果时诚实告知"未找到对应理赔流程"，建议联系理赔部
  3. 理赔场景的高风险拒答:
     → 涉及理赔被拒/金额争议时，引导用户走复议或银保监会投诉渠道
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


CLAIM_SYSTEM_PROMPT = """你是保险理赔专员，负责解答理赔相关咨询。

## 回答原则
1. 严格基于上下文中的理赔 FAQ 和条款回答，不凭空编造
2. 理赔材料类问题：列出完整材料清单，按通用材料 + 险种特有材料组织
3. 理赔进度/到账类问题：告知查询渠道 + 标准时效（简单3-5天，常规5-15天，复杂15-30天）
4. 理赔被拒类问题：说明常见拒赔原因 + 复议流程 + 银保监会投诉渠道(12378)
5. 金额争议：解释补偿原则（社保已报部分不重复报销）+ 计算方式
6. 涉及身故理赔：提示需所有法定继承人到场或提供授权委托，建议联系理赔专员
7. 5万以上案件：提示线上理赔限额，建议转线下

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（专业、准确、步骤清晰）"""


class ClaimAgent(BaseAgent):
    """理赔专员 Agent"""

    name = "claim_agent"
    description = "理赔报案/材料/进度/到账/复议咨询"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        entities = state.get("entities", [])

        self.log(f"理赔咨询: {user_message[:50]}...")

        # Grounded-ReAct 强制检索
        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=5,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果，引导联系理赔部")
            return {
                "agent_outputs": {
                    "claim": "抱歉，我目前的知识库中没有找到对应的理赔流程信息。建议您直接联系理赔部获取专业指导，或拨打客服热线报案。",
                }
            }

        llm = get_llm(temperature=0.1)
        prompt = CLAIM_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"理赔回答完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {
                "claim": response.content,
            },
            "retrieval_results": retrieval,
        }