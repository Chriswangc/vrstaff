"""
================================================================
模块名: fusion.py
作用: 答案融合 Agent — 整合多个 Agent 的输出，生成最终回答

设计思路:
  1. 多个 Agent 可能同时有输出，需要整合
  2. 大部分情况下只有一个业务 Agent 被激活，直接透传
  3. 转人工特殊处理：生成转接确认消息
================================================================
"""

from langchain_core.messages import AIMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState


class AnswerFusionAgent(BaseAgent):
    """答案融合 Agent"""

    name = "answer_fusion"
    description = "融合多个 Agent 的中间结果，生成最终回答"

    def __call__(self, state: AgentState) -> dict:
        agent_outputs = state.get("agent_outputs", {})
        intent = state.get("intent", "")

        # 转人工特殊处理
        if intent == "transfer":
            final_answer = (
                "好的，正在为您转接人工客服。\n\n"
                "在等待期间，您可以先描述一下您的问题，以便客服更快地帮您解决。\n\n"
                "> 客服热线：95xxx（全国统一服务热线，7×24 小时）"
            )
            self.log("转人工处理")
            return {
                "messages": [AIMessage(content=final_answer)],
                "agent_outputs": {**agent_outputs, "final": final_answer},
            }

        # 按优先级获取回答（claim 优先于 product，因为是保险垂类核心场景）
        final_answer = (
            agent_outputs.get("claim")
            or agent_outputs.get("product")
            or agent_outputs.get("troubleshoot")
            or agent_outputs.get("order_account")
            or agent_outputs.get("policy")
            or agent_outputs.get("general")
            or "抱歉，我暂时无法处理这个问题。请稍后重试或联系客服热线。"
        )

        self.log(f"融合完成，回答长度: {len(final_answer)} 字符")

        return {
            "messages": [AIMessage(content=final_answer)],
            "agent_outputs": {**agent_outputs, "final": final_answer},
        }