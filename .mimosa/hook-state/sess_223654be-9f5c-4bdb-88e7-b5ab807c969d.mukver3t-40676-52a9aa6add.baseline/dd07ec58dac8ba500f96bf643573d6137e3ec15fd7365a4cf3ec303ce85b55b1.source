"""
================================================================
模块名: test_l5_01_choice_intent.py
作用: L5.01 Choice 原语测试 — 闭集分类与置信门控
级别: L5 单元测试
对应 SPEC: TDD 测试规范 — L5.01 seam
================================================================
"""

import pytest
from app.agents.judgment import intent as j_intent
from app.utils.decision_client import DecisionResult
from app.utils.judgment_thresholds import JUDGMENT_INTENT_MIN_CONFIDENCE

from tests.learn_l5.conftest import make_choice


class TestIntentCriteria:
    """seam: criteria 必须与 6 类闭集严格一致"""

    def test_criteria_covers_closed_set(self):
        assert set(j_intent.INTENT_CRITERIA) == j_intent.VALID_INTENTS

    def test_criteria_keys_match_intent_literal(self):
        """与 agents/intent.py 的 Literal 保持一致 (约定: 意图名多处同步)"""
        import typing

        from app.agents.intent import IntentResult

        literal_args = set(typing.get_args(IntentResult.__annotations__["intent"]))
        assert literal_args == j_intent.VALID_INTENTS
        assert set(j_intent.INTENT_CRITERIA) == literal_args

    def test_single_question_per_call(self):
        assert list(j_intent.INTENT_QUESTIONS) == [j_intent.INTENT_QID]
        assert j_intent.INTENT_QUESTIONS[j_intent.INTENT_QID]["type"] == "choice"


class TestTrustworthy:
    """seam: trustworthy() — 能不能采信"""

    def test_high_confidence_is_trusted(self):
        j = j_intent.trustworthy(make_choice("business", 0.93))
        assert j is not None
        assert j.intent == "business"
        assert j.source == "decision"
        assert j.high_confidence is True

    def test_low_confidence_rejected(self):
        assert j_intent.trustworthy(make_choice("claim", 0.20)) is None

    def test_boundary_exactly_at_threshold_trusted(self):
        """门限是 >= 语义, 边界值应当被采信"""
        j = j_intent.trustworthy(
            make_choice("claim", JUDGMENT_INTENT_MIN_CONFIDENCE)
        )
        assert j is not None and j.intent == "claim"

    def test_out_of_closed_set_rejected(self):
        """越界防御: 协议保证不会发生, 但必须防"""
        assert j_intent.trustworthy(make_choice("HACK", 0.99)) is None

    def test_none_rejected(self):
        assert j_intent.trustworthy(None) is None

    def test_missing_confidence_rejected(self):
        r = DecisionResult(answers={"intent": {"type": "choice", "choice": "knowledge"}})
        assert j_intent.trustworthy(r) is None


class TestClassifyIntent:
    """seam: classify_intent() — 门控 + 回落"""

    def test_falls_back_when_absent(self):
        j = j_intent.classify_intent(None, "troubleshoot")
        assert j.intent == "troubleshoot"
        assert j.source == "deepseek"

    def test_falls_back_on_low_confidence(self):
        j = j_intent.classify_intent(make_choice("claim", 0.10), "knowledge")
        assert j.intent == "knowledge"
        assert j.source == "deepseek"

    def test_takes_over_when_trustworthy(self):
        j = j_intent.classify_intent(make_choice("claim", 0.94), "knowledge")
        assert j.intent == "claim"
        assert j.source == "decision"

    def test_invalid_fallback_is_replaced_by_general(self):
        """fallback 越界也要防御"""
        j = j_intent.classify_intent(None, "NOT_AN_INTENT")
        assert j.intent == "general"
        assert j.source == "fallback"

    def test_probabilities_preserved_on_rejection(self):
        """回落时仍保留分布 —— 这是排查边界判错的关键信息"""
        r = make_choice("knowledge", 0.41, {"knowledge": 0.46, "business": 0.47})
        j = j_intent.classify_intent(r, "general")
        assert j.source == "deepseek"
        assert j.probabilities["business"] == pytest.approx(0.47)


class TestOverride:
    """seam: should_override_deepseek() — 双跑期是否允许覆盖"""

    def test_agreement_always_allows(self):
        j = j_intent.classify_intent(make_choice("knowledge", 0.55), "knowledge")
        assert j_intent.should_override_deepseek(j, "knowledge") is True

    def test_disagreement_needs_extra_confidence(self):
        low = j_intent.classify_intent(make_choice("business", 0.55), "knowledge")
        assert j_intent.should_override_deepseek(low, "knowledge") is False

        high = j_intent.classify_intent(make_choice("business", 0.95), "knowledge")
        assert j_intent.should_override_deepseek(high, "knowledge") is True

    def test_never_overrides_when_not_decision_sourced(self):
        j = j_intent.classify_intent(None, "knowledge")
        assert j_intent.should_override_deepseek(j, "knowledge") is False


class TestDemoOffline:
    """seam: L5 demo 离线可跑 (conftest 已确保零网络)"""

    def test_demo_client_produces_all_levels(self, demo_client):
        from app.learn.l5_typed_judgment._demo_client import DEMO_INTENTS

        sources = set()
        for message in DEMO_INTENTS:
            result = demo_client.ask(message, j_intent.INTENT_QUESTIONS, purpose="intent")
            sources.add(j_intent.trustworthy(result) is not None)
        assert sources == {True, False}, "构造数据应同时包含可采信与不可采信项"
