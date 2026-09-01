"""
================================================================
模块名: intent.py
作用: 意图识别 Agent — 整个 LangGraph 管线的第一个节点

设计思路:
  1. 6 个意图: knowledge/business/troubleshoot/claim/transfer/general
     → knowledge: 系统功能/配置/文档（技术视角）"怎么配置""有什么功能"
     → business: 业务流程/规则（业务视角）"流程怎么跑""规则是什么"
     → 两者的边界是 intent 准确率的关键，few-shot 必须讲清楚
  2. 用 LLM 做分类而非规则匹配：口语化表达泛化能力更强
================================================================
"""

import json
from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm


INTENT_SYSTEM_PROMPT = """你是一个企业内部知识库助手的意图识别专家。分析用户消息，判断其意图类别。

## 意图类别
- knowledge: 系统知识查询（系统功能、配置方式、参数说明、权限申请、系统文档）
- business: 业务流程咨询（业务流程怎么跑、业务规则、状态流转、端到端链路、业务逻辑）
- troubleshoot: 故障排查（系统报错、错误码、服务异常、性能问题、登录失败）
- claim: 工单服务（提交工单、查询工单进度、工单升级、催办）
- transfer: 转人工（明确要求人工、投诉、抱怨机器人解决不了）
- general: 闲聊（问候、无关话题、超出能力范围）

## knowledge vs business 的边界（关键！）
- knowledge 回答"系统是什么/怎么用"：功能列表、配置参数、申请流程
- business 回答"业务怎么运作"：支付流程、订单流转、退款规则、审批链路
- 涉及"流程"且主语是业务（订单/支付/退款/审批）→ business
- 涉及"流程"且主语是操作（申请权限/配置/发布）→ knowledge

## 输出格式
只返回 JSON，不要其他内容：
{"intent": "knowledge", "confidence": 0.95, "reason": "用户查询系统配置"}

## 示例
用户: "网关的限流阈值怎么配置？"
输出: {"intent": "knowledge", "confidence": 0.95, "reason": "查询系统配置方式"}

用户: "订单系统有哪些状态？"
输出: {"intent": "business", "confidence": 0.93, "reason": "询问业务状态流转"}

用户: "支付流程从下单到成功是怎么走的？"
输出: {"intent": "business", "confidence": 0.97, "reason": "端到端业务流程"}

用户: "ERR-SYS5001 报错怎么处理？"
输出: {"intent": "troubleshoot", "confidence": 0.97, "reason": "错误码排查"}

用户: "我的工单 TKT-2024001 到哪一步了？"
输出: {"intent": "claim", "confidence": 0.96, "reason": "工单进度查询"}

用户: "怎么提交一个新工单？"
输出: {"intent": "claim", "confidence": 0.94, "reason": "工单提交流程"}

用户: "转人工，机器人解决不了"
输出: {"intent": "transfer", "confidence": 0.99, "reason": "明确要求转人工"}

用户: "你好"
输出: {"intent": "general", "confidence": 0.99, "reason": "问候语"}

## 注意
- 涉及错误码（ERR-XXXX）一定是 troubleshoot
- 涉及工单（提交/进度/催办/TKT-编号）一定是 claim
- 业务规则/流程/状态机 → business；系统功能/配置/文档 → knowledge
- 明确说"转人工"/"真人" → transfer
- 问候或无关闲聊 → general"""


class IntentRecognitionAgent(BaseAgent):
    """意图识别 Agent"""

    name = "intent_recognition"
    description = "识别用户意图，决定后续路由分支（6 路）"

    def __call__(self, state: AgentState) -> dict:
        user_message = ""
        for msg in reversed(state["messages"]):
            if isinstance(msg, HumanMessage):
                user_message = msg.content
                break

        if not user_message:
            return {"intent": "general"}

        self.log(f"分析消息: {user_message[:50]}...")

        llm = get_llm(temperature=0.0)
        response = llm.invoke([
            SystemMessage(content=INTENT_SYSTEM_PROMPT),
            HumanMessage(content=user_message),
        ])

        try:
            result = json.loads(response.content)
            intent = result.get("intent", "general")
            confidence = result.get("confidence", 0.0)
            self.log(f"意图: {intent} (置信度: {confidence})")
        except json.JSONDecodeError:
            self.log(f"JSON 解析失败，降级为 general: {response.content[:100]}")
            intent = "general"

        return {"intent": intent}