"""
================================================================
模块名: reference.py
作用: L2 参考评估 — 基于黄金答案的精确匹配

设计思路:
  1. 为什么 L2 是精确匹配？
     → 意图识别、实体识别、FAQ 命中率等可以用精确匹配衡量
     → 这类指标不需要 LLM 判断，规则即可
  2. 评估维度:
     - 意图准确率: 系统识别的意图是否与预期一致
     - 实体识别 F1: 抽取的实体是否与预期一致
     - 关键词覆盖: 回答是否包含预期关键词
     ⚠️ 前两个维度在切片 1.8-c 之后**整体退役**（内核没有意图/实体），
        实际生效的只有关键词覆盖 —— 见文件后半段的说明。
================================================================
⭐ 语义维度（意图 + 实体）退役（2026-12-05 切片 1.8-c）
================================================================
  内核（`app/agent/kernel/**`）里**没有意图、没有实体**（规约决策 10：
  意图与角色不再是概念）⇒ 这两个维度不再有"预测值"可比。

  所以 L2 的开关从"只切意图层"升级为"**语义维度整体退役**"
  （`check_semantic_dims`）：意图与实体一起跳过，剩下的**关键词覆盖**
  单独承担 L2 的分数（在剩下的一维上重新归一化）。

  ⚠️ 为什么实体维度必须一起退: 黄金集里 `expected_entities` 非空的用例，
     预测实体恒为空 ⇒ 实体 F1 恒 0 分 ⇒ 会把 L2 分数系统性拖到 0.7 以下，
     让"维度不存在"伪装成"答案质量差"。
"""

from typing import Any


def evaluate_intent_accuracy(predicted: str, expected: str) -> tuple[bool, float]:
    """
    意图识别准确率

    参数:
        predicted: 系统识别的意图
        expected: 黄金集中的预期意图

    返回:
        (是否匹配, 得分)
    """
    match = predicted == expected
    return match, 1.0 if match else 0.0


def evaluate_entity_f1(predicted_entities: list[str], expected_entities: list[str]) -> float:
    """
    实体识别 F1 分数

    参数:
        predicted_entities: 系统抽取的实体名称列表
        expected_entities: 黄金集中的预期实体列表

    返回:
        F1 分数 (0-1)
    """
    if not expected_entities:
        return 1.0 if not predicted_entities else 0.5

    predicted_set = set(predicted_entities)
    expected_set = set(expected_entities)

    # 交集
    true_positives = len(predicted_set & expected_set)

    # 精确率 = TP / 预测总数
    precision = true_positives / len(predicted_set) if predicted_set else 0.0

    # 召回率 = TP / 期望总数
    recall = true_positives / len(expected_set) if expected_set else 0.0

    # F1
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def evaluate_keyword_coverage(answer: str, must_include: list[str]) -> float:
    """
    关键词覆盖率

    参数:
        answer: 系统回答
        must_include: 必须包含的关键词列表

    返回:
        覆盖率 (0-1)

    ⭐ 判据 = `pack_golden.matches_token`（质量闭环 M3-d 起带边界）：
       与包黄金集的 must_include 是**同一份**实现，不自己写裸子串。
    """
    from app.evaluation.pack_golden import matches_token

    if not must_include:
        return 1.0

    covered = sum(1 for kw in must_include if matches_token(answer, kw))
    return covered / len(must_include)


def evaluate_l2(
    predicted_intent: str,
    expected_intent: str,
    predicted_entities: list[str],
    expected_entities: list[str],
    answer: str,
    must_include: list[str],
    check_intent: bool = True,
    check_semantic_dims: bool = True,
) -> dict:
    """
    L2 参考评估

    ⭐ `check_semantic_dims=False` 时**语义维度（意图 + 实体）整层退役**
      （2026-12-05 切片 1.8-c，内核里没有意图/实体这两个概念）:
      跳过时该层**不计入权重**（在剩下的维度上重新归一化）——
      被跳过的维度不该以 0 分的形式惩罚任何指标，
      否则"我们承认它不存在"会变成"我们承认它不存在，所以扣它 70% 的 L2 分"。

    ⭐ `check_intent=False`（旧开关，仅切意图层）保留兼容:
      实体层仍参与评分。默认 `check_semantic_dims=True` ⇒ 既有调用方行为不变。

    返回:
        {
            "passed": bool,
            "checks": {
                "intent": {"passed": bool, "score": float | None, "skipped": bool},
                "entity_f1": {"score": float | None, "skipped": bool},
                "keyword_coverage": {"score": float}
            },
            "score": float
        }
    """
    # 关键词覆盖（**任何分支下都参与** —— 语义维度退役后它独自承担 L2）
    keyword_cov = evaluate_keyword_coverage(answer, must_include)

    if not check_semantic_dims:
        # ---- 语义维度整体退役：只留关键词覆盖，并在这一维上归一化 ----
        weights = {"keyword": 0.3}
        score = weights["keyword"] * keyword_cov / sum(weights.values())
        intent_check: dict[str, Any] = {"passed": True, "score": None, "skipped": True}
        entity_check: dict[str, Any] = {"score": None, "skipped": True}
    else:
        # 实体 F1
        entity_f1 = evaluate_entity_f1(predicted_entities, expected_entities)

        if check_intent:
            # 意图准确率
            intent_match, intent_score = evaluate_intent_accuracy(
                predicted_intent, expected_intent
            )
            weights = {"intent": 0.4, "entity": 0.3, "keyword": 0.3}
            score = (
                weights["intent"] * intent_score
                + weights["entity"] * entity_f1
                + weights["keyword"] * keyword_cov
            )
            # ⭐ 双分支赋值: 类型标注只放**首处** (第二处再标 = mypy no-redef)
            intent_check = {"passed": intent_match, "score": intent_score, "skipped": False}
            entity_check = {"score": entity_f1, "skipped": False}
        else:
            weights = {"entity": 0.3, "keyword": 0.3}
            score = (
                weights["entity"] * entity_f1
                + weights["keyword"] * keyword_cov
            ) / sum(weights.values())
            intent_check = {"passed": True, "score": None, "skipped": True}
            entity_check = {"score": entity_f1, "skipped": False}

    return {
        "passed": score >= 0.7,
        "checks": {
            "intent": intent_check,
            "entity_f1": entity_check,
            "keyword_coverage": {"score": keyword_cov},
        },
        "score": round(score, 4),
    }
