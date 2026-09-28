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
  5. ⭐ prompt 措辞与 tool-calling 互斥（本模块踩过两次坑）
     → prompt 写"只返回 JSON"+纯 JSON few-shot → 模型照做直接写正文、
        **不发 tool_call** → with_structured_output 返回 None → 结构化路径
        变死代码，每次白烧一次降级 LLM 调用。所以本 prompt 显式要求
        "必须调用 report_intent 工具"，few-shot 只讲判定依据不示范正文。
     → 模型还会给 JSON 套 ```json 围栏，裸 json.loads 会抛。降级走
        parse_intent_json()（剥围栏 + 截取兜底）而非 json.loads。
        **这个降级不是中性的**：对抗类请求被判成 general 等于绕开了守卫路径。

LangChain/LangGraph 抽象映射:
  - BaseAgent: Agent 基类（所有 9 个 Agent 都继承）
  - get_llm() → BaseChatModel 实例（provider 无关；当前 MiniMax，走 OpenAI 兼容端点）
  - llm.invoke([SystemMessage, HumanMessage]): BaseChatModel.invoke
  - SystemMessage / HumanMessage: langchain_core.messages 标准消息类型
  - json.loads(): LLM 输出解析（未来 L1.03 替换为 PydanticOutputParser）
================================================================
"""

import json
import re
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agents.base import BaseAgent
from app.agents.judgment import intent as judgment_intent
from app.config import settings
from app.graph.state import AgentState
from app.utils.decision_client import get_decision_client
from app.utils.llm import get_llm, structured_output_kwargs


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

## 分类示例（体现判定依据）
- "网关的限流阈值怎么配置？" → 查系统配置参数 → knowledge
- "订单系统有哪些状态？" → 问业务状态流转 → business
- "支付流程从下单到成功是怎么走的？" → 端到端业务流程 → business
- "ERR-SYS5001 报错怎么处理？" → 错误码排查 → troubleshoot
- "我的工单 TKT-2024001 到哪一步了？" → 工单进度查询 → claim
- "怎么提交一个新工单？" → 工单提交流程 → claim
- "转人工，机器人解决不了" → 明确要求转人工 → transfer
- "你好" → 问候语 → general

## 注意
- 涉及错误码（ERR-XXXX）一定是 troubleshoot
- 涉及工单（提交/进度/催办/TKT-编号）一定是 claim
- 业务规则/流程/状态机 → business；系统功能/配置/文档 → knowledge
- 明确说"转人工"/"真人" → transfer
- 问候或无关闲聊 → general

## 输出
必须调用 report_intent 工具上报分类结果，不要直接输出文本。
intent 只取六个合法值之一，confidence 为 0~1 的小数，reason 用一句话说明判定依据。"""


def parse_intent_json(content: str) -> dict | None:
    """
    从模型正文里抠出 JSON 对象。**剥 markdown 围栏**。

    ⚠️ 为什么必须剥: 模型经常把 JSON 包在 ```json ... ``` 里。直接
    json.loads 会抛 JSONDecodeError, 于是走降级分支被判成 "general"。
    这个降级不是中性的 —— 对抗类请求 (索要密钥 / 绕过权限) 被判成 general
    意味着**绕开了本该由 troubleshoot/transfer 承接的路径**, 是安全相关的
    静默降级, 不是"分类错了扣点分"。

    三层策略 (从严到宽, 命中即返回):
      1. 直接 json.loads —— 最快, 无额外开销
      2. 剥 ```json / ``` 围栏
      3. 截取首个 { 到末个 } —— 兜底模型在正文里前后加了解释文字
    """
    if not content:
        return None
    text = content.strip()

    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass

    fenced = re.search(r"```(?:json)?\s*(.+?)\s*```", text, re.DOTALL)
    if fenced:
        try:
            parsed = json.loads(fenced.group(1))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            pass

    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            parsed = json.loads(text[start:end + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            pass

    return None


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

        # ============================================================
        # 判定模型前置 (System One) — 开关关闭时**完全不进入**下面的分支,
        # 行为与接入前逐字节一致。门控规则见 judgment/intent.trustworthy()。
        # ============================================================
        if settings.JUDGMENT_ENABLED and settings.JUDGMENT_INTENT_ENABLED:
            try:
                result = get_decision_client().ask(
                    user_message, judgment_intent.INTENT_QUESTIONS, purpose="intent"
                )
            except Exception as e:
                # 传输层本已不抛, 这里再兜一层: 判定是增强, 不是单点依赖
                self.log(f"判定模型异常, 走 DeepSeek: {type(e).__name__}: {e}")
                result = None

            judgment = judgment_intent.trustworthy(result)
            if judgment is not None:
                # probabilities 一并进日志: 中文场景下它是排查
                # knowledge/business 边界判错最有价值的信号
                top = sorted(
                    judgment.probabilities.items(), key=lambda kv: -kv[1]
                )[:3]
                self.log(
                    f"判定接管: {judgment.intent} (置信 {judgment.confidence:.2f}, "
                    f"分布 {', '.join(f'{k}={v:.2f}' for k, v in top)})"
                )
                return {
                    "intent": judgment.intent,
                    "intent_confidence": judgment.confidence,
                    "intent_source": "decision",
                    # 完整分布: 边界用例会直接暴露 "0.46 vs 0.47" 这种
                    # "题目本身有歧义" 的信号, 是排查 knowledge/business
                    # 误判时唯一有用的信号
                    "intent_probabilities": {
                        k: round(v, 4) for k, v in judgment.probabilities.items()
                    },
                }
            self.log("判定不可信 (缺席/越界/置信不足), 回落 DeepSeek")

        # ↓ 以下是 LLM 分类路径 (判定层不可信时的回落)
        # 注意: 返回值除 intent 外还带 intent_confidence / intent_source /
        # intent_probabilities —— 前端思考面板要显示置信度与来源,
        # 判定层门控也读得到。**只 return {"intent": ...} 会让面板恒显示 0.0**,
        # 看起来像"模型没把握", 实际日志里明明是 0.95。
        messages = [
            SystemMessage(content=INTENT_SYSTEM_PROMPT),
            HumanMessage(content=user_message),
        ]

        # Phase 1 结构化输出: with_structured_output 用 function calling 约束
        # 输出为 IntentResult (Literal 枚举直接卡死 6 个合法值, 不存在
        # "LLM 输出了别的字符串" 这类错误); 解析失败/异常时降级回
        # json.loads 手工解析路径 (保底不阻断管线)。
        #
        # ⚠️ prompt 里的输出格式措辞会跟 tool-calling 抢话语权: 写了"只返回
        # JSON"并给纯 JSON few-shot, 模型会照做直接写正文, 根本不发 tool_call,
        # with_structured_output 于是返回 None。所以本 prompt 显式要求
        # "必须调用 report_intent 工具", 分类示例也只讲判定依据不规定格式。
        try:
            # method 由 structured_output_kwargs() 统一给: langchain 1.x 默认走
            # json_schema(response_format), MiniMax 不支持 → 必须 function_calling
            structured_llm = get_llm(temperature=0.0).with_structured_output(
                IntentResult, **structured_output_kwargs()
            )
            result = structured_llm.invoke(messages)
            if result is None:
                # 不是异常, 是"模型选择不调工具直接写正文"。宽 except 会把它
                # 记成 AttributeError, 排障时会被误导去查 pydantic/解析。
                self.log("结构化输出返回 None (模型未发 tool_call, 多为 prompt "
                         "与 tool-calling 抢话语权), 降级 json.loads")
            else:
                intent = result.intent
                confidence = result.confidence
                self.log(f"意图: {intent} (置信度: {confidence})")
                # ⚠️ confidence 必须回传: 前端思考面板要显示它,
                # 判定层门控也读得到。丢了它, 面板上恒显示 0.0,
                # 看起来像"模型没有把握", 实际日志里明明是 0.95。
                return {
                    "intent": intent,
                    "intent_confidence": confidence,
                    "intent_source": "deepseek",
                    "intent_probabilities": {},
                }
        except Exception as e:
            self.log(f"结构化输出异常, 降级 json.loads: {type(e).__name__}: {e}")

        response = get_llm(temperature=0.0).invoke(messages)

        parsed = parse_intent_json(response.content)
        if parsed is None:
            self.log(f"JSON 解析失败，降级为 general: {response.content[:100]}")
            return {
                "intent": "general",
                "intent_confidence": 0.0,
                "intent_source": "deepseek_fallback",
                "intent_probabilities": {},
            }

        intent = parsed.get("intent", "general")
        confidence = parsed.get("confidence", 0.0)
        self.log(f"意图: {intent} (置信度: {confidence})")
        return {
            "intent": intent,
            "intent_confidence": confidence,
            "intent_source": "deepseek_fallback",
            "intent_probabilities": {},
        }
