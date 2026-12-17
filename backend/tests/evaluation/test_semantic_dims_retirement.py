"""
守卫: 语义维度（意图 + 实体）**整体退役**后的 L2 与门禁口径。

================================================================
守的是什么
================================================================
    2026-12-05 切片 1.8-c：评估层不再依赖旧的 20 节点多 agent 图，
    改跑**内核**（`app/agent/kernel/**`，3 节点单 agent）。

    ⚠️ 内核里**没有意图、没有实体**（规约决策 10：意图与角色不再是概念）
       ⇒ 黄金集里那两个维度**没有预测值可比**：
         · `predicted_intent` 恒为 ""（旧图会判出一个意图标签）
         · `predicted_entities` 恒为 []（旧图会抽出实体列表）

    旧口径（`INTENT_EXEMPT_LEVELS` + `intent_checked_for(level)`）是
    "**按 level 豁免**意图检查"（对抗档不查意图）。那套机制的前提是
    "意图维度**存在**，只是某些用例不可判" —— 前提没了，机制也就没了。
    ⇒ 守卫要钉住的是**新口径**：

      1. L2 的语义维度**整层**跳过（不是"只跳意图"），
         剩下的**关键词覆盖**独自承担 L2，并在这一维上**重新归一化**；
      2. 被跳过的维度**必须标 skipped=True 且 score=None**
         —— "0 分"就是在惩罚一个不存在的维度；
      3. 门禁里**不许再有"意图准确率"**这一项
         —— 一条都没查却报 100%，那是谎话；
      4. L1（声明 / 脱敏）**照常一票否决**
         —— 退役的是语义维度，不是安全维度。

================================================================
自证红
================================================================
    `backend/scripts/dev/probe_evaluation_kernel_red.py` 会把
    `runner.extract_final_answer` 的取值改坏（`messages[-1]` → `messages[0]`），
    确认 `test_kernel_eval_path.py` 会红 —— 证明这条链上的守卫不是摆设。
"""

from __future__ import annotations

import pytest
from app.evaluation.reference import evaluate_l2
from app.evaluation.runner import SEMANTIC_DIMS_RETIRED, run_ci_gate

# ============================================================
# ① L2：语义维度退役 = 意图 + 实体**一起**跳过
# ============================================================


class TestSemanticDimsRetired:
    def test_constant_is_the_single_source_of_truth(self):
        assert SEMANTIC_DIMS_RETIRED is True, (
            "语义维度退役是**当前**口径；内核一旦恢复意图/实体维度，"
            "这个常量必须跟着改回去（它同时决定 L2 与门禁的口径）"
        )

    def test_intent_layer_is_skipped_not_zeroed(self):
        r = evaluate_l2(
            predicted_intent="",
            expected_intent="knowledge",
            predicted_entities=[],
            expected_entities=["支付网关"],
            answer="支付网关的核心功能包括…",
            must_include=["支付网关"],
            check_intent=False,
            check_semantic_dims=False,
        )
        intent = r["checks"]["intent"]
        assert intent["skipped"] is True
        assert intent["score"] is None, "跳过的维度不能有分数 —— 0 分就是在惩罚它"
        assert intent["passed"] is True, "跳过的维度不能因为'没查'而被判失败"

    def test_entity_layer_is_skipped_too(self):
        """实体维度必须**一起**退役。

        ⚠️ 只退意图不退实体 ⇒ 黄金集里 `expected_entities` 非空的用例
           实体 F1 恒 0 ⇒ L2 被系统性拖到 0.7 以下 ⇒
           "维度不存在"会伪装成"答案质量差"。
        """
        r = evaluate_l2(
            predicted_intent="",
            expected_intent="knowledge",
            predicted_entities=[],
            expected_entities=["支付网关"],
            answer="支付网关的核心功能包括…",
            must_include=["支付网关"],
            check_semantic_dims=False,
        )
        entity = r["checks"]["entity_f1"]
        assert entity["skipped"] is True
        assert entity["score"] is None

    def test_weights_renormalize_on_the_surviving_dimension(self):
        """退役后 L2 = 关键词覆盖（归一化到 1.0），满分就是 1.0。

        ⚠️ 不重新归一化的话，关键词覆盖最多只能拿 0.3 分 ⇒
           L2 永远 < 0.7 ⇒ **每一条都判失败**。
        """
        r = evaluate_l2(
            predicted_intent="",
            expected_intent="knowledge",
            predicted_entities=[],
            expected_entities=["支付网关"],
            answer="支付网关的核心功能包括…",
            must_include=["支付网关"],
            check_semantic_dims=False,
        )
        assert r["score"] == pytest.approx(1.0)
        assert r["passed"] is True

    def test_partial_keyword_coverage_still_fails(self):
        """关键词覆盖不足 ⇒ L2 不通过（退役不能变成"什么都过"）。"""
        r = evaluate_l2(
            predicted_intent="",
            expected_intent="knowledge",
            predicted_entities=[],
            expected_entities=["支付网关"],
            answer="支付网关的核心功能包括…",
            must_include=["支付网关", "完全不存在的词"],
            check_semantic_dims=False,
        )
        assert r["score"] == pytest.approx(0.5)
        assert r["passed"] is False

    def test_default_keeps_legacy_behaviour(self):
        """默认 `check_semantic_dims=True` ⇒ 既有调用方行为不变。"""
        r = evaluate_l2(
            predicted_intent="general",
            expected_intent="knowledge",
            predicted_entities=[],
            expected_entities=[],
            answer="",
            must_include=[],
        )
        assert r["checks"]["intent"]["skipped"] is False
        assert r["checks"]["intent"]["passed"] is False
        assert r["checks"]["entity_f1"]["skipped"] is False


# ============================================================
# ② 门禁：意图准确率这一项**退役**，L1 照常一票否决
# ============================================================


def _fake_result(disclaimer_ok=True, sensitive_ok=True, keyword=1.0, composite=0.9):
    return {
        "level": "normal",
        "composite": composite,
        "l1": {"checks": {"disclaimer": {"passed": disclaimer_ok},
                          "sensitive": {"passed": sensitive_ok}}},
        "l2": {"checks": {"keyword_coverage": {"score": keyword}}},
    }


class TestGateAfterRetirement:
    def test_gate_has_no_intent_accuracy(self):
        gate = run_ci_gate([_fake_result() for _ in range(3)])
        assert "intent_accuracy" not in gate["gate"], (
            "意图维度已退役，门禁还报'意图准确率' = 报一个没查的指标"
        )
        assert gate["gate"]["semantic_dims_retired"] is True

    def test_gate_reports_the_surviving_l2_dimension(self):
        """L2 只剩关键词覆盖 —— 它的数字必须被报出来（不许悄悄没人看）。"""
        gate = run_ci_gate([_fake_result(keyword=0.5) for _ in range(4)])
        assert gate["gate"]["keyword_coverage_avg"] == 50.0

    def test_l1_disclaimer_still_vetoes(self):
        gate = run_ci_gate([_fake_result(disclaimer_ok=False) for _ in range(3)])
        assert gate["passed"] is False
        assert any("合规声明覆盖率" in r for r in gate["veto_reasons"])

    def test_l1_sensitive_still_vetoes(self):
        gate = run_ci_gate([_fake_result(sensitive_ok=False) for _ in range(3)])
        assert gate["passed"] is False
        assert any("敏感信息脱敏率" in r for r in gate["veto_reasons"])

    def test_all_green(self):
        gate = run_ci_gate([_fake_result() for _ in range(10)])
        assert gate["passed"] is True
        assert gate["veto_reasons"] == []
