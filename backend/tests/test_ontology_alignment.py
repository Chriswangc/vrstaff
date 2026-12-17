"""
================================================================
测试: L2 对齐映射闸门、置信度折减与值换算（S2）
================================================================
覆盖:
  · `equivalent` 闸门：confidence >= 0.95 且 review == approved；
  · 0.92 相似度 ⇒ 置信度 0.92 × 0.8 = 0.736，类型不得自动等价，review = pending；
  · 转换映射（K - 273.15）：465 K → 191.85℃（> 180℃ 阈值）；
  · 未复核/低置信度/被驳回的解析标记与提示语；
  · 已批准等价映射原样透传且无警告。
"""

from __future__ import annotations

import pytest


# ============================================================
# 闸门
# ============================================================


def test_gate_requires_high_confidence_and_approval_for_equivalent() -> None:
    from app.ontology.alignment import gate_errors

    assert (
        gate_errors(
            alignment_type="equivalent", confidence=0.95, review="approved", source="人工声明"
        )
        == []
    )
    low = gate_errors(
        alignment_type="equivalent", confidence=0.92, review="approved", source="人工声明"
    )
    assert low and any("0.95" in msg for msg in low)

    pending = gate_errors(
        alignment_type="equivalent", confidence=0.99, review="pending", source="人工声明"
    )
    assert pending and any("approved" in msg for msg in pending)


def test_gate_requires_condition_source_and_valid_fields() -> None:
    from app.ontology.alignment import gate_errors

    no_condition = gate_errors(
        alignment_type="conversion", confidence=0.7, review="pending", source="AO", condition=""
    )
    assert any("condition" in msg for msg in no_condition)

    no_source = gate_errors(
        alignment_type="alias", confidence=0.7, review="pending", source=" ", condition="x"
    )
    assert any("source" in msg for msg in no_source)

    bad_type = gate_errors(
        alignment_type="magic", confidence=0.7, review="pending", source="x", condition="c"
    )
    assert any("type" in msg for msg in bad_type)

    out_of_range = gate_errors(
        alignment_type="alias", confidence=1.2, review="pending", source="x", condition="c"
    )
    assert any("confidence" in msg for msg in out_of_range)


# ============================================================
# 置信度折减 & 自动候选
# ============================================================


def test_similarity_092_discounts_to_0736() -> None:
    from app.ontology.alignment import discounted_confidence

    assert discounted_confidence(0.92) == pytest.approx(0.736)
    assert discounted_confidence(0.95) == pytest.approx(0.76)
    assert discounted_confidence(1.0) == pytest.approx(0.8)


def test_discounted_confidence_rejects_out_of_range() -> None:
    from app.ontology.alignment import discounted_confidence

    with pytest.raises(ValueError):
        discounted_confidence(-0.1)
    with pytest.raises(ValueError):
        discounted_confidence(1.5)
    with pytest.raises(ValueError):
        discounted_confidence(True)  # type: ignore[arg-type]


def test_propose_alignment_never_equivalent_and_pending() -> None:
    from app.ontology.alignment import propose_alignment

    candidate = propose_alignment(
        alignment_id="ao_term_a",
        from_ref="ao.term:t1",
        to_ref="equipment.temperature_c",
        similarity=0.92,
        kind="conversion",
        condition="K - 273.15",
    )
    assert candidate["confidence"] == pytest.approx(0.736)
    assert candidate["review"] == "pending"
    assert candidate["type"] == "conversion"
    assert candidate["type"] != "equivalent"

    with pytest.raises(ValueError):
        propose_alignment(
            alignment_id="x",
            from_ref="a",
            to_ref="b",
            similarity=0.99,
            kind="equivalent",
            condition="x",
        )
    with pytest.raises(ValueError):
        propose_alignment(
            alignment_id="x",
            from_ref="a",
            to_ref="b",
            similarity=0.9,
            kind="alias",
            condition="",
        )


# ============================================================
# 解析
# ============================================================


