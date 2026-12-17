"""
================================================================
测试: L3 机理规则（mechanism.yaml）纯函数解析 / 求值器（S3）
================================================================
覆盖:
  · 出厂 `packs/equipment_ops/mechanism.yaml` 解析通过、引用完整；
  · 阈值判定边界（`>` 严格大于、等号不触发）与输入路径解析
    （精确键 / 嵌套下钻 / 属性短名回退）；
  · 受控表达式（不是 Python eval）：白名单函数、`^` = 幂、series 下标、
    负下标；属性访问 / lambda / 推导式 / 未知函数 / 字符串 / 除零 /
    sqrt(-1) / 非有限数一律拒绝；
  · 缺失输入与类型错误显式抛出（不当作 0 / False）；
  · 解析期字段级校验：未知字段、缺必填、重复 id、引用完整性、
    非法表达式在解析期被拒（MechanismError.field_errors）；
  · 故障树匹配（空查询返回 []，命中按关键词数排序，未知 id 显式报错）；
  · `evaluate_all` 逐条记错误不中断。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
MECH_PATH = REPO_ROOT / "packs" / "equipment_ops" / "mechanism.yaml"


def _m():
    from app.knowledge import mechanism

    return mechanism


def _doc():
    from app.knowledge.mechanism import load_mechanism_file

    return load_mechanism_file(MECH_PATH)


def _minimal_yaml(body: str) -> str:
    return "version: 1\n" + body


# ============================================================
# 1. 出厂文件解析
# ============================================================


def test_shipped_mechanism_file_parses() -> None:
    doc = _doc()
    ids = {m.id for m in doc.mechanisms}
    assert {"temp_high", "vibration_high", "pressure_high", "vibration_rms", "temp_rise_30min"} <= ids
    tree_ids = {t.id for t in doc.fault_trees}
    assert {"bearing_overheat", "impeller_unbalance", "heat_exchanger_fouling", "seal_leakage"} <= tree_ids


def test_load_missing_file_raises() -> None:
    from app.knowledge.mechanism import MechanismError, load_mechanism_file

    with pytest.raises(MechanismError) as ei:
        load_mechanism_file(MECH_PATH.parent / "no_such_mechanism.yaml")
    assert any("不存在" in m for _, m in ei.value.errors)


# ============================================================
# 2. 阈值判定
# ============================================================


def test_threshold_boundary_is_strict_greater() -> None:
    doc = _doc()
    at = _m().evaluate_mechanism(doc, "temp_high", {"temperature_c": 180})
    assert at.triggered is False, "阈值 180 是 `>` ⇒ 等号不触发（边界必须精确）"
    over = _m().evaluate_mechanism(doc, "temp_high", {"temperature_c": 180.01})
    assert over.triggered is True
    assert over.threshold == 180
    assert over.evidence == "EQ-SOP-001 §1.2"
    assert over.severity == "stop"


def test_threshold_input_path_resolution() -> None:
    """输入路径支持：精确键 / 嵌套下钻 / 属性短名回退（三种都同口径）。"""
    doc = _doc()
    ev = _m().evaluate_mechanism

    exact = ev(doc, "vibration_high", {"equipment.vibration_mm_s": 8.4})
    nested = ev(doc, "vibration_high", {"equipment": {"vibration_mm_s": 8.4}})
    bare = ev(doc, "vibration_high", {"vibration_mm_s": 8.4})
    assert exact.triggered and nested.triggered and bare.triggered
    assert exact.value == nested.value == bare.value == 8.4

    safe = ev(doc, "vibration_high", {"vibration_mm_s": 7.1})
    assert safe.triggered is False


def test_threshold_missing_input_raises_not_zero() -> None:
    doc = _doc()
    from app.knowledge.mechanism import MissingInputError

    with pytest.raises(MissingInputError) as ei:
        _m().evaluate_mechanism(doc, "pressure_high", {})
    assert ei.value.mechanism_id == "pressure_high"
    assert "pressure_mpa" in ei.value.input_name


def test_threshold_input_type_error_raises() -> None:
    doc = _doc()
    from app.knowledge.mechanism import InputTypeError

    with pytest.raises(InputTypeError):
        _m().evaluate_mechanism(doc, "temp_high", {"temperature_c": True})
    with pytest.raises(InputTypeError):
        _m().evaluate_mechanism(doc, "temp_high", {"temperature_c": "190"})
    with pytest.raises(InputTypeError):
        _m().evaluate_mechanism(doc, "temp_high", {"temperature_c": [190]})


def test_unknown_mechanism_raises() -> None:
    doc = _doc()
    from app.knowledge.mechanism import UnknownMechanismError

    with pytest.raises(UnknownMechanismError):
        _m().evaluate_mechanism(doc, "ghost_mechanism", {})


# ============================================================
# 3. 公式求值
# ============================================================


def test_formula_vibration_rms() -> None:
    doc = _doc()
    res = _m().evaluate_mechanism(doc, "vibration_rms", {"x": [7.0, 8.4]})
    assert res.kind == "formula"
    assert res.triggered is True
    expected = ((7.0**2 + 8.4**2) / 2) ** 0.5
    assert res.value == pytest.approx(expected, rel=1e-9)
    refs = {t.mechanism_ref for t in res.triggered_thresholds}
    assert "vibration_high" in refs
    # 4.5 的 warn 阈值也应触发
    assert any(t.threshold == 4.5 and t.triggered for t in res.thresholds)


def test_formula_vibration_rms_below_all_thresholds() -> None:
    doc = _doc()
    res = _m().evaluate_mechanism(doc, "vibration_rms", {"x": [2.0, 3.0]})
    assert res.triggered is False
    assert res.triggered_thresholds == ()
    assert res.value == pytest.approx(((4 + 9) / 2) ** 0.5, rel=1e-9)


def test_formula_temp_rise_negative_index() -> None:
    doc = _doc()
    hot = _m().evaluate_mechanism(doc, "temp_rise_30min", {"x": [72, 120, 190]})
    assert hot.value == pytest.approx(118.0)
    assert hot.triggered is True
    assert any(t.evidence == "EQ-CASE-006 案例一" for t in hot.triggered_thresholds)

    calm = _m().evaluate_mechanism(doc, "temp_rise_30min", {"x": [72, 100]})
    assert calm.value == pytest.approx(28.0)
    assert calm.triggered is False


def test_formula_missing_or_bad_input_raises() -> None:
    doc = _doc()
    from app.knowledge.mechanism import InputTypeError, MissingInputError

    with pytest.raises(MissingInputError):
        _m().evaluate_mechanism(doc, "vibration_rms", {})
    with pytest.raises(MissingInputError):
        _m().evaluate_mechanism(doc, "vibration_rms", {"x": []})
    with pytest.raises(InputTypeError):
        _m().evaluate_mechanism(doc, "vibration_rms", {"x": 3.0})
    with pytest.raises(InputTypeError):
        _m().evaluate_mechanism(doc, "vibration_rms", {"x": "123"})
    from app.knowledge.mechanism import ExpressionError

    with pytest.raises(ExpressionError):
        _m().evaluate_mechanism(doc, "vibration_rms", {"x": [1.0, "bad"]})


# ============================================================
# 4. 受控表达式白名单（不是 Python eval）
# ============================================================


def test_controlled_expression_allows_whitelisted_syntax() -> None:
    ev = _m().evaluate_expression
    assert ev("2^3", {}) == pytest.approx(8.0), "`^` 在本受控表达式里表示幂"
    assert ev("sqrt(mean(x^2))", {"x": [3.0, 4.0]}) == pytest.approx((12.5) ** 0.5)
    assert ev("x[-1] - x[0]", {"x": [1, 5]}) == pytest.approx(4.0)
    assert ev("max(x) + min(x)", {"x": [2, 9]}) == pytest.approx(11.0)
    assert ev("round(mean(x), 1)", {"x": [1.0, 2.0]}) == pytest.approx(1.5)
    assert ev("len(x) * 2", {"x": [1, 2, 3]}) == pytest.approx(6.0)
    assert ev("abs(-3) + sum([1, 2])", {}) == pytest.approx(6.0)


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('echo hi')",
        "x.__class__",
        "(lambda: 1)()",
        "[i for i in x]",
        "evil(1)",
        "'abc'",
        "x[0] if x else 0",
        "x and y",
        "open('a')",
        "x[1+1]",
    ],
)
def test_controlled_expression_rejects_non_whitelisted(expr: str) -> None:
    from app.knowledge.mechanism import ExpressionError

    with pytest.raises(ExpressionError):
        _m().evaluate_expression(expr, {"x": [1.0, 2.0], "y": 1.0})


@pytest.mark.parametrize(
    "expr, env",
    [
        ("1 / 0", {}),
        ("1 // 0", {}),
        ("1 % 0", {}),
        ("sqrt(-1)", {}),
        ("x[5]", {"x": [1.0, 2.0]}),
        ("x[-3]", {"x": [1.0, 2.0]}),
        ("1e308 * 10", {}),
        ("(-2)^0.5", {}),
        ("sqrt(x)", {"x": [1.0, -4.0]}),
        ("x - y", {"x": [1.0, 2.0], "y": [1.0]}),
        ("x", {"x": [1.0, 2.0]}),
    ],
)
def test_controlled_expression_eval_errors_raise(expr: str, env: dict) -> None:
    from app.knowledge.mechanism import ExpressionError

    with pytest.raises(ExpressionError):
        _m().evaluate_expression(expr, env)


def test_expression_too_long_or_too_many_nodes_is_rejected() -> None:
    from app.knowledge.mechanism import ExpressionError, MAX_EXPR_LEN

    with pytest.raises(ExpressionError):
        _m().evaluate_expression("1+" * (MAX_EXPR_LEN) + "1", {})
    with pytest.raises(ExpressionError):
        _m().evaluate_expression("+".join(["1"] * 60), {})


# ============================================================
# 5. 解析期字段级校验（拒绝加载，不降级）
# ============================================================


def _threshold_block(extra: str = "", replace: tuple[str, str] | None = None) -> str:
    block = f"""mechanisms:
  - id: t1
    label: 温度阈值
    kind: threshold
    severity: stop
    input: equipment.temperature_c
    op: ">"
    value: 180
    unit: ℃
    message: 温度超过 180℃ 停机
    evidence: "EQ-SOP-001 §1.2"
{extra}"""
    if replace:
        block = block.replace(replace[0], replace[1], 1)
    return block


def test_parse_rejects_unknown_field() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    text = _minimal_yaml(_threshold_block(extra="    surprise: 1\n"))
    with pytest.raises(MechanismError) as ei:
        parse_mechanism_yaml(text)
    assert any("未知字段" in m for _, m in ei.value.errors), ei.value.errors


def test_parse_rejects_missing_required_field() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    text = _minimal_yaml(_threshold_block(replace=('    op: ">"\n', "")))
    with pytest.raises(MechanismError) as ei:
        parse_mechanism_yaml(text)
    assert any("op" in p for p, _ in ei.value.errors), ei.value.errors


def test_parse_rejects_bad_version_and_bad_op_and_bad_severity() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    bad_texts = [
        "version: 2\n" + _threshold_block(),
        _minimal_yaml(_threshold_block(replace=('    op: ">"', '    op: "=>"'))),
        _minimal_yaml(_threshold_block(replace=("    severity: stop", "    severity: fatal"))),
    ]
    for text in bad_texts:
        with pytest.raises(MechanismError):
            parse_mechanism_yaml(text)


def test_parse_rejects_duplicate_ids() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    one = _threshold_block()
    dup = one.replace("  - id: t1", "  - id: t1", 1)
    text = "version: 1\n" + dup + "\n" + dup.split("\n", 1)[1]
    with pytest.raises(MechanismError) as ei:
        parse_mechanism_yaml(text)
    assert any("重复" in m for _, m in ei.value.errors), ei.value.errors


def test_parse_rejects_invalid_expression() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    text = _minimal_yaml(
        """mechanisms:
  - id: f1
    label: 公式
    kind: formula
    inputs:
      - name: x
        type: series
    expr: "__import__('os').system('id')"
    outputs:
      rms: mm/s
    evidence: "EQ-SOP-001 §2.1"
