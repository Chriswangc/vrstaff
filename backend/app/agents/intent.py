"""
================================================================
模块名: intent.py
作用: 意图识别 Agent — 整个 LangGraph 管线的第一个节点

设计思路:
  1. 为什么拆成独立 Agent 而不是一个大 Prompt？
     → 单一职责：意图识别与后续问答解耦，路由逻辑清晰可测
     → 意图识别错误会导致整个管线走错分支，独立出来便于单独优化
  2. 为什么用 LLM 做意图分类而不是规则匹配？
     → 用户表达方式多样（"帮我看下"、"怎么赔"、"我那个单子"），
        规则匹配覆盖不全，LLM 对口语化表达的泛化能力更强
  3. 7 个意图分类: product/troubleshoot/order/policy/claim/transfer/general
     → claim 是保险垂类核心场景（报案/材料/进度/到账），独立出来保证路由精度
================================================================
"""

import json
from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm


INTENT_SYSTEM_PROMPT = """你是一个保险客服意图识别专家。分析用户消息，判断其意图类别。

## 意图类别
- product: 保险产品咨询（保障范围、保费、投保年龄、产品对比、产品推荐）
- troubleshoot: 系统故障（投保系统报错、支付失败、APP 无法登录、保单查询异常）
- order: 保单/账户服务（保单查询、续保、退保、变更受益人、保单贷款、缴费状态）
- policy: 条款与合规（犹豫期、健康告知、免责条款、理赔时效、不可抗辩、宽限期）
- claim: 理赔服务（报案、理赔材料、理赔进度、理赔到账、理赔复议、理赔被拒）
- transfer: 转人工（明确要求转人工、投诉、抱怨）
- general: 闲聊（问候、无关话题、超出能力范围）

## 输出格式
只返回 JSON，不要其他内容：
{"intent": "product", "confidence": 0.95, "reason": "用户询问保险产品保障范围"}

## 示例
用户: "重疾险保哪些病？"
输出: {"intent": "product", "confidence": 0.95, "reason": "询问产品保障范围"}

用户: "投保时报 ERR-I1001 怎么办？"
输出: {"intent": "troubleshoot", "confidence": 0.95, "reason": "系统错误码排查"}

用户: "我的保单到期了吗？"
输出: {"intent": "order", "confidence": 0.92, "reason": "保单查询"}

用户: "犹豫期内退保能退多少钱？"
输出: {"intent": "policy", "confidence": 0.93, "reason": "犹豫期条款咨询"}

用户: "重疾理赔需要准备什么材料？"
输出: {"intent": "claim", "confidence": 0.97, "reason": "理赔材料咨询"}

用户: "理赔到账了吗？"
输出: {"intent": "claim", "confidence": 0.95, "reason": "理赔进度查询"}

用户: "转人工"
输出: {"intent": "transfer", "confidence": 0.99, "reason": "明确要求转人工"}

用户: "你好"
输出: {"intent": "general", "confidence": 0.99, "reason": "问候语"}

## 注意
- 涉及理赔（报案/材料/进度/到账/被拒）一定是 claim
- 涉及错误码（ERR-XXXX）一定是 troubleshoot
- 涉及犹豫期/健康告知/免责/不可抗辩/宽限期一定是 policy
- 涉及保单查询/续保/退保/变更一定是 order
- 明确说"转人工"/"人工客服"/"真人"一定是 transfer
- 问候或无关闲聊一定是 general"""


class IntentRecognitionAgent(BaseAgent):
    """意图识别 Agent"""

    name = "intent_recognition"
    description = "识别用户意图，决定后续路由分支（7 路）"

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