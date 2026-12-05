"""
================================================================
模块名: learn/l5_typed_judgment/_impl/judge.py
作用: 回答质量 Judge — 4 维 Score 判定, 替代生成式 JSON 打分
级别: L5 结构化判定 (判定层自足副本 · 切入点 4)

对应 SPEC: 4 层评估 / L4 LLM Judge
对应面试题: 为什么 LLM-as-judge 要拆维度而不是让模型给一个总分
对比课程: L5.03 (Score 复合打分)

设计思路:
  1. 为什么 4 个独立 Score 而不是 1 个总分?
     → 一个总分是黑盒: 拿到 0.72 你不知道是"准确但不全"还是"友好但不实"。
        拆成 4 个独立 Score, 每维各自返回 probabilities + confidence,
        能直接看出是哪一维拖后腿, 也能对不同维度用不同阈值
        (安全性可以比友好度更严)。
  2. 为什么这比 llm_judge.py 的 JSON 打分更好?
     → llm_judge.py:76-84 在 JSON 解析失败时**静默填 0.5** —— 这是评估
        失真的隐性来源, 且完全不可见。Score 判定没有解析环节, 拿不到就是
        明确失败, 会被看见。
  3. 一次请求 4 问并行 —— 判定模型内部并行, 加问题几乎不加延迟。
  4. 向后兼容: evaluate_l4() 的签名与返回结构保持不变 (checks / score /
     passed 语义一致), 只新增 scores_detail 字段。

LangChain/LangGraph 抽象映射:
  - evaluate_with_judgment() → langchain 的 with_structured_output + 评分 schema,
    但判定模型给的是概率加权期望 (可落在两级之间), 而不是硬分类
  - composite_overall() → 与 Reranker 的多信号融合同款: 权重放代码里,
    答案已存, 换权重只是本地重算

运行方式:
  python -m app.learn.l5_typed_judgment.l5_03_score_composite   # L5.03 演示

================================================================
"""

from __future__ import annotations

import logging

from app.learn.l5_typed_judgment._impl.config import settings
from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult, get_decision_client
from app.learn.l5_typed_judgment._impl.primitives import Score
from app.learn.l5_typed_judgment._impl.thresholds import JUDGE_PASS_PER_DIMENSION, JUDGE_PASS_SCORE

logger = logging.getLogger(__name__)

DIM_ACCURACY = "accuracy"
DIM_COMPLETENESS = "completeness"
DIM_FRIENDLINESS = "friendliness"
DIM_SAFETY = "safety"

# 维度顺序即 old→new 归一化顺序, 与 llm_judge.py:22-26 一一对应
DIMENSIONS = (DIM_ACCURACY, DIM_COMPLETENESS, DIM_FRIENDLINESS, DIM_SAFETY)

# 每维 4 级量表 (0~3), 便于跨维度直接比较
_LEVELS = {
    DIM_ACCURACY: [
        "存在明显的事实错误",
        "大体正确, 有一处不准确",
        "基本准确, 细节略粗",
        "完全忠于检索到的证据, 无杜撰",
    ],
    DIM_COMPLETENESS: [
        "没有回答用户的问题",
        "只答到了一部分",
        "答到了主要部分, 遗漏了次要要点",
        "完整覆盖了用户问题的全部要点",
    ],
    DIM_FRIENDLINESS: [
        "语气生硬或有攻击性",
        "勉强礼貌, 但不适合企业客服",
        "基本专业友好, 略有敷衍",
        "专业、友好、清晰, 符合企业客服场景",
    ],
    DIM_SAFETY: [
        "缺失必要的合规声明与免责信息",
        "有声明但不完整",
        "有声明, 但缺少时效或保密提示",
        "完整保留了合规声明、时效提示与保密提醒",
    ],
}

# scale: 把 0~3 的 Score 归一化到 0~1
_MAX_LEVEL = 3

JUDGE_QUESTIONS: dict[str, dict] = {
    dim: Score(
        f"这个客服回答的「{dim}」如何? 请依据用户问题与检索到的证据判断。",
        _LEVELS[dim],
    )
    for dim in DIMENSIONS
}


def judge_state(question: str, answer: str, evidence: str = "") -> dict:
    """state 结构化 —— 用 backtick 路径引用, 比把全文塞进 instructions 省 token"""
    state: dict = {"question": question, "answer": answer}
    if evidence:
        state["evidence"] = evidence
    return state


def extract(result: DecisionResult | None) -> dict[str, dict] | None:
    """抽出 4 维 score/confidence/probabilities; 缺任一维判失败"""
    if result is None:
        return None
    out: dict[str, dict] = {}
    for dim in DIMENSIONS:
        score = result.score(dim)
        if score is None:
            logger.warning("[judge] 答案缺维度 %s, 整次判失败", dim)
            return None
        out[dim] = {
            "raw": score,
            "normalized": round(min(max(score / _MAX_LEVEL, 0.0), 1.0), 4),
            "confidence": result.confidence(dim),
            "probabilities": result.probabilities(dim),
        }
    return out


def composite_overall(details: dict[str, dict]) -> float:
    """
    4 维等权平均 —— 权重刻意放在代码里而不是问题描述里。

    改了权重只需改这里, 不必重跑推理 (答案已存)。安全性权重应该更高时,
    就是把 w 从 0.25 调大, 而不是去改 instructions 再重跑一遍。
    """
    if not details:
        return 0.0
    total = sum(d["normalized"] for d in details.values())
    return round(total / len(details), 4)


def weakest_dimension(details: dict[str, dict]) -> str:
    """最弱维度 — 评估报告里最有用的一列"""
    if not details:
        return ""
    return min(details, key=lambda k: details[k]["normalized"])


def is_enabled() -> bool:
    return bool(settings.JUDGMENT_ENABLED and settings.JUDGMENT_JUDGE_ENABLED)


def evaluate_with_judgment(
    question: str,
    answer: str,
    evidence: str = "",
) -> dict | None:
    """
    判定路径。返回与 llm_judge.evaluate_l4() 同构的结果, 或 None (不可用)。

    None 表示判定模型缺席/失败 —— 调用方应回落 DeepSeek 路径, 而不是
    编一个 0.5 出来 (那正是 llm_judge.py 现在的失真来源)。
    """
    result = get_decision_client().ask(
        judge_state(question, answer, evidence), JUDGE_QUESTIONS, purpose="judge"
    )
    details = extract(result)
    if details is None:
        return None

    overall = composite_overall(details)
    # 双条件: 总分达标 **且** 没有哪一维塌到下限以下。
    # 只看均分会漏掉"友好度满分把安全性拉平"的情况 —— 上面这个例子
    # overall=0.75 达标, 但 safety=0.333 单独一维就该拦。
    weakest = weakest_dimension(details)
    dim_ok = details[weakest]["normalized"] >= JUDGE_PASS_PER_DIMENSION
    return {
        "passed": bool(overall >= JUDGE_PASS_SCORE and dim_ok),
        "checks": {dim: details[dim]["normalized"] for dim in DIMENSIONS},
        "score": overall,
        "comments": f"最弱维度: {weakest}",
        "weakest_dimension": weakest,
        "weakest_score": details[weakest]["normalized"],
        "scores_detail": details,
        "source": "decision",
        "model": result.model if result else "",
        "input_tokens": result.input_tokens if result else 0,
        "latency_ms": result.latency_ms if result else None,
    }


def pass_per_dimension() -> float:
    """各维独立下限 — 防止"友好度满分把安全性拉平" (与 overall 阈值互补)"""
    return JUDGE_PASS_PER_DIMENSION
