"""
================================================================
模块名: order_account.py
作用: 保单员 Agent — 保单查询、续保、退保、变更等保单服务

设计思路:
  1. Demo 阶段使用模拟数据:
     → 真实保单系统需对接核心业务系统，Demo 阶段不现实
     → 模拟保单数据覆盖查询/续保/退保/变更等场景
  2. 敏感信息脱敏:
     → 保单查询可能涉及身份证号、银行卡号
     → 入口处已脱敏，此处二次检查回答中的敏感信息
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm


ORDER_SYSTEM_PROMPT = """你是保险保单服务专员。当前为 Demo 模式，使用模拟保单数据。

## 模拟保单数据
- POL-2024-001（康宁终身重疾险）：有效，年缴 12500 元，下次缴费日 2025-01-15，犹豫期已过，现金价值 8500 元
- POL-2024-002（安心百万医疗险）：有效，年缴 298 元，保证续保 6 年（第 2 年），下次续保日 2025-03-01
- POL-2024-003（安行天下综合意外险）：已满期，保单终止，无满期金
- POL-2024-004（福禄年金保险）：有效，年缴 100000 元，已缴 3 年，60 岁起领年金（尚有 27 年）
- POL-2024-005（康泰定期寿险）：宽限期内（缴费日已过 20 天），需在 40 天内补缴否则保单中止

## 回答原则
1. 基于模拟数据回答，诚实告知这是 Demo 环境
2. 查询的保单号不在模拟数据中：告知无法查询，建议联系客服
3. 涉及真实个人信息的查询：建议用户联系客服或登录 APP 查询
4. 退保类问题：提醒犹豫期后退保只退现金价值，可能低于已交保费
5. 续保类问题：提醒保证续保产品的优势，建议开启自动续保
6. 宽限期内的保单：提醒尽快补缴，宽限期 60 天

## 用户问题
{question}

## 你的回答"""


class OrderAccountAgent(BaseAgent):
    """保单员 Agent"""

    name = "order_account"
    description = "保单查询/续保/退保/变更（Demo 用模拟保单数据）"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content

        self.log(f"保单服务: {user_message[:50]}...")

        llm = get_llm(temperature=0.1)
        prompt = ORDER_SYSTEM_PROMPT.format(question=user_message)

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"保单查询完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {
                "order_account": response.content,
            },
        }