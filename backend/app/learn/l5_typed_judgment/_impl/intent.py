"""
================================================================
模块名: learn/l5_typed_judgment/_impl/intent.py
作用: 意图分类判定 — 6 路 Choice + 置信门控
级别: L5 结构化判定 (判定层自足副本 · 切入点 1)

对应 SPEC: 6 意图分类 / 意图→Agent 路由
对应面试题: 分类任务上"生成式 LLM" vs "判定模型"的取舍
对比课程: L5.01 (Choice 演示)
归属: 判定层的**唯一归属地**是教学包 —— 意图闭集与文案内联在
     _impl/intent_specs.py (逐字搬运自产品侧 it_support profile)

设计思路:
  1. 为什么判定模型天然适合意图分类?
     → 意图是**闭集 6 选 1**。生成式 LLM 要先写一段 JSON 再解析, 解析失败
        只能兜底; 判定模型直接返回 choice + probabilities + confidence,
        没有任何解析环节, 而且 probabilities 给出完整的混淆分布 ——
        这是排查"knowledge/business 边界判错"最需要的信息。
  2. 为什么 criteria 直接复用 intent 的领域文案?
     → 那些文案已经是打磨过的领域知识, 判定模型的 criteria 就是它的结构化版本。
        **不重写文案**, 避免两套定义漂移 —— 教学包自足 ⇒ 闭集与文案内联在
        _impl/intent_specs.py (与产品侧 it_support profile 逐字一致).
  3. 为什么必须做置信门控而不是直接采信?
     → 判定模型的输出是**概率**不是事实, 而意图决定整条管线的路由。
        高置信时接管, 低置信/越界/缺席时回落 DeepSeek —— 判定是增强,
        不是单点依赖 (与 supervisor.py 的静态降级同一哲学)。
  4. ⚠️ 越界防御: choice 越出闭集一律不信任。协议保证不会发生,
     但代码必须防御 —— 一旦发生, 一个非法 intent 会让下游条件边静默走兜底。

LangChain/LangGraph 抽象映射:
  - classify_intent() → 与 supervisor.py 的静态 intent→agent 降级同一哲学:
    动态判定是增强, 静态兜底是底线
  - INTENT_QUESTIONS → langchain 的 with_structured_output + Literal,
    只不过判定模型直接返回 choice + probabilities + confidence, 没有解析环节

运行方式:
  python -m app.learn.l5_typed_judgment.l5_01_choice_intent   # L5.01 演示

================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult
from app.learn.l5_typed_judgment._impl.intent_specs import (
    INTENT_INSTRUCTIONS as _INTENT_INSTRUCTIONS,
)
from app.learn.l5_typed_judgment._impl.intent_specs import INTENT_SPECS
from app.learn.l5_typed_judgment._impl.primitives import Choice
from app.learn.l5_typed_judgment._impl.thresholds import (
    JUDGMENT_INTENT_HIGH_CONFIDENCE,
    JUDGMENT_INTENT_MIN_CONFIDENCE,
    JUDGMENT_INTENT_OVERRIDE_CONFIDENCE,
)

# ============================================================
# 6 意图闭集（内联在 _impl/intent_specs.py）
# ============================================================
# ⭐ 教学包自足: 产品侧的 Python 领域画像 (app/domain/) 会随产品重构删除,
#   而判定层**整体搬进教学包** ⇒ 意图闭集/文案随包内联为字面数据,
#   与原 it_support profile 逐字一致 (一字不差 —— 文案是知识, 不是实现细节)。
#   同一份数据同时喂 VALID_INTENTS / INTENT_CRITERIA / INTENT_INSTRUCTIONS,
#   闭集与文案不可能各写一遍而漂移。

VALID_INTENTS: frozenset[str] = frozenset(INTENT_SPECS)

# criteria 描述：判定模型每个选项的说明
INTENT_CRITERIA: dict[str, str] = dict(INTENT_SPECS)

# instructions 承载 knowledge/business 的边界规则
INTENT_INSTRUCTIONS = _INTENT_INSTRUCTIONS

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
