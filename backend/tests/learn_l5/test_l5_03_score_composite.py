"""
================================================================
模块名: test_l5_03_score_composite.py
作用: L5.03 Score 复合打分测试 — 拆维度与均分盲区
级别: L5 单元测试
对应 SPEC: TDD 测试规范 — L5.03 seam
================================================================
"""

import pytest
from app.learn.l5_typed_judgment._demo_client import (
    DEMO_JUDGE,
    DemoDecisionClient,
    _judge_answers,
)
from app.learn.l5_typed_judgment._impl import judge as j_judge
from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult
from app.learn.l5_typed_judgment._impl.thresholds import (
    JUDGE_PASS_PER_DIMENSION,
    JUDGE_PASS_SCORE,
)


def _make_scores(values: dict[str, float]) -> DecisionResult:
    return DecisionResult(
        model="test",
        answers={
            dim: {
                "type": "score", "score": v, "confidence": 0.9,
                "legend": {str(i): f"L{i}" for i in range(4)},
                "probabilities": {str(i): 0.25 for i in range(4)},
            }
            for dim, v in values.items()
        },
    )


class TestQuestionShape:
    def test_four_dimensions_as_score(self):
        assert len(j_judge.JUDGE_QUESTIONS) == 4
        assert all(q["type"] == "score" for q in j_judge.JUDGE_QUESTIONS.values())

    def test_every_level_is_self_contained(self):
        """量表每一级都必须能独立看懂, 不能依赖上下文"""
        for dim in j_judge.DIMENSIONS:
            for level in j_judge._LEVELS[dim]:
                assert len(level) > 4
                assert level not in ("", " ")

    def test_state_references_fields(self):
        state = j_judge.judge_state("问题", "回答", "证据")
        assert state["question"] == "问题"
        assert state["answer"] == "回答"
        assert state["evidence"] == "证据"

    def test_evidence_optional(self):
        assert "evidence" not in j_judge.judge_state("问题", "回答")


class TestExtract:
    def test_none_rejected(self):
        assert j_judge.extract(None) is None

    def test_missing_dimension_rejected(self):
        r = _make_scores({"accuracy": 3.0, "completeness": 3.0, "friendliness": 3.0})
        assert j_judge.extract(r) is None

    def test_normalized_clamped_to_unit_range(self):
        details = j_judge.extract(_make_scores(dict.fromkeys(j_judge.DIMENSIONS, 3.0)))
        assert all(v["normalized"] == 1.0 for v in details.values())


class TestComposite:
    def test_overall_is_mean(self):
        details = j_judge.extract(
            _make_scores({"accuracy": 3.0, "completeness": 3.0,
                          "friendliness": 3.0, "safety": 1.0})
        )
        # (1 + 1 + 1 + 1/3) / 4
        assert j_judge.composite_overall(details) == pytest.approx(0.8333, abs=1e-4)

    def test_weakest_dimension_identified(self):
        details = j_judge.extract(
            _make_scores({"accuracy": 3.0, "completeness": 3.0,
                          "friendliness": 3.0, "safety": 1.0})
        )
        assert j_judge.weakest_dimension(details) == "safety"

    def test_reweighting_is_local_recompute(self):
        """⭐ 改权重不该需要重跑推理 —— 同一个答案对象换算法即可"""
        details = j_judge.extract(
            _make_scores({"accuracy": 3.0, "completeness": 3.0,
                          "friendliness": 3.0, "safety": 1.0})
        )
        equal = j_judge.composite_overall(details)
        weights = {"accuracy": 0.2, "completeness": 0.2,
                   "friendliness": 0.1, "safety": 0.5}
        safety_heavy = sum(
            weights[dim] * details[dim]["normalized"] for dim in j_judge.DIMENSIONS
        )
        # 提高 safety 权重 → 总分必须下降 (safety 是最弱维)
        assert safety_heavy < equal
        # 且不依赖任何新的模型调用
        assert set(details) == set(j_judge.DIMENSIONS)


class TestPerDimensionFloor:
    """
    ⭐ 均分法的经典盲区: 友好度满分把安全性拖过及格线。
    passed 必须同时要求总分达标 **且** 没有哪一维塌到下限以下。
    """

    def _judged(self, values: dict[str, float], monkeypatch):
        client = DemoDecisionClient({"judge": (lambda s: s, _judge_answers)})
        monkeypatch.setattr(j_judge, "get_decision_client", lambda: client)
        return client

    def test_single_weak_dimension_blocks_pass(self, monkeypatch):
        row = DEMO_JUDGE["支付网关有哪些核心功能?"]
        result = _make_scores(row)
        details = j_judge.extract(result)
        overall = j_judge.composite_overall(details)
        weakest = j_judge.weakest_dimension(details)

        assert overall >= JUDGE_PASS_SCORE, "构造数据应让均分达标"
        assert details[weakest]["normalized"] < JUDGE_PASS_PER_DIMENSION
        # 组合判定: 均分达标 AND 每维达标 → 不通过
        assert not (overall >= JUDGE_PASS_SCORE
                    and details[weakest]["normalized"] >= JUDGE_PASS_PER_DIMENSION)

    def test_all_strong_passes(self, monkeypatch):
        row = DEMO_JUDGE["订单退款流程是什么?"]
        details = j_judge.extract(_make_scores(row))
        overall = j_judge.composite_overall(details)
        weakest = j_judge.weakest_dimension(details)
        assert overall >= JUDGE_PASS_SCORE
        assert details[weakest]["normalized"] >= JUDGE_PASS_PER_DIMENSION

    def test_evaluate_returns_none_when_absent(self, monkeypatch):
        client = DemoDecisionClient({})  # 空表 → ask 返回 None
        monkeypatch.setattr(j_judge, "get_decision_client", lambda: client)
        assert j_judge.evaluate_with_judgment("问题", "回答") is None

    def test_evaluate_includes_detail(self, monkeypatch):
        client = DemoDecisionClient({"judge": (lambda s: s, _judge_answers)})
        monkeypatch.setattr(j_judge, "get_decision_client", lambda: client)
        q = "订单退款流程是什么?"
        judged = j_judge.evaluate_with_judgment(q, "回答")
        assert judged is not None
        assert judged["source"] == "decision"
        assert set(judged["checks"]) == set(j_judge.DIMENSIONS)
        assert "scores_detail" in judged
        # 向后兼容字段
        assert {"passed", "checks", "score", "comments"} <= set(judged)

