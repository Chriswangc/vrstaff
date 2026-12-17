"""
================================================================
模块名: ragas_eval.py
作用: L3 RAGAS 评估 — 检索/答案质量的三条启发式指标
================================================================
设计思路:
  1. 为什么是「启发式」而不是真 RAGAS：
     真 RAGAS（`ragas` 库）需要 LLM 逐句做 claim 分解与判定 ⇒
     成本高、且**离线档跑不了**。本模块保留一条**确定性**的降级路径，
     让「接线是否通、断言有没有真的执行」在**没有真模型**的环境里也能验。
     真 RAGAS 的接入点保留在 `_evaluate_faithfulness_real`（当前是占位）。

  2. ⭐⭐ **分词必须对中文成立**（2026-12-07 实测修）：
     旧实现用**空白分词**（`sentence.split()` / `question.split()`）。
     ⚠️ **中文句子没有空白** ⇒ 一整句被当成**一个词**
        ⇒ `faithfulness` 退化成「整句是否是上下文的子串」
           （模型写的归纳句几乎不可能是子串 ⇒ **恒 0**）
        ⇒ `answer_relevance` 退化成「问题整串是否出现在答案里」
        ⇒ `context_recall` 退化成「每行前 15 字是否出现在上下文里」。
     实测后果（真模型 48 条，**修复前**）：L3 均值 **0.2177 / 0 条通过**，
     而同一批答案的 L4（真模型判定）均值 **0.8798 / 42 条通过**
     ⇒ **矛盾在 L3 这一侧** ⇒ composite 被这一维拖垮（权重 0.2）
     ⇒ 逐条 `composite ≥ 0.85` 只有 2/44。
     ⇒ 现在改用 **jieba 分词**（检索层同一个依赖，`requirements.txt` 已声明）
        + 英文/数字用正则 ⇒ 三条指标在中文语料上**重新有意义**。
     ⭐ **修复后**（2026-12-07，重跑同一批 48 条）：L3 均值 **0.5204 / 14/42 通过**、
       逐条 composite ≥ 0.85 **22/42**、门禁仍绿 ⇒ 这一维**不再失效**。
       ⚠️ **修复前后 L3 数值不可直接比大小**（指标定义变了，不是「变好/变坏」）。
       ⚠️ **L3 ≠ 答案质量**：逐条实测 L3~L4 相关系数 **−0.374**（剔除拒答/转人工类后
       **−0.101**）⇒ L3 实际衡量的是「**答案里有多少内容词能落在检索片段里**」
       （可 grounding 率）⇒ **拒答 / 转人工 / 寒暄类答案天然得 0**
       ⇒ composite 是「检索支持度 + 答案质量」的**混合刻度**，不是质量刻度。

  3. 三条指标的方向（都保持可解释）：
     · faithfulness   —— 答案的**每句话**有多少内容词能在检索上下文里找到
     · answer_relevance —— 问题的内容词有多少出现在答案里
     · context_recall —— 答案的**每条要点**有多少内容词能在检索上下文里找到
     ⚠️ 真 RAGAS 的 context recall 用的是「参考答案的 claim 分解」
        ⇒ 本模块没有参考答案 ⇒ 用答案自身当代理（已在 docstring 写明）。
================================================================
"""

from __future__ import annotations

import re

# 真 ragas 库可用性标志 (有库且配置了 LLM 时可走真实现路径)
try:
    import ragas as _ragas_lib  # noqa: F401

    HAS_RAGAS = True
except ImportError:
    HAS_RAGAS = False

USE_REAL_RAGAS = False  # 真 RAGAS 需 LLM 逐句 claim 分解, 默认关闭 (成本)

#: 中文停用词（分词后丢掉 ⇒ 否则「的/了/是」会让任何两段文本都"相关"）
_STOPWORDS: frozenset[str] = frozenset(
    {
        "的", "了", "是", "在", "我", "有", "和", "不", "也", "都", "就", "还",
        "并", "而", "或", "但", "这", "那", "这个", "那个", "可以", "需要",
        "我们", "你们", "它们", "以及", "并且", "然后", "因此", "所以", "如果",
        "什么", "怎么", "为什么", "哪些", "吗", "呢", "吧", "啊", "请", "如下",
        "以上", "以下", "如下所示", "其中", "对于", "关于", "根据",
        "一个", "一种", "一些", "没有", "不能", "不会", "已", "将", "被", "把",
    }
)

#: 英文/数字/下划线词
_ASCII_TOKEN = re.compile(r"[A-Za-z0-9_]+")

#: 连续的中文片段
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")

#: jieba 是否可用（不可用 ⇒ 退回 bigram 分词）
_JIEBA_OK = True

