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
================================================================
"""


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
    """
    if not must_include:
        return 1.0
    
    covered = sum(1 for kw in must_include if kw.lower() in answer.lower())
    return covered / len(must_include)


def evaluate_l2(
    predicted_intent: str,
    expected_intent: str,
    predicted_entities: list[str],
    expected_entities: list[str],
    answer: str,
    must_include: list[str],
) -> dict:
    """
    L2 参考评估
    
    返回:
        {
            "passed": bool,
            "checks": {
                "intent": {"passed": bool, "score": float},
                "entity_f1": {"score": float},
                "keyword_coverage": {"score": float}
            },
            "score": float
        }
    """
    # 意图准确率
    intent_match, intent_score = evaluate_intent_accuracy(predicted_intent, expected_intent)
    
    # 实体 F1
    entity_f1 = evaluate_entity_f1(predicted_entities, expected_entities)
    
    # 关键词覆盖
    keyword_cov = evaluate_keyword_coverage(answer, must_include)
    
    # 综合得分（加权平均）
    weights = {"intent": 0.4, "entity": 0.3, "keyword": 0.3}
    score = (
        weights["intent"] * intent_score
        + weights["entity"] * entity_f1
        + weights["keyword"] * keyword_cov
    )
    
    return {
        "passed": score >= 0.7,
        "checks": {
            "intent": {"passed": intent_match, "score": intent_score},
            "entity_f1": {"score": entity_f1},
            "keyword_coverage": {"score": keyword_cov},
        },
        "score": round(score, 4),
    }