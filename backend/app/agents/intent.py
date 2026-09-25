"""
================================================================
模块名: intent.py
作用: 意图识别 Agent — 整个 LangGraph 管线的第一个节点
级别: L0 工业基线（已生产可用）
对应 SPEC: 6 意图分类 / 意图→Agent 路由
对应面试题: Q3.2 LangGraph 条件边应用场景 / Q3.1 State 状态的作用
对比课程: L1.03 Pydantic 结构化输出 / L3.01 StateGraph 基础

设计思路:
  1. 6 个意图: knowledge/business/troubleshoot/claim/transfer/general
     → knowledge: 系统功能/配置/文档（技术视角）"怎么配置""有什么功能"
     → business: 业务流程/规则（业务视角）"流程怎么跑""规则是什么"
     → 两者的边界是 intent 准确率的关键，few-shot 必须讲清楚
  2. 用 LLM 做分类而非规则匹配：口语化表达泛化能力更强
  3. JSON 输出 + json.loads() 解析（生产代码；L1.03 会升级到 PydanticOutputParser）
  4. temperature=0.0: 意图分类要求确定性，禁止随机性

LangChain/LangGraph 抽象映射:
  - BaseAgent: Agent 基类（所有 9 个 Agent 都继承）
  - get_llm() → ChatOpenAI 实例（DeepSeek 兼容 OpenAI SDK）
  - llm.invoke([SystemMessage, HumanMessage]): BaseChatModel.invoke
  - SystemMessage / HumanMessage: langchain_core.messages 标准消息类型
  - json.loads(): LLM 输出解析（未来 L1.03 替换为 PydanticOutputParser）
================================================================
"""

import json
from typing import Literal

from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm


class IntentResult(BaseModel):
    """意图识别结构化输出 (Phase 1: json.loads -> with_structured_output)"""

    intent: Literal[
        "knowledge", "business", "troubleshoot", "claim", "transfer", "general"
    ] = Field(description="识别出的意图类别")
    confidence: float = Field(default=0.0, description="置信度 0~1")
    reason: str = Field(default="", description="分类理由")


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

        messages = [
            SystemMessage(content=INTENT_SYSTEM_PROMPT),
            HumanMessage(content=user_message),
        ]

        # Phase 1 结构化输出: with_structured_output 用 function calling 约束
        # 输出为 IntentResult (Literal 枚举直接卡死 6 个合法值, 不存在
        # "LLM 输出了别的字符串" 这类错误); 解析失败/异常时降级回
        # json.loads 手工解析路径 (保底不阻断管线).
        try:
            structured_llm = get_llm(temperature=0.0).with_structured_output(
                IntentResult
            )
            result = structured_llm.invoke(messages)
            intent = result.intent
            confidence = result.confidence
            self.log(f"意图: {intent} (置信度: {confidence})")
            return {"intent": intent}
        except Exception as e:
            self.log(f"结构化输出失败, 降级 json.loads: {type(e).__name__}: {e}")

        response = get_llm(temperature=0.0).invoke(messages)

        try:
            result = json.loads(response.content)
            intent = result.get("intent", "general")
            confidence = result.get("confidence", 0.0)
            self.log(f"意图: {intent} (置信度: {confidence})")
        except json.JSONDecodeError:
            self.log(f"JSON 解析失败，降级为 general: {response.content[:100]}")
            intent = "general"

        return {"intent": intent}