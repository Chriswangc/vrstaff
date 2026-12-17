"""
================================================================
守卫: L3（RAGAS 启发式）对**中文**必须成立
================================================================
为什么要有这条守卫
------------------
旧实现用**空白分词**（`text.split()`）⇒ **中文句子没有空白**
⇒ 一整句被当成**一个词** ⇒ 三条指标全部退化成「整串包含」判断：

| 指标 | 旧行为（中文） |
|---|---|
| faithfulness | 「整句是否是上下文的子串」⇒ 归纳句几乎不可能 ⇒ **恒 ~0** |
| answer_relevance | 「问题整串是否出现在答案里」⇒ 几乎不可能命中 |
| context_recall | 「每行前 15 字是否出现在上下文里」⇒ 几乎不可能命中 |

实测后果（真模型 48 条，2026-12-07，**修复前**）：**L3 均值 0.2177 / 0 条通过**，
而同批答案的 **L4（真模型判定）均值 0.8798 / 42 条通过** ⇒
**矛盾在 L3 这一侧** ⇒ composite 被这一维拖垮（权重 0.2）
⇒ 逐条 `composite ≥ 0.85` 只有 **2/44**。
（**修复后**：L3 均值 **0.5204 / 14/42**、逐条 ≥0.85 **22/42**、门禁仍绿
⇒ 这一维不再失效。⚠️ 修复前后数值**不可直接比大小**。
⚠️ **L3 ≠ 答案质量**：逐条 L3~L4 相关系数 **−0.374**（剔除 6 条拒答/转人工类后
**−0.101**）⇒ L3 衡量的是「**可 grounding 率**」⇒ 拒答 / 转人工 / 寒暄类答案天然得 0。）

⭐ 这条守卫守的是「**分词器对中文产出多个内容词**」这个根因，
   而不只是几个分数 —— 分数可以在别的实现里也"看起来合理"，
   但只要分词退化成"整句一个词"，指标就必然失效。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.evaluation.ragas_eval import (  # noqa: E402
    evaluate_answer_relevance,
    evaluate_context_recall,
    evaluate_faithfulness,
    evaluate_l3,
    tokenize,
)

#: 一条**真实形状**的中文问答（取自 IT 包语料的风格）
_ANSWER = (
    "支付网关支持异步回调，超时时间为 30 秒。"
    "订单中心负责订单落库，支付网关负责收单与对账。"
)
_CONTEXT = (
    "支付网关文档：异步回调最长 30 秒超时，超时后进入人工核查流程。"
    "订单中心负责订单创建与状态机流转。"
)
_QUESTION = "支付网关的回调超时是多少？"


class TestChineseTokenization:
    """⭐ 根因守卫：分词必须对中文成立。"""

    def test_a_chinese_sentence_yields_several_content_words(self) -> None:
        tokens = tokenize("支付网关支持异步回调")
        assert len(tokens) >= 3, f"中文分词退化成了整句一个词: {tokens!r}"
        assert "支付" in tokens or "网关" in tokens, tokens

    def test_stopwords_are_dropped(self) -> None:
        """⭐ 停用词必须被丢掉（否则「的/了」会让任何文本都"相关"）。

        ⚠️ 用例里**必须含多字停用词**（如「可以」）⇒ 否则这条守卫在"不过滤"时仍然绿
        （实测踩过两次：探针报「守卫仍然绿 ⇒ 这条守卫是装饰」——
        第一次只含「的/是」，而它们是**单字**，删掉停用词过滤后仍被
        `len(word) >= 2` 挡掉 ⇒ 守卫抓不住它要抓的性质）。
        """
        tokens = tokenize("支付网关可以支持异步回调")
        assert "可以" not in tokens, tokens
        # 内容词仍在
        assert "支付" in tokens or "网关" in tokens or "回调" in tokens, tokens

    def test_ascii_words_are_kept_and_lowercased(self) -> None:
        tokens = tokenize("SLA 等级与 SLA 一致")
        assert "sla" in tokens, tokens

    def test_tokenization_is_independent_of_import_order(self) -> None:
        """⭐⭐ 分词结果**不许**取决于「之前导入了什么」。

        ⚠️ 这条守的是 2026-12-07 verifier 抓出的**顺序依赖**：
          `app/knowledge/retrieval/bm25.py` 在 **import 期**调 `jieba.suggest_freq(...)`
          改写**全局**词典 ⇒ 同一段文本在导入 bm25 前后分词**不同**
          （实测 `支付网关支持异步回调`：导入前 `支付/网关/...`，
            导入后 `支付网关/...`）
          ⇒ ① **指标不可复现**（L3 分数取决于「之前跑过什么」）；
            ② 守卫**时红时绿**（顺序依赖）。

        ⇒ 修法：分词用**自己的 Tokenizer 实例**（词典独立）。
        """
        import jieba

        # 先污染**全局**词典（模拟 bm25 的 import 期副作用）
        jieba.suggest_freq("支付网关", tune=True)
        try:
            tokens = tokenize("支付网关支持异步回调")
        finally:
            # 复原（别把污染留给后面的用例）
            try:
                jieba.suggest_freq("支付网关", tune=False)
            except Exception:  # noqa: BLE001 - 复原失败不该让用例红
                pass
        assert "支付网关" not in tokens, (
            f"分词被全局 jieba 词典污染了（同一段文本换了结果）: {tokens!r}"
        )
        assert "支付" in tokens or "网关" in tokens, tokens

    def test_empty_text_yields_no_tokens(self) -> None:
        assert tokenize("") == []
        assert tokenize("，。！？") == []


class TestFaithfulnessOnChinese:
    def test_a_supported_chinese_answer_scores_high(self) -> None:
        """⭐ 被上下文支持的答案 ⇒ 忠实度**明显 > 0**（旧实现恒 ~0）。"""
        score = evaluate_faithfulness(_ANSWER, _CONTEXT)
        assert score > 0.5, f"中文忠实度仍然失效: {score}"

    def test_a_fabricated_answer_scores_lower(self) -> None:
        """编造的答案（内容词都不在上下文里）⇒ 忠实度明显更低。"""
        fabricated = "区块链共识算法采用拜占庭容错，节点通过 PBFT 达成最终一致。"
        supported = evaluate_faithfulness(_ANSWER, _CONTEXT)
        made_up = evaluate_faithfulness(fabricated, _CONTEXT)
        assert made_up < supported, f"编造内容没能被区分: {made_up} vs {supported}"

    def test_empty_inputs_score_zero(self) -> None:
        assert evaluate_faithfulness("", _CONTEXT) == 0.0
        assert evaluate_faithfulness(_ANSWER, "") == 0.0


class TestRelevanceAndRecallOnChinese:
    def test_answer_relevance_is_non_zero_for_a_matching_answer(self) -> None:
        score = evaluate_answer_relevance(_ANSWER, _QUESTION)
        assert score > 0.0, f"中文相关性仍然失效: {score}"

    def test_answer_relevance_is_zero_for_an_unrelated_answer(self) -> None:
        score = evaluate_answer_relevance("今天天气不错，适合去公园散步。", _QUESTION)
        assert score == 0.0, f"不相关的答案竟然拿了分: {score}"

    def test_context_recall_is_non_zero_for_a_covered_answer(self) -> None:
        score = evaluate_context_recall(_CONTEXT, _ANSWER)
        assert score > 0.5, f"中文召回率仍然失效: {score}"


class TestL3Shape:
    def test_l3_score_is_in_range_and_uses_the_new_metrics(self) -> None:
        result = evaluate_l3(answer=_ANSWER, question=_QUESTION, context=_CONTEXT)
        assert 0.0 <= result["score"] <= 1.0
        assert result["checks"]["faithfulness"] > 0.5
        assert result["checks"]["answer_relevance"] > 0.0
        assert result["checks"]["context_recall"] > 0.5
        # ⭐ 三条指标里**至少一条**要过 0.6 的线（否则 L3 恒红）
        assert result["passed"] is True

    def test_l3_on_empty_inputs_still_scores_zero(self) -> None:
        result = evaluate_l3(answer="", question="", context="")
        assert result["passed"] is False
        assert result["score"] == 0.0
