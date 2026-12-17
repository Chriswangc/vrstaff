"""
================================================================
测试: L2 规则服务（纯函数零 I/O）—— 约束 / 动作判定 / 状态机（S2）
================================================================
覆盖:
  · 约束触发优先级（stop > block_action > warn；同级按 id）；
  · `check_action`：禁止动作 / 前置约束 / 参数校验 / 状态守卫 / 状态转移；
  · 缺省最严：缺失变量或类型无法比较 ⇒ 按触发处理（fail-closed）；
  · `is_legal_transition` 与 `apply_effects` 的纯函数性质；
  · 高温停机（190℃ 拒绝 set_load、允许 shutdown_for_maintenance）与
    振动/压力阈值、报废设备拦截、报警复位需先确认。
"""

from __future__ import annotations

from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
CONTRACT_PATH = REPO_ROOT / "packs" / "equipment_ops" / "ontology.yaml"


@pytest.fixture(scope="module")
def contract():
    from app.ontology.contract import parse_contract_yaml

    return parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))


def _state(**overrides):
    base = {
        "state": "standby",
        "temperature_c": 60.0,
        "vibration_mm_s": 2.0,
        "pressure_mpa": 0.5,
    }
    base.update(overrides)
    return base


# ============================================================
# check_action：约束与前置
# ============================================================


def test_hot_temperature_denies_set_load(contract) -> None:
    from app.ontology.rules import check_action

    verdict = check_action(
        contract,
        "set_load",
        {"asset_no": "EQ-0001"},
        "EQ-0001",
        _state(state="running", temperature_c=190.0),
    )
    assert verdict.allow is False
    assert verdict.violated == ("over_temp_shutdown",)
    assert any("温度超过 180℃" in r for r in verdict.reasons)
    assert "EQ-SOP-001 §1.2" in verdict.evidence
    assert "shutdown_for_maintenance" in verdict.required_actions


def test_safe_set_load_is_allowed(contract) -> None:
    from app.ontology.rules import check_action

    verdict = check_action(
        contract, "set_load", {"asset_no": "EQ-0001"}, "EQ-0001", _state(state="standby")
    )
    assert verdict.allow is True, verdict.reasons
    assert verdict.violated == ()
    assert verdict.reasons == ()


def test_continue_run_hot_temperature_denied(contract) -> None:
    from app.ontology.rules import check_action

    verdict = check_action(
        contract, "continue_run", {"asset_no": "EQ-0001"}, "EQ-0001", _state(temperature_c=190.0)
    )
    assert verdict.allow is False
    assert "over_temp_shutdown" in verdict.violated


def test_shutdown_for_maintenance_is_allowed_when_over_temp(contract) -> None:
    """流程 A：高温时约束要求停机检修 ⇒ shutdown 必须放行。"""
    from app.ontology.rules import check_action

    verdict = check_action(
        contract,
        "shutdown_for_maintenance",
        {"asset_no": "EQ-0001", "reason": "轴承温度 190℃"},
        "EQ-0001",
        _state(state="running", temperature_c=190.0),
    )
    assert verdict.allow is True, verdict.reasons
    assert "over_temp_shutdown" in verdict.triggered
    assert "shutdown_for_maintenance" in verdict.required_actions


def test_create_work_order_not_blocked_by_equipment_over_temp(contract) -> None:
    """create_work_order 属于 work_order 作用域 ⇒ 不受设备约束阻断（新建对象）。"""
    from app.ontology.rules import check_action

    verdict = check_action(
        contract,
        "create_work_order",
        {"asset_no": "EQ-0001", "type": "故障检修"},
        "EQ-0001",
        {},
    )
    assert verdict.allow is True, verdict.reasons


def test_unknown_action_denied(contract) -> None:
    from app.ontology.rules import check_action

    verdict = check_action(contract, "do_magic", {}, "EQ-0001", _state())
    assert verdict.allow is False
    assert any(r.startswith("unknown_action:") for r in verdict.reasons)


def test_invalid_params_denied(contract) -> None:
    from app.ontology.rules import check_action

    missing = check_action(contract, "set_load", {}, "EQ-0001", _state())
    assert missing.allow is False
    assert any("缺少必填参数 asset_no" in r for r in missing.reasons)

    unknown = check_action(
        contract, "set_load", {"asset_no": "EQ-0001", "evil": "x"}, "EQ-0001", _state()
    )
    assert unknown.allow is False
    assert any("未知参数 evil" in r for r in unknown.reasons)

    wrong_type = check_action(
        contract, "set_load", {"asset_no": "EQ-0001", "target_load_pct": "高"}, "EQ-0001", _state()
    )
    assert wrong_type.allow is False
    assert any("target_load_pct" in r and "number" in r for r in wrong_type.reasons)


def test_missing_variable_fails_closed(contract) -> None:
    """缺省最严：状态里没有温度/振动/压力 ⇒ 相关约束按触发处理、拒绝动作。"""
    from app.ontology.rules import check_action

    verdict = check_action(
        contract, "set_load", {"asset_no": "EQ-0001"}, "EQ-0001", {"state": "standby"}
    )
    assert verdict.allow is False
    assert "over_temp_shutdown" in verdict.violated
    assert any("条件无法求值" in r and "缺少变量" in r for r in verdict.reasons)


