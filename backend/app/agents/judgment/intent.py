"""
================================================================
模块名: judgment/intent.py
作用: 意图分类判定 — 6 路 Choice + 置信门控
级别: L0 工业基线 (判定层 · 切入点 1)

对应 SPEC: 6 意图分类 / 意图→Agent 路由
对应面试题: 分类任务上"生成式 LLM" vs "判定模型"的取舍
对比课程: L0 agents/intent.py (DeepSeek 分类) / L5.01 (Choice 演示)

设计思路:
  1. 为什么判定模型天然适合意图分类?
     → 意图是**闭集 6 选 1**。生成式 LLM 要先写一段 JSON 再解析, 解析失败
        只能兜底; 判定模型直接返回 choice + probabilities + confidence,
        没有任何解析环节, 而且 probabilities 给出完整的混淆分布 ——
        这是排查"knowledge/business 边界判错"最需要的信息。
  2. 为什么 criteria 直接复用 intent.py 的 few-shot 文案?
     → 现有文案 (intent.py:51-56) 已经是打磨过的领域知识, 判定模型的 criteria
        就是它的结构化版本。**不重写文案**, 避免两套定义漂移。
  3. 为什么必须做置信门控而不是直接采信?
     → 判定模型的输出是**概率**不是事实, 而意图决定整条管线的路由。
        高置信时接管, 低置信/越界/缺席时回落 DeepSeek —— 判定是增强,
        不是单点依赖 (与 supervisor.py 的静态降级同一哲学)。
  4. ⚠️ 越界防御: choice 越出 6 类闭集一律不信任。协议保证不会发生,
     但代码必须防御 —— 一旦发生, 一个非法 intent 会让下游条件边静默走兜底。
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.agents.judgment.primitives import Choice
from app.utils.decision_client import DecisionResult
from app.utils.judgment_thresholds import (
    JUDGMENT_INTENT_HIGH_CONFIDENCE,
    JUDGMENT_INTENT_MIN_CONFIDENCE,
    JUDGMENT_INTENT_OVERRIDE_CONFIDENCE,
)

# ============================================================
# 6 意图闭集 (与 agents/intent.py:41-43 的 Literal 严格一致)
# ============================================================

VALID_INTENTS: frozenset[str] = frozenset({
    "knowledge", "business", "troubleshoot", "claim", "transfer", "general",
})

# criteria 描述复用 intent.py:51-56 的原文
INTENT_CRITERIA: dict[str, str] = {
    "knowledge": "系统知识查询:系统功能、配置方式、参数说明、权限申请、系统文档",
    "business": "业务流程咨询:业务流程怎么跑、业务规则、状态流转、端到端链路、业务逻辑",
    "troubleshoot": "故障排查:系统报错、错误码、服务异常、性能问题、登录失败",
    "claim": "工单服务:提交工单、查询工单进度、工单升级、催办",
    "transfer": "转人工:明确要求人工、投诉、抱怨机器人解决不了",
    "general": "闲聊:问候、无关话题、超出能力范围",
}

# instructions 承载 knowledge/business 的边界规则 (复用 intent.py:58-62 的 few-shot 核心)
INTENT_INSTRUCTIONS = (
    "判断这条企业内部知识库用户消息的主要意图。"
    "关键边界:knowledge 回答『系统是什么/怎么用』(功能列表、配置参数、申请流程);"
    "business 回答『业务怎么运作』(支付流程、订单流转、退款规则、审批链路)。"
    "涉及『流程』且主语是业务对象(订单/支付/退款/审批)→ business;"
    "主语是操作(申请权限/配置/发布)→ knowledge。"
    "另外: 出现错误码 (ERR-XXXX) → troubleshoot; 出现工单编号 (TKT-) 或"
    "提交/催办工单 → claim; 明确要求人工或真人 → transfer; 问候或无关闲聊 → general。"
)

INTENT_QID = "intent"

# 供 agents/intent.py 消费的 questions 映射 (单问题 → 单次请求)
INTENT_QUESTIONS: dict[str, dict] = {
    INTENT_QID: Choice(INTENT_INSTRUCTIONS, INTENT_CRITERIA),
}


# ============================================================
# 判定结果
# ============================================================


@dataclass
class IntentJudgment:
    """意图判定的最终结论。source 标明这一步是谁给的, 供 A/B 对账。"""

    intent: str
    confidence: float = 0.0
    probabilities: dict[str, float] = field(default_factory=dict)
    source: Literal["decision", "deepseek", "fallback"] = "fallback"

    @property
    def high_confidence(self) -> bool:
        return self.confidence >= JUDGMENT_INTENT_HIGH_CONFIDENCE


# ============================================================
# 纯函数路由
# ============================================================


def trustworthy(result: DecisionResult | None) -> IntentJudgment | None:
    """
    只回答一个问题: 这个判定**能不能采信**? (纯函数, 不碰网络)

    返回 None 表示不能采信 —— 调用方据此走原有的 DeepSeek 路径。
    生产接入点 (agents/intent.py) 用它做"要不要跳过 DeepSeek 调用"的判断,
    门控逻辑因此只有这一份实现, 不会在两处漂移。
    """
    if result is None:
        return None

    choice = result.choice(INTENT_QID)
    confidence = result.confidence(INTENT_QID)
    probabilities = result.probabilities(INTENT_QID)

    # 越界防御: 协议保证 choice 落在 criteria 内, 但一旦违反必须不信任。
    # 一个非法 intent 会让下游条件边静默走兜底, 故障点离现场很远。
    if choice not in VALID_INTENTS:
        return None

    if confidence is None or confidence < JUDGMENT_INTENT_MIN_CONFIDENCE:
        return None

    return IntentJudgment(
        intent=choice,
        confidence=confidence,
        probabilities=probabilities,
        source="decision",
    )


def classify_intent(
    result: DecisionResult | None,
    deepseek_fallback: str,
) -> IntentJudgment:
    """
    判定答案 + 置信门控 → 最终意图。**纯函数**, 不碰网络。

    门控规则全部委托给 trustworthy(), 这里只负责"不能采信时用谁"。

    返回:
        IntentJudgment, source 标明来源:
          "decision" — 高置信采信判定
          "deepseek" — 回落 DeepSeek (判定缺席/越界/置信不足)
          "fallback" — 连 DeepSeek 都没给, 用安全默认值
    """
    safe_fallback = deepseek_fallback if deepseek_fallback in VALID_INTENTS else "general"
    judgment = trustworthy(result)
    if judgment is not None:
        return judgment
    return IntentJudgment(
        intent=safe_fallback,
        confidence=0.0,
        probabilities=result.probabilities(INTENT_QID) if result else {},
        source="deepseek" if deepseek_fallback in VALID_INTENTS else "fallback",
    )


def should_override_deepseek(judgment: IntentJudgment, deepseek_intent: str) -> bool:
    """
    双跑期: 判定与 DeepSeek 意见相左时, 是否允许判定覆盖。

    规则: 判定置信需超过 JUDGMENT_INTENT_OVERRIDE_CONFIDENCE。
    两家意见相左通常意味着这句话本身有歧义, 这时更需要保守而不是自信。
    """
    if judgment.source != "decision":
        return False
    if judgment.intent == deepseek_intent:
        return True
    return judgment.confidence >= JUDGMENT_INTENT_OVERRIDE_CONFIDENCE