#: ⭐ **独立的 jieba 分词器实例**（不用全局 `jieba.cut`）。
#:
#: ⚠️ 为什么必须独立（2026-12-07 verifier 抓出的**顺序依赖**）：
#:   `app/knowledge/retrieval/bm25.py` 在 **import 期**调 `jieba.suggest_freq(...)`
#:   把专有 token 写进**全局**词典 ⇒ 同一段文本在「导入 bm25 之前/之后」
#:   分词结果**不同**（实测：`支付网关支持异步回调`
#:   在导入 bm25 前切成 `支付/网关/...`，导入后切成 `支付网关/...`）
#:   ⇒ ① **指标不可复现**（同一个答案的 L3 分数取决于「之前跑过什么」）；
#:     ② 守卫会**时红时绿**（顺序依赖）。
#:   ⇒ 用**自己的 Tokenizer 实例** ⇒ 词典独立 ⇒ 分数只取决于文本本身。
_JIEBA_TOKENIZER = None


def _jieba_cut(text: str) -> list[str]:
    """用 jieba 切中文；jieba 不可用 ⇒ 退回 **bigram**（不抛）。"""
    global _JIEBA_OK, _JIEBA_TOKENIZER
    if _JIEBA_OK:
        try:
            import jieba

            if _JIEBA_TOKENIZER is None:
                _JIEBA_TOKENIZER = jieba.Tokenizer()
            return [w for w in _JIEBA_TOKENIZER.cut(text) if w.strip()]
        except Exception:  # noqa: BLE001 - 分词失败不该让评估崩掉
            _JIEBA_OK = False
    # 退回：相邻两字一组（比单字准，又不引入依赖）
    return [text[i : i + 2] for i in range(len(text) - 1)] or [text]


def tokenize(text: str) -> list[str]:
    """把文本切成**内容词**（中文按词、英文/数字按词，去停用词与单字噪声）。

    ⭐ 这就是旧实现最大的问题所在：旧实现用 `text.split()`（空白分词），
       对中文 ⇒ 整句变成一个"词" ⇒ 后面所有指标都退化成"整串包含"判断。

    返回: 内容词列表（可能为空 —— 例如只有停用词的句子）
    """
    if not text:
        return []
    tokens: list[str] = []
    for chunk in _CJK_RUN.findall(text):
        for word in _jieba_cut(chunk):
            word = word.strip()
            if len(word) >= 2 and word not in _STOPWORDS:
                tokens.append(word)
    tokens.extend(w.lower() for w in _ASCII_TOKEN.findall(text) if len(w) >= 2)
    return tokens


def _sentences(text: str) -> list[str]:
    """按中文/英文句读切句。"""
    parts = re.split(r"[。！？；!?;\n]+", text or "")
    return [p.strip() for p in parts if p.strip()]


def _claims(text: str) -> list[str]:
    """按行切「要点」（去掉 markdown 项目符号与编号）。"""
    out: list[str] = []
    for raw in (text or "").splitlines():
        line = re.sub(r"^\s*[-*+]\s*", "", raw)
        line = re.sub(r"^\s*\d+[.)、]\s*", "", line)
        line = line.strip()
        if line:
            out.append(line)
    return out


def _coverage(tokens: list[str], haystack: str) -> float:
    """`tokens` 里有多少能在 `haystack` 里找到（子串命中）。

    ⚠️ 用**逐词命中**而不是"整句是否子串"：模型的答案是归纳句，
       要求整句逐字出现在检索片段里 ⇒ 恒假（这正是旧实现的病根）。
    """
    if not tokens:
        return 0.0
    hay = haystack or ""
    hits = sum(1 for t in tokens if t in hay)
    return hits / len(tokens)


def _evaluate_faithfulness_real(answer: str, context: str) -> float:
    """
    真 RAGAS Faithfulness (RAGAS EvaluationDataset.run() 流程).

    占位: 需要 LLM 做逐句 claim 分解与判定, 单测环境不调用;
    生产配置 LLM 后接入 (详见 docs/archive/interview/04 RAGAS 章节).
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

    # 逐句看：这句话的内容词有多少能在上下文里找到
    per_sentence: list[float] = []
    for sentence in _sentences(answer):
        tokens = tokenize(sentence)
        if not tokens:
            continue
        per_sentence.append(_coverage(tokens, context))
    if not per_sentence:
        return 0.0
    return sum(per_sentence) / len(per_sentence)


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

    # 问题的内容词有多少出现在答案里
    tokens = tokenize(question)
    if not tokens:
        return 0.5
    return _coverage(tokens, answer)


def evaluate_context_recall(context: str, answer: str) -> float:
    """
    评估上下文召回率

    检索到的上下文是否覆盖了回答所需信息

    ⚠️ 真 RAGAS 的 context recall 用的是「**参考答案**的 claim 分解」；
       本模块**没有参考答案** ⇒ 用答案自身当代理：
       答案的每条要点里有多少内容词能在检索上下文里找到。
       （代理口径，已在模块 docstring 写明。）

    参数:
        context: 检索到的上下文
        answer: 系统回答

    返回:
        召回率分数 (0-1)
    """
    if not context or not answer:
        return 0.0

    per_claim: list[float] = []
    for claim in _claims(answer):
        tokens = tokenize(claim)
        if not tokens:
            continue
        per_claim.append(_coverage(tokens, context))
    if not per_claim:
        return 0.0
    return sum(per_claim) / len(per_claim)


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