"""
    )
    with pytest.raises(MechanismError) as ei:
        parse_mechanism_yaml(text)
    assert any(".expr" in p for p, _ in ei.value.errors), ei.value.errors


def test_parse_rejects_unknown_mechanism_ref_and_related_ref() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    text = _minimal_yaml(
        """mechanisms:
  - id: f1
    kind: formula
    inputs:
      - name: x
        type: series
    expr: mean(x)
    outputs:
      rms: mm/s
    thresholds:
      - op: ">"
        value: 7.1
        mechanism_ref: ghost
        evidence: "E1"
    evidence: "E1"
fault_trees:
  - id: tree1
    label: 树
    symptom: 症状
    keywords: [症状]
    related_mechanisms: [ghost2]
    evidence_required: ["E1"]
    causes:
      - name: 原因
"""
    )
    with pytest.raises(MechanismError) as ei:
        parse_mechanism_yaml(text)
    msgs = " ".join(m for _, m in ei.value.errors)
    assert "ghost" in msgs and "ghost2" in msgs, ei.value.errors
    # 字段级错误结构化输出（API 可原样回给用户）
    payload = ei.value.field_errors
    assert payload and {"field", "message"} <= set(payload[0])


def test_parse_rejects_formula_threshold_self_ref() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    text = _minimal_yaml(
        """mechanisms:
  - id: f1
    kind: formula
    inputs:
      - name: x
        type: series
    expr: mean(x)
    outputs:
      rms: mm/s
    thresholds:
      - op: ">"
        value: 1
        mechanism_ref: f1
        evidence: "E1"
    evidence: "E1"