def test_decommissioned_blocks_operations(contract) -> None:
    from app.ontology.rules import check_action

    values = _state(state="decommissioned")
    set_load = check_action(contract, "set_load", {"asset_no": "EQ-0001"}, "EQ-0001", values)
    assert set_load.allow is False
    assert "decommissioned_no_operation" in set_load.violated

    shutdown = check_action(
        contract,
        "shutdown_for_maintenance",
        {"asset_no": "EQ-0001"},
        "EQ-0001",
        values,
    )
    assert shutdown.allow is False
    assert "decommissioned_no_operation" in shutdown.violated


def test_vibration_and_pressure_thresholds(contract) -> None:
    from app.ontology.rules import check_action

    vib = check_action(
        contract,
        "set_load",
        {"asset_no": "EQ-0010"},
        "EQ-0010",
        _state(vibration_mm_s=8.4),
    )
    assert vib.allow is False
    assert "high_vibration_inspect" in vib.violated
    assert "create_work_order" in vib.required_actions

    press = check_action(
        contract,
        "set_load",
        {"asset_no": "EQ-0007"},
        "EQ-0007",
        _state(pressure_mpa=1.25),
    )
    assert press.allow is False
    assert "over_pressure_inspect" in press.violated


# ============================================================
# 约束优先级
# ============================================================


def test_constraint_priority_order_and_violations(contract) -> None:
    from app.ontology.rules import check_action, evaluate_constraints

    values = _state(state="running", temperature_c=190.0, vibration_mm_s=8.5, pressure_mpa=1.3)
    triggered = evaluate_constraints(contract, "equipment", values)
    assert [t.id for t in triggered] == [
        "over_temp_shutdown",
        "high_vibration_inspect",
        "over_pressure_inspect",
    ]
    severities = [t.severity for t in triggered]
    assert severities == ["stop", "block_action", "block_action"]

    verdict = check_action(
        contract, "set_load", {"asset_no": "EQ-0001"}, "EQ-0001", values
    )
    assert verdict.allow is False
    assert verdict.violated == (
        "over_temp_shutdown",
        "high_vibration_inspect",
        "over_pressure_inspect",
    )


def test_warn_constraint_is_advisory(contract) -> None:
    """warn 级别约束（critical_alarm_ack）只告警、不否决已确认后的复位。"""
    from app.ontology.rules import check_action

    verdict = check_action(
        contract,
        "reset_alarm",
        {"alarm_id": 7},
        "7",
        {"state": "acknowledged", "severity": "critical"},
    )
    assert verdict.allow is True, verdict.reasons
    assert "critical_alarm_ack" in verdict.triggered
    assert any("严重级别报警" in w for w in verdict.warnings)


def test_alarm_reset_requires_acknowledged_state(contract) -> None:
    from app.ontology.rules import check_action

    active = check_action(
        contract,
        "reset_alarm",
        {"alarm_id": 7},
        "7",
        {"state": "active", "severity": "minor"},
    )
    assert active.allow is False
    assert any(r.startswith("state_guard:") for r in active.reasons)
    assert any(r.startswith("illegal_transition:alarm:") for r in active.reasons)

    acked = check_action(
        contract,
        "acknowledge_alarm",
        {"alarm_id": 7},
        "7",
        {"state": "active", "severity": "minor"},
    )
    assert acked.allow is True, acked.reasons


# ============================================================
# 状态机纯函数
# ============================================================


def test_is_legal_transition(contract) -> None:
    from app.ontology.rules import is_legal_transition

    assert is_legal_transition(contract, "equipment", "standby", "running", "set_load") is True
    assert is_legal_transition(contract, "equipment", "running", "running", "set_load") is True
    assert is_legal_transition(contract, "equipment", "maintenance", "running", "set_load") is False
    assert is_legal_transition(contract, "equipment", "decommissioned", "maintenance") is False
    # 非动作转移：via=None 允许看声明存在；指定动作时不匹配空 via
    assert is_legal_transition(contract, "equipment", "running", "fault") is True
    assert is_legal_transition(contract, "equipment", "running", "fault", "set_load") is False
    assert is_legal_transition(contract, "work_order", "open", "done", "close_work_order") is True
    assert is_legal_transition(contract, "alarm", "active", "closed", "reset_alarm") is False
    assert is_legal_transition(contract, "ghost_object", "a", "b") is False


def test_apply_effects_is_pure(contract) -> None:
    from app.ontology.rules import apply_effects

    original = {"state": "standby", "temperature_c": 60.0}
    updated = apply_effects(contract, "set_load", original)
    assert updated == {"state": "running", "temperature_c": 60.0}
    assert original == {"state": "standby", "temperature_c": 60.0}, "apply_effects 不得修改入参"

    assert apply_effects(contract, "reset_alarm", {"state": "acknowledged"}) == {"state": "closed"}
    with pytest.raises(KeyError):
        apply_effects(contract, "ghost_action", {})


def test_rule_engine_facade_matches_functions(contract) -> None:
    from app.ontology.rules import RuleEngine, check_action, evaluate_constraints

    engine = RuleEngine(contract)
    values = _state(state="running", temperature_c=190.0)
    assert engine.check_action("set_load", {"asset_no": "EQ-0001"}, "EQ-0001", values) == check_action(
        contract, "set_load", {"asset_no": "EQ-0001"}, "EQ-0001", values
    )
    assert [t.id for t in engine.evaluate_constraints("equipment", values)] == [
        t.id for t in evaluate_constraints(contract, "equipment", values)
    ]
    assert engine.is_legal_transition("equipment", "standby", "running", "set_load") is True
    assert engine.apply_effects("set_load", {"state": "standby"}) == {"state": "running"}
