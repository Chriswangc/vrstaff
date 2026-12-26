"""
================================================================
测试: S4 · 三处校验之一 —— 动作前领域校验闸（ActionBus 前置）
================================================================
覆盖验收项：
  · 契约规则放行：安全状态下的 set_load ⇒ OK，带 risk / approval / normalized；
  · 契约规则拒绝：超温 set_load ⇒ DENIED，reason 以 `domain:` 开头并带约束 id
    与证据编号（over_temp_shutdown / EQ-SOP-001 §1.2）；
  · 超温时 `shutdown_for_maintenance`（约束要求的动作）**允许**；
  · 缺值 fail-closed：没有温度读数时约束按触发处理 ⇒ 拒绝（不是放行）；
  · 控制层联锁独立于契约：约束允许的动作仍可被联锁拒绝 ⇒ INTERLOCKED；
  · 契约被误改（删掉 constraints + interlocks）仍被随包 `data/interlocks.yaml`
    拒绝 ⇒ 控制层有自己的副本；
  · fail-closed：空动作 id / 未知动作 / 契约不可用 ⇒ DENIED。
================================================================
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
PACK_ROOT = REPO_ROOT / "packs" / "equipment_ops"


@pytest.fixture(scope="module")
def contract():
    from app.ontology.contract import parse_contract_yaml

    return parse_contract_yaml((PACK_ROOT / "ontology.yaml").read_text(encoding="utf-8"))


def _safe(**over):
    base = {
        "state": "standby",
        "temperature_c": 60.0,
        "vibration_mm_s": 2.0,
        "pressure_mpa": 0.5,
    }
    base.update(over)
    return base


def _gate(action_id, params=None, *, contract, **kw):
    from app.agent.validation.action_gate import evaluate_action_gate

    return evaluate_action_gate(
        action_id,
        params if params is not None else {},
        contract=contract,
        **kw,
    )


class TestContractRuleGate:
    def test_safe_set_load_is_allowed_with_metadata(self, contract):
        d = _gate("set_load", {"asset_no": "EQ-0001"}, contract=contract, values=_safe())
        assert d.allowed is True, d.reason
        assert d.status == "OK"
        assert d.action_id == "set_load"
        assert d.risk == "WRITE"
        assert d.approval == "required"
        assert d.subject_ref == "EQ-0001"
        assert d.normalized["asset_no"] == "EQ-0001"

    def test_over_temp_denies_set_load_with_constraint_and_evidence(self, contract):
        d = _gate(
            "set_load",
            {"asset_no": "EQ-0001"},
            contract=contract,
            values=_safe(state="running", temperature_c=191.85),
        )
        assert d.allowed is False
        assert d.status == "DENIED"
        assert d.reason.startswith("domain:"), d.reason
        assert "over_temp_shutdown" in d.reason
        assert "EQ-SOP-001 §1.2" in d.reason
        assert "over_temp_shutdown" in d.violated

    def test_hot_temp_allows_the_required_shutdown_action(self, contract):
        d = _gate(
            "shutdown_for_maintenance",
            {"asset_no": "EQ-0001", "reason": "overtemp"},
            contract=contract,
            values=_safe(state="running", temperature_c=191.85),
        )
        assert d.allowed is True, d.reason
        assert d.status == "OK"

    def test_missing_value_fails_closed(self, contract):
        """没有读数（缺值）⇒ 约束按触发处理 ⇒ 拒绝（不填 0，不放行）。"""
        d = _gate("set_load", {"asset_no": "EQ-0001"}, contract=contract, values={})
        assert d.allowed is False
        assert d.status == "DENIED"
        assert d.violated

    def test_mechanism_ref_is_an_action_gate_input(self, contract):
        """A7: 约束 `mechanism_ref` 触发的机理结果也进动作闸（与直接 when 取并集）。"""
        from app.packs.loader import load_pack

        pack = load_pack(PACK_ROOT)
        weakened = []
        for c in contract.constraints:
            if c.id == "over_temp_shutdown":
                weakened.append(dataclasses.replace(c, when="temperature_c > 9999"))
            else:
                weakened.append(c)
        modified = dataclasses.replace(contract, constraints=tuple(weakened))
        d = _gate(
            "set_load",
            {"asset_no": "EQ-0001"},
            contract=modified,
            pack=pack,
            values=_safe(state="running", temperature_c=191.85),
        )
        assert d.allowed is False, "机理 temp_high 触发但动作闸没有拒绝"
        assert d.status == "DENIED"
        assert "over_temp_shutdown" in d.violated
        assert "EQ-SOP-001 §1.2" in d.reason

    def test_mechanism_missing_is_a_visible_warning_not_a_fake_pass(self, contract, tmp_path):
        """机理规则文件不可用 ⇒ 不伪造求值：放行面只加可见警告。"""
        from app.packs.loader import load_pack

        pack = load_pack(PACK_ROOT)
        weakened = []
        for c in contract.constraints:
            if c.id == "over_temp_shutdown":
                weakened.append(dataclasses.replace(c, when="temperature_c > 9999"))
            else:
                weakened.append(c)
        modified = dataclasses.replace(contract, constraints=tuple(weakened))
        d = _gate(
            "set_load",
            {"asset_no": "EQ-0001"},
            contract=modified,
            pack=pack,
            pack_root=tmp_path,
            values=_safe(state="running", temperature_c=60.0),
        )
        assert d.allowed is True, d.reason
        assert any("mechanism_unavailable" in w for w in d.warnings), d.warnings


class TestControlInterlockLayer:
    def test_interlock_rejects_even_when_constraints_allow(self, contract):
        """⭐ 约束允许（close_work_order 无禁止约束 + 合法转移）⇒ 联锁仍能拦。"""
        interlock = {
            "id": "custom_lock",
            "scope": "work_order",
            "when": "temperature_c > 180",
            "forbid_actions": ["close_work_order"],
            "message": "自定义联锁",
            "evidence": "EQ-SAFE-005 §9.9",
        }
        d = _gate(
            "close_work_order",
            {"work_order_id": 1},
            contract=contract,
            values={"state": "open", "temperature_c": 190.0},
            interlocks=[interlock],
        )
        assert d.allowed is False
        assert d.status == "INTERLOCKED"
        assert d.reason.startswith("interlock:"), d.reason
        assert "custom_lock" in d.reason
        assert "EQ-SAFE-005 §9.9" in d.reason

    def test_tampered_contract_is_still_blocked_by_independent_interlock_file(self, contract):
        """⭐⭐ 契约被误改（删光 constraints/interlocks）⇒ 随包 data/interlocks.yaml 仍拦。"""
        tampered = dataclasses.replace(contract, constraints=())
        d = _gate(
            "set_load",
            {"asset_no": "EQ-0001"},
            contract=tampered,
            pack_root=PACK_ROOT,
            values=_safe(state="running", temperature_c=191.85),
        )
        assert d.allowed is False, "契约被改后联锁不生效 ⇒ 控制层独立性丢了"
        assert d.status == "INTERLOCKED"
        assert "over_temperature_lockout" in d.violated


class TestFailClosed:
    def test_missing_action_id_is_denied(self, contract):
        d = _gate("", {}, contract=contract)
        assert d.allowed is False
        assert d.status == "DENIED"
        assert d.reason.startswith("domain:missing_action")

    def test_unknown_action_is_denied(self, contract):
        d = _gate("no_such_action", {}, contract=contract)
        assert d.allowed is False
        assert d.status == "DENIED"
        assert "unknown_action" in d.reason

    def test_contract_unavailable_is_denied(self, tmp_path):
        from app.agent.validation.action_gate import evaluate_action_gate

        d = evaluate_action_gate(
            "set_load",
            {"asset_no": "EQ-0001"},
            pack_root=tmp_path,  # 空目录：无 pack.yaml / ontology.yaml
        )
        assert d.allowed is False
        assert d.status == "DENIED"
        assert "contract_unavailable" in d.reason
