"""
================================================================
模块名: fusion.py
作用: 答案融合 Agent — 整合多个 Agent 的输出，生成最终回答
级别: L0 工业基线（已生产可用）
对应 SPEC: US-05 转人工 / 答案融合策略
对应面试题: Q3.2 LangGraph 条件边应用场景 / Q4 Agentic RAG 与传统 RAG 差异
对比课程: L4.01 Agentic RAG 多 Agent 协同 / L4.06 可观测

设计思路:
  1. 优先链: business > knowledge > troubleshoot > claim > supervisor > general
     → business 优先是因为业务专家的回答通常最完整，知识管家次之
     ⭐ 优先链来自 DomainProfile.fusion_priority, 换领域时可重排
  2. transfer 意图特化：直接生成"转人工"模板（无需 LLM）
     ⭐ 模板文案来自 DomainProfile.transfer.handoff_text —— 热线此前在这里、
     safety.py、chat.py、frontend 各一份（共 4 份），现已统一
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
from app.domain.loader import get_profile
from app.graph.state import AgentState

_PROFILE = get_profile()


class AnswerFusionAgent(BaseAgent):
    """答案融合 Agent"""

    name = "answer_fusion"
    description = "融合多个 Agent 的中间结果，生成最终回答"

    def __call__(self, state: AgentState) -> dict:
        # ⚠️ AGENTS.md §11.2: state.get(k, default) 在键值是 None 时
        #   仍返回 None, 下面 `{**agent_outputs, ...}` 会抛
        #   "TypeError: 'NoneType' object is not a mapping"。
        #   必须 (state.get(k) or default)。守卫: tests/test_state_get_default_trap.py
        agent_outputs = state.get("agent_outputs") or {}
        intent = state.get("intent") or ""

        # 转人工特殊处理
        if intent == "transfer":
            # ⚠️ 文案来自 profile（此前这里硬编码热线，与 safety/chat/frontend 共 4 份）
            final_answer = _PROFILE.transfer.handoff_text
            self.log("转人工处理")
            return {
                "messages": [AIMessage(content=final_answer)],
                "agent_outputs": {**agent_outputs, "final": final_answer},
            }

        # 按优先级获取回答（优先级链由 profile 声明）
        # supervisor: Phase 3 主控的直接作答 (闲聊/无需查资料的边界请求)
        final_answer = ""
        for key in _PROFILE.fusion_priority:
            value = (agent_outputs or {}).get(key)
            if value:
                final_answer = value
                break
        if not final_answer:
            # 兜底也要带可执行的下一步，否则用户拿到一句死胡同
            final_answer = (
                f"抱歉，我暂时无法处理这个问题。请稍后重试或联系"
                f"{_PROFILE.transfer.groups.get('general', 'IT 服务台')}"
                f"（内部热线 {_PROFILE.transfer.hotline}）。"
            )

        self.log(f"融合完成，回答长度: {len(final_answer)} 字符")

        return {
            "messages": [AIMessage(content=final_answer)],
            "agent_outputs": {**agent_outputs, "final": final_answer},
        }