"""
    )
    with pytest.raises(MechanismError) as ei:
        parse_mechanism_yaml(text)
    assert any("自身" in m for _, m in ei.value.errors), ei.value.errors


def test_parse_rejects_empty_text_and_non_mapping() -> None:
    from app.knowledge.mechanism import MechanismError, parse_mechanism_yaml

    for text in ("", "   ", "- a\n- b\n"):
        with pytest.raises(MechanismError):
            parse_mechanism_yaml(text)


# ============================================================
# 6. evaluate_all 逐条记错不中断
# ============================================================


def test_evaluate_all_records_errors_per_mechanism() -> None:
    doc = _doc()
    report = _m().evaluate_all(doc, {"temperature_c": 191.85, "x": [7.0, 8.4]})
    by_id = {r.mechanism_id: r for r in report.results}
    assert by_id["temp_high"].triggered is True
    assert by_id["vibration_rms"].triggered is True
    # vibration_high / pressure_high / temp_rise_30min 缺输入 ⇒ 记 errors，不抛
    err_ids = {e["mechanism_id"] for e in report.errors}
    assert {"vibration_high", "pressure_high"} <= err_ids
    assert "temp_high" in report.to_dict()["triggered"]
    # 缺输入不能被当作"未触发"混进 results
    assert "vibration_high" not in by_id


# ============================================================
# 7. 故障树匹配
# ============================================================


def test_match_fault_trees_by_symptom_and_keywords() -> None:
    doc = _doc()
    matches = _m().match_fault_trees(doc, "轴承温度升高，请判断原因")
    assert matches, "轴承温度升高应命中 bearing_overheat"
    assert matches[0].id == "bearing_overheat"
    assert any(c.name == "润滑不良" and c.evidence == "EQ-MAN-003 §3.1" for c in matches[0].causes)
    assert "EQ-SOP-001 §1.2" in matches[0].evidence_required
    assert "shutdown_for_maintenance" in matches[0].actions

    vib = _m().match_fault_trees(doc, "叶轮不平衡导致振动高")
    assert vib and vib[0].id == "impeller_unbalance"

    pressure = _m().match_fault_trees(doc, "换热器压力升高，可能堵塞")
    assert pressure and pressure[0].id == "heat_exchanger_fouling"


def test_match_fault_trees_empty_query_returns_empty() -> None:
    doc = _doc()
    assert _m().match_fault_trees(doc, "") == []
    assert _m().match_fault_trees(doc, "   ") == []
    assert _m().query_fault_trees(doc, "完全无关的问题") == []


def test_fault_tree_query_and_detail() -> None:
    doc = _doc()
    rows = _m().query_fault_trees(doc, "密封泄漏")
    assert rows and rows[0]["id"] == "seal_leakage"
    assert set(rows[0]) >= {"id", "label", "symptom", "causes", "evidence_required", "actions"}

    detail = _m().fault_tree_detail(doc, "bearing_overheat")
    assert detail["id"] == "bearing_overheat"

    from app.knowledge.mechanism import UnknownFaultTreeError

    with pytest.raises(UnknownFaultTreeError):
        _m().fault_tree_detail(doc, "ghost_tree")
