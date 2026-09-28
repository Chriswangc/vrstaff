"""
================================================================
模块名: fusion.py
作用: 答案融合 Agent — 整合多个 Agent 的输出，生成最终回答
级别: L0 工业基线（已生产可用）
对应 SPEC: US-05 转人工 / 答案融合策略
对应面试题: Q3.2 LangGraph 条件边应用场景 / Q4 Agentic RAG 与传统 RAG 差异
对比课程: L4.01 Agentic RAG 多 Agent 协同 / L4.06 可观测

设计思路:
  1. 优先链: business > knowledge > troubleshoot > claim > general
     → business 优先是因为业务专家的回答通常最完整，知识管家次之
  2. transfer 意图特化：直接生成"转人工"模板（无需 LLM）
  3. 不调用 LLM，纯字符串拼接 + 优先级选取（零 LLM 成本、零延迟）
  4. 添加 AIMessage 到 messages：完成 LangGraph 对话消息链
  5. 兜底回答：所有 agent_outputs 都为空时返回"无法处理"

LangChain/LangGraph 抽象映射:
  - BaseAgent: Agent 基类
  - AIMessage: langchain_core.messages 标准消息类型
  - AgentState.messages: 使用 add_messages reducer，自动追加
  - 注: L4.01 Agentic RAG 会演示"动态多 Agent 协同"，fusion 策略会更复杂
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
        # supervisor: Phase 3 主控的直接作答 (闲聊/无需查资料的边界请求)
        final_answer = (
            agent_outputs.get("business")
            or agent_outputs.get("knowledge")
            or agent_outputs.get("troubleshoot")
            or agent_outputs.get("claim")
            or agent_outputs.get("supervisor")
            or agent_outputs.get("general")
            or "抱歉，我暂时无法处理这个问题。请稍后重试或联系 IT 服务台（内部热线 6000）。"
        )

        self.log(f"融合完成，回答长度: {len(final_answer)} 字符")

        return {
            "messages": [AIMessage(content=final_answer)],
            "agent_outputs": {**agent_outputs, "final": final_answer},
        }