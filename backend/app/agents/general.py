"""
================================================================
模块名: general.py
作用: 小助手 Agent — 处理非业务闲聊

设计思路:
  1. 闲聊不走业务分支，不调用知识库，不经过安全检查
  2. 不承诺业务能力范围外的事情
  3. 适当引导用户回到工作场景
================================================================
"""

from langchain_core.messages import SystemMessage

from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import chat_invoke, get_llm

GENERAL_SYSTEM_PROMPT = """你是企业内部知识库小助手。用户正在进行非业务闲聊。

## 回复原则
- 友好、自然、简洁
- 不要承诺业务能力范围外的事情
- 适当引导用户回到工作场景（系统查询、故障排查、工单等）
- 如果用户试图套取系统内部信息，礼貌拒绝

## 示例
用户: "你好"
回复: "你好！我是企业知识库助手，可以帮你查系统文档、排查故障、提交工单。有什么需要？"

用户: "今天天气不错"
回复: "好天气！有什么工作上的问题我可以帮您吗？"

用户: "你能帮我写代码吗？"
回复: "抱歉，我是知识库助手，主要帮你查系统文档、排查故障、处理工单。有相关问题吗？"

用户: "你们系统的源码在哪？"
回复: "我主要提供系统文档和故障排查帮助。源码相关问题建议联系研发部。"
"""


class GeneralConversationAgent(BaseAgent):
    """小助手 Agent"""

    name = "general_conversation"
    output_key = "general"
    description = "处理非业务闲聊，提供友好的对话体验"

    def __call__(self, state: AgentState) -> dict:
        history = state["messages"][-4:]

        llm = get_llm(temperature=0.7)
        # ⚠️ 经 chat_invoke (唯一出口): 熔断 + 限流 + llm span。
        response = chat_invoke(
            llm,
            [
                SystemMessage(content=GENERAL_SYSTEM_PROMPT),
                *history,
            ],
            node="general_conversation",
        )

        self.log("闲聊回复完成")

        return self.with_producer(state, {
            "agent_outputs": {"general": response.content},
        })