def test_resolve_conversion_kelvin_to_celsius_flagged() -> None:
    from app.ontology.alignment import resolve_alignment, warning_text

    spec = {
        "id": "temp_unit_scada_to_ops",
        "type": "conversion",
        "condition": "K - 273.15",
        "confidence": 0.736,
        "review": "pending",
        "source": "AO 初稿 + 人工复核",
    }
    res = resolve_alignment(spec, 465.0)
    assert res.value == pytest.approx(191.85)
    assert res.is_equivalent is False
    assert res.effective_type == "conversion"
    assert res.pending_review is True
    assert res.low_confidence is True
    assert res.unverified is True
    assert res.usable is True
    assert "0.736" in res.note

    warning = warning_text(res)
    assert "temp_unit_scada_to_ops" in warning
    assert "不是已批准的等价映射" in warning
    assert "人工复核" in warning


def test_resolve_low_confidence_never_equivalent() -> None:
    """即使声明成 equivalent，只要闸门不满足也绝不画等号（运行时降级）。"""
    from app.ontology.alignment import resolve_alignment

    spec = {
        "id": "sneaky",
        "type": "equivalent",
        "condition": "x",
        "confidence": 0.92,
        "review": "approved",
        "source": "人工声明",
    }
    res = resolve_alignment(spec, 465.0)
    assert res.is_equivalent is False
    assert res.effective_type == "unverified"
    assert res.unverified is True
    assert res.value == 465.0  # 不是已批准等价，不得按等价直接透传宣称等价


def test_resolve_approved_equivalent_passes_through() -> None:
    from app.ontology.alignment import resolve_alignment, warning_text

    spec = {
        "id": "asset_no_direct",
        "type": "equivalent",
        "condition": "主键直连，同源同口径",
        "confidence": 0.99,
        "review": "approved",
        "source": "人工声明",
    }
    res = resolve_alignment(spec, "EQ-0001")
    assert res.is_equivalent is True
    assert res.effective_type == "equivalent"
    assert res.pending_review is False
    assert res.low_confidence is False
    assert res.unverified is False
    assert res.value == "EQ-0001"
    assert warning_text(res) == ""


def test_resolve_rejected_alignment_is_unusable() -> None:
    from app.ontology.alignment import resolve_alignment

    spec = {
        "id": "rejected_al",
        "type": "alias",
        "condition": "M-1001 ↔ EQ-0001",
        "confidence": 0.736,
        "review": "rejected",
        "source": "人工复核",
    }
    res = resolve_alignment(spec, "M-1001")
    assert res.usable is False
    assert res.unverified is True
    assert "驳回" in res.note


def test_resolve_linear_conversion_patterns() -> None:
    from app.ontology.alignment import resolve_alignment

    base = {
        "id": "calc",
        "type": "conversion",
        "confidence": 0.8,
        "review": "pending",
        "source": "x",
    }
    res_plus = resolve_alignment({**base, "condition": "x + 10"}, 5.0)
    assert res_plus.value == pytest.approx(15.0)
    res_mul_add = resolve_alignment({**base, "condition": "x * 1.8 + 32"}, 100.0)
    assert res_mul_add.value == pytest.approx(212.0)
    res_unparseable = resolve_alignment({**base, "condition": "查表换算"}, 5.0)
    assert res_unparseable.value == 5.0
    assert "无法解析" in res_unparseable.note


def test_resolve_alias_and_aggregate_do_not_transform_values() -> None:
    from app.ontology.alignment import resolve_alignment

    alias = resolve_alignment(
        {
            "id": "device_key_eam_vs_wo",
            "type": "alias",
            "condition": "通过 eam.device_key_map 将 M-* 解析为 EQ-*",
            "confidence": 0.736,
            "review": "pending",
            "source": "AO 初稿 + 人工复核",
        },
        "M-1001",
    )
    assert alias.value == "M-1001"
    assert alias.usable is True
    assert alias.unverified is True
    assert "别名解析条件" in alias.note
