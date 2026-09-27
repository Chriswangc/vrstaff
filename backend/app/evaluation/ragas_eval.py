"""
================================================================
模块名: ragas_eval.py
作用: L3 RAGAS 评估 — 使用 RAGAS 框架评估检索质量

设计思路:
  1. 为什么用 RAGAS？
     → RAGAS 是 RAG 系统的标准评估框架
     → 提供 Faithfulness（忠实度）、Answer Relevance（答案相关性）、
       Context Recall（上下文召回率）等标准化指标
  2. 评估维度:
     - Faithfulness: 回答是否忠实于检索到的上下文
     - Answer Relevance: 回答与问题的相关程度
     - Context Recall: 检索到的上下文是否覆盖了回答所需信息
================================================================
"""



# 真 ragas 库可用性标志 (有库且配置了 LLM 时可走真实现路径)
try:
    import ragas as _ragas_lib  # noqa: F401

    HAS_RAGAS = True
except ImportError:
    HAS_RAGAS = False

USE_REAL_RAGAS = False  # 真 RAGAS 需 LLM 逐句 claim 分解, 默认关闭 (成本)


def _evaluate_faithfulness_real(answer: str, context: str) -> float:
    """
    真 RAGAS Faithfulness (RAGAS EvaluationDataset.run() 流程).

    占位: 需要 LLM 做逐句 claim 分解与判定, 单测环境不调用;
    生产配置 LLM 后接入 (详见 docs/interview/04 RAGAS 章节).
    """
    raise NotImplementedError(
        "真 RAGAS Faithfulness 需要 LLM 配置, 当前单元测试不调用. "
        "生产环境用 RAGAS EvaluationDataset.run() 流程."
    )


def evaluate_faithfulness(answer: str, context: str) -> float:
    """
    评估回答忠实度
    
    回答是否基于上下文，没有编造信息
    
    参数:
        answer: 系统回答
        context: 检索到的上下文
    
    返回:
        忠实度分数 (0-1)
    """
    if not context or not answer:
        return 0.0
    
    # 简化版: 检查回答中的关键实体是否在上下文中出现
    # 生产环境应使用 RAGAS 的 Faithfulness 指标
    answer_sentences = [s.strip() for s in answer.split("。") if s.strip()]
    if not answer_sentences:
        return 0.0
    
    supported = 0
    for sentence in answer_sentences:
        # 检查句子中的关键信息是否在上下文中
        words = sentence.split()
        if len(words) < 3:
            continue
        # 取句子中较长的词（可能是实体或术语）
        key_terms = [w for w in words if len(w) >= 2]
        if not key_terms:
            continue
        # 如果有任意关键词在上下文中，认为该句有支撑
        if any(term in context for term in key_terms):
            supported += 1
    
    return supported / len(answer_sentences) if answer_sentences else 0.0


def evaluate_answer_relevance(answer: str, question: str) -> float:
    """
    评估答案相关性
    
    回答是否与问题相关
    
    参数:
        answer: 系统回答
        question: 用户问题
    
    返回:
        相关性分数 (0-1)
    """
    if not answer or not question:
        return 0.0
    
    # 简化版: 检查问题中的关键词是否在回答中出现
    # 生产环境应使用 RAGAS 的 AnswerRelevancy 指标
    question_keywords = set(question.split())
    # 过滤掉常见停用词
    stopwords = {"的", "了", "是", "在", "我", "有", "和", "不", "吗", "呢", "吧", "啊", "什么", "怎么", "为什么"}
    question_keywords = question_keywords - stopwords
    
    if not question_keywords:
        return 0.5
    
    covered = sum(1 for kw in question_keywords if kw in answer)
    return covered / len(question_keywords)


def evaluate_context_recall(context: str, answer: str) -> float:
    """
    评估上下文召回率
    
    检索到的上下文是否覆盖了回答所需信息
    
    参数:
        context: 检索到的上下文
        answer: 系统回答
    
    返回:
        召回率分数 (0-1)
    """
    if not context or not answer:
        return 0.0
    
    # 简化版: 检查回答中的关键信息是否都能在上下文中找到
    # 生产环境应使用 RAGAS 的 ContextRecall 指标
    answer_lines = [l.strip() for l in answer.split("\n") if l.strip() and len(l.strip()) > 10]
    if not answer_lines:
        return 0.0
    
    recalled = 0
    for line in answer_lines:
        # 取 line 的前 15 个字符作为特征
        feature = line[:15]
        if feature in context:
            recalled += 1
    
    return recalled / len(answer_lines) if answer_lines else 0.0


def evaluate_l3(answer: str, question: str, context: str) -> dict:
    """
    L3 RAGAS 评估
    
    返回:
        {
            "passed": bool,
            "checks": {
                "faithfulness": float,
                "answer_relevance": float,
                "context_recall": float
            },
            "score": float
        }
    """
    faithfulness = evaluate_faithfulness(answer, context)
    answer_relevance = evaluate_answer_relevance(answer, question)
    context_recall = evaluate_context_recall(context, answer)
    
    # 综合得分（加权平均）
    weights = {"faithfulness": 0.4, "relevance": 0.3, "recall": 0.3}
    score = (
        weights["faithfulness"] * faithfulness
        + weights["relevance"] * answer_relevance
        + weights["recall"] * context_recall
    )
    
    return {
        "passed": score >= 0.6,
        "checks": {
            "faithfulness": round(faithfulness, 4),
            "answer_relevance": round(answer_relevance, 4),
            "context_recall": round(context_recall, 4),
        },
        "score": round(score, 4),
    }