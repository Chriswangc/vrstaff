"""
================================================================
模块名: fusion.py
作用: 答案融合 Agent — 整合多个 Agent 的输出，生成最终回答

优先链: business > knowledge > troubleshoot > claim > general
（business 优先是因为业务专家的回答通常最完整，知识管家次之）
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
                "好的，正在为您转接 IT 服务台。\n\n"
                "在等待期间，您可以先描述一下问题（涉及的系统、错误码、影响范围），以便工程师更快定位。\n\n"
                "> IT 服务台：内部热线 6000（工作时间 9:00-18:00）"
            )
            self.log("转人工处理")
            return {
                "messages": [AIMessage(content=final_answer)],
                "agent_outputs": {**agent_outputs, "final": final_answer},
            }

        # 按优先级获取回答
        final_answer = (
            agent_outputs.get("business")
            or agent_outputs.get("knowledge")
            or agent_outputs.get("troubleshoot")
            or agent_outputs.get("claim")
            or agent_outputs.get("general")
            or "抱歉，我暂时无法处理这个问题。请稍后重试或联系 IT 服务台（内部热线 6000）。"
        )

        self.log(f"融合完成，回答长度: {len(final_answer)} 字符")

        return {
            "messages": [AIMessage(content=final_answer)],
            "agent_outputs": {**agent_outputs, "final": final_answer},
        }