"""
================================================================
测试: L2 本体契约模型、校验与加载器（S2）
================================================================
覆盖:
  · 出厂契约解析 + 版本哈希 = 内容 sha256；
  · 非法契约**拒绝加载**（引用不存在的 constraint/state/action、未知字段…）；
  · 对齐字段校验（缺 type/condition/source/confidence/review）与 equivalent 闸门
    （0.92 不得等价；0.99 但 pending 也不得等价）；
  · 契约路径来自 pack.yaml 的 ontology.contract，内容变化 ⇒ 版本变化。
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
CONTRACT_PATH = REPO_ROOT / "packs" / "equipment_ops" / "ontology.yaml"


def _raw() -> dict:
    import yaml

    return yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))


def _find_alignment(data: dict, alignment_id: str) -> dict:
    return next(a for a in data["alignments"] if a["id"] == alignment_id)


# ============================================================
# 出厂契约
# ============================================================


def test_shipped_contract_loads() -> None:
    from app.ontology.contract import parse_contract_yaml

    contract = parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert contract.version == 1
    obj_ids = {o.id for o in contract.objects}
    assert {"equipment", "measurement_point", "alarm", "work_order"} <= obj_ids
    assert contract.object("equipment").states_ref == "equipment"
    assert contract.action("set_load") is not None
    assert contract.action("shutdown_for_maintenance") is not None
    assert contract.constraint("over_temp_shutdown") is not None

    alignments = {a.id: a for a in contract.alignments}
    assert set(alignments) >= {
        "temp_unit_scada_to_ops",
        "device_key_eam_vs_wo",
        "asset_no_direct",
    }
    temp = alignments["temp_unit_scada_to_ops"]
    assert temp.type == "conversion" and temp.review == "pending"
    assert temp.confidence == pytest.approx(0.736)
    device = alignments["device_key_eam_vs_wo"]
    assert device.type == "alias" and device.review == "pending"
    assert device.confidence == pytest.approx(0.736)
    # 已批准的等价映射是唯一 equivalent
    assert alignments["asset_no_direct"].type == "equivalent"
    assert alignments["asset_no_direct"].review == "approved"
    assert [a.id for a in contract.alignments if a.type == "equivalent"] == ["asset_no_direct"]


def test_shipped_contract_roundtrips_through_to_dict() -> None:
    """to_dict() 回灌必须仍解析为等价契约（保存/复核管线依赖它）。"""
    from app.ontology.contract import parse_contract, parse_contract_yaml

    contract = parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))
    again = parse_contract(contract.to_dict())
    assert again.to_dict() == contract.to_dict()


# ============================================================
# 引用完整性 / 字段级拒绝
# ============================================================


def _mutations() -> list[tuple[str, str, callable]]:
    def m_constraint_action(d):
        d["constraints"][0]["effect"]["forbid_actions"].append("ghost_action")

    def m_action_precondition(d):
        d["actions"][0]["preconditions"] = ["ghost_constraint"]

    def m_object_states_ref(d):
        d["objects"][0]["states_ref"] = "ghost_states"

    def m_action_effect_state(d):
        d["actions"][0]["effects"]["equipment.state"] = "exploded"

    def m_action_tool(d):
        d["actions"][0]["tool"] = "badformat"

    def m_transition_via(d):
        d["states"]["equipment"]["transitions"][0]["via"].append("ghost_action")

    def m_interlock_action(d):
        d["interlocks"][0]["forbid_actions"].append("ghost_action")

    def m_interlock_when(d):
        d["interlocks"][0]["when"] = "state == decommissioned"

    def m_unknown_top(d):
        d["oops"] = 1

    def m_missing_section(d):
        del d["actions"]

    def m_constraint_requires_unknown(d):
        d["constraints"][0]["effect"]["require_actions"].append("ghost_action")

    def m_object_alias(d):
        d["objects"][0]["aliases"] = ["ghost_alignment"]

    def m_attribute_mapped_by(d):
        d["objects"][0]["attributes"][6]["mapped_by"] = "ghost_alignment"

    return [
        ("constraint forbid 未知动作", "constraints[0].effect.forbid_actions", m_constraint_action),
        ("constraint require 未知动作", "constraints[0].effect.require_actions", m_constraint_requires_unknown),
        ("action 前置约束不存在", "actions[0].preconditions[0]", m_action_precondition),
        ("object states_ref 不存在", "objects[0].states_ref", m_object_states_ref),
        ("action effect 目标状态非法", "actions[0].effects.equipment.state", m_action_effect_state),
        ("action tool 形态非法", "actions[0].tool", m_action_tool),
        ("状态转移 via 未知动作", "via", m_transition_via),
        ("interlock forbid 未知动作", "interlocks[0].forbid_actions", m_interlock_action),
        ("interlock 条件不是数值表达式", "interlocks[0].when", m_interlock_when),
        ("未知顶层字段", "oops", m_unknown_top),
        ("缺少顶层字段", "actions", m_missing_section),
        ("object alias 不存在", "objects[0].aliases", m_object_alias),
        ("attribute mapped_by 不存在", "objects[0].attributes[6].mapped_by", m_attribute_mapped_by),
    ]


@pytest.mark.parametrize("label,field,mutate", _mutations(), ids=[m[0] for m in _mutations()])
def test_invalid_contract_is_rejected(label: str, field: str, mutate) -> None:
    from app.ontology.contract import ContractError, parse_contract

    data = copy.deepcopy(_raw())
    mutate(data)
    with pytest.raises(ContractError) as excinfo:
        parse_contract(data)
    fields = [f for f, _ in excinfo.value.errors]
    assert any(field in f for f in fields), f"{label}: 错误没有指到 {field!r}: {fields}"


# ============================================================
# 对齐：字段校验 + equivalent 闸门
# ============================================================


def _alignment_mutations() -> list[tuple[str, str, callable]]:
    def clean(d):
        return _find_alignment(d, "temp_unit_scada_to_ops")

    def m_missing_type(d):
        clean(d).pop("type")

    def m_missing_source(d):
        clean(d)["source"] = ""

    def m_missing_review(d):
        clean(d).pop("review")

    def m_missing_confidence(d):
        clean(d).pop("confidence")

    def m_missing_condition(d):
        clean(d)["condition"] = ""

    def m_equivalent_low_conf(d):
        a = _find_alignment(d, "asset_no_direct")
        a["confidence"] = 0.92

    def m_equivalent_pending(d):
        a = _find_alignment(d, "asset_no_direct")
        a["review"] = "pending"

    def m_bad_review(d):
        clean(d)["review"] = "maybe"

    def m_bad_type(d):
        clean(d)["type"] = "magic"

    def m_out_of_range_confidence(d):
        clean(d)["confidence"] = 1.5

    return [
        ("缺 type", "alignments[0].type", m_missing_type),
        ("缺 source", "alignments[0].source", m_missing_source),
        ("缺 review", "alignments[0].review", m_missing_review),
        ("缺 confidence", "alignments[0].confidence", m_missing_confidence),
        ("conversion 缺 condition", "alignments[0].condition", m_missing_condition),
        ("equivalent 置信度 0.92", "alignments[2].confidence", m_equivalent_low_conf),
        ("equivalent 未批准 pending", "alignments[2].review", m_equivalent_pending),
        ("review 非法枚举", "alignments[0].review", m_bad_review),
        ("type 非法枚举", "alignments[0].type", m_bad_type),
        ("confidence 超界", "alignments[0].confidence", m_out_of_range_confidence),
    ]


@pytest.mark.parametrize(
    "label,field,mutate", _alignment_mutations(), ids=[m[0] for m in _alignment_mutations()]
)
def test_alignment_field_validation_rejects(label: str, field: str, mutate) -> None:
    from app.ontology.contract import ContractError, parse_contract

    data = copy.deepcopy(_raw())
    mutate(data)
    with pytest.raises(ContractError) as excinfo:
        parse_contract(data)
    fields = [f for f, _ in excinfo.value.errors]
    assert any(field in f for f in fields), f"{label}: 错误没有指到 {field!r}: {fields}"


def test_equivalent_with_boundary_confidence_and_approved_passes() -> None:
    """闸门边界：confidence == 0.95 且 approved ⇒ 允许。"""
    from app.ontology.contract import parse_contract

    data = copy.deepcopy(_raw())
    a = _find_alignment(data, "asset_no_direct")
    a["confidence"] = 0.95
    a["review"] = "approved"
    contract = parse_contract(data)
    assert contract.alignment("asset_no_direct").confidence == pytest.approx(0.95)


# ============================================================
# loader：版本哈希、路径声明、缓存刷新
# ============================================================


def test_version_is_sha256_of_file_content(tmp_path: Path) -> None:
    from app.ontology import loader

    pack = tmp_path / "fixture_pack"
    pack.mkdir()
    (pack / "pack.yaml").write_text(
        "id: fixture_pack\nname: 夹具包\nontology:\n  contract: custom_contract.yaml\n",
        encoding="utf-8",
    )
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    (pack / "custom_contract.yaml").write_text(text, encoding="utf-8")

    path = loader.resolve_contract_path(pack)
    assert path.name == "custom_contract.yaml"
    assert loader.contract_relative_path(pack) == "custom_contract.yaml"

    bundle = loader.get_bundle(pack)
    assert bundle.version == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert len(bundle.version) == 64
    assert bundle.contract.object("equipment") is not None

    # 内容变化 ⇒ 版本变化、缓存刷新
    changed = text + "\n# 注释也算内容（版本哈希按文件字节）\n"
    (pack / "custom_contract.yaml").write_text(changed, encoding="utf-8")
    bundle2 = loader.get_bundle(pack)
    assert bundle2.version != bundle.version
    assert bundle2.version == hashlib.sha256(changed.encode("utf-8")).hexdigest()


def test_contract_path_rejects_escape(tmp_path: Path) -> None:
    from app.ontology.contract import ContractError
    from app.ontology import loader

    pack = tmp_path / "bad_pack"
    pack.mkdir()
    (pack / "pack.yaml").write_text(
        "id: bad_pack\nname: 夹具包\nontology:\n  contract: ../outside.yaml\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractError) as excinfo:
        loader.resolve_contract_path(pack)
    assert any("ontology.contract" in f for f, _ in excinfo.value.errors)


def test_missing_contract_file_is_rejected(tmp_path: Path) -> None:
    from app.ontology.contract import ContractError
    from app.ontology import loader

    pack = tmp_path / "empty_pack"
    pack.mkdir()
    (pack / "pack.yaml").write_text("id: empty_pack\nname: 夹具包\n", encoding="utf-8")
    with pytest.raises(ContractError):
        loader.get_bundle(pack)
