"""
================================================================
测试: 随包只读 MCP 工具 `packs/equipment_ops/tools/ontology_server.py`（S2）
================================================================
覆盖:
  · 包清单声明可加载，脚本自足（不 import app.*）由守卫覆盖；这里验行为；
  · 只读查询：对象 / 对象详情 / 关系 / 对齐（含待复核标记）；
  · `precheck_action` 工具：高温拒绝 set_load、参数 JSON 解析失败显式报错；
  · **对拍**：包内预检与 `app/ontology/rules.check_action` 同口径（防两份实现漂移）。
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"
SCRIPT = PACK_DIR / "tools" / "ontology_server.py"
CONTRACT_PATH = PACK_DIR / "ontology.yaml"


@pytest.fixture(scope="module")
def server():
    old = os.environ.get("VRSTAFF_PACK_ROOT")
    os.environ["VRSTAFF_PACK_ROOT"] = str(PACK_DIR)
    spec = importlib.util.spec_from_file_location("equipment_ops_ontology_server", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    if old is None:
        os.environ.pop("VRSTAFF_PACK_ROOT", None)
    else:
        os.environ["VRSTAFF_PACK_ROOT"] = old


def test_list_objects_and_get_object(server) -> None:
    items = json.loads(server.list_objects())
    ids = {o["id"] for o in items}
    assert {"equipment", "measurement_point", "alarm", "work_order"} <= ids

    equipment = json.loads(server.get_object("equipment"))
    attr_ids = {a["id"] for a in equipment["attributes"]}
    assert {"asset_no", "temperature_c", "vibration_mm_s", "pressure_mpa"} <= attr_ids
    assert equipment["states_ref"] == "equipment"

    missing = json.loads(server.get_object("ghost_object"))
    assert "error" in missing


def test_list_relations_and_alignments(server) -> None:
    relations = json.loads(server.list_relations())
    rel_ids = {r["id"] for r in relations}
    assert {"feeds", "has_fault_mode", "recommends", "targets"} <= rel_ids

    alignments = {a["id"]: a for a in json.loads(server.list_alignments())}
    temp = alignments["temp_unit_scada_to_ops"]
    assert temp["is_equivalent"] is False
    assert temp["pending_review"] is True
    assert "不是已批准的等价映射" in temp["warning"]
    approved = alignments["asset_no_direct"]
    assert approved["is_equivalent"] is True
    assert approved["warning"] == ""


def test_precheck_action_tool(server) -> None:
    hot = json.loads(
        server.precheck_action(
            "set_load",
            json.dumps({"asset_no": "EQ-0001"}),
            json.dumps({"state": "standby", "temperature_c": 190, "vibration_mm_s": 2.0, "pressure_mpa": 0.5}),
            "EQ-0001",
        )
    )
    assert hot["allow"] is False
    assert "over_temp_shutdown" in hot["violated"]
    assert "EQ-SOP-001 §1.2" in hot["evidence"]

    safe = json.loads(
        server.precheck_action(
            "set_load",
            json.dumps({"asset_no": "EQ-0001"}),
            json.dumps({"state": "standby", "temperature_c": 60, "vibration_mm_s": 2.0, "pressure_mpa": 0.5}),
        )
    )
    assert safe["allow"] is True, safe["reasons"]

    bad_json = json.loads(server.precheck_action("set_load", "{not-json", "{}"))
    assert "error" in bad_json


def _cases():
    base = {"state": "standby", "temperature_c": 60.0, "vibration_mm_s": 2.0, "pressure_mpa": 0.5}
    hot = {**base, "state": "running", "temperature_c": 190.0}
    return [
        ("set_load", {"asset_no": "EQ-0001"}, {"state": "standby", "temperature_c": 190, "vibration_mm_s": 2.0, "pressure_mpa": 0.5}),
        ("set_load", {"asset_no": "EQ-0001"}, base),
        ("continue_run", {"asset_no": "EQ-0001"}, hot),
        ("shutdown_for_maintenance", {"asset_no": "EQ-0001"}, hot),
        ("set_load", {"asset_no": "EQ-0001"}, {"state": "standby"}),
        ("set_load", {"asset_no": "EQ-0001"}, {**base, "vibration_mm_s": 8.5, "pressure_mpa": 1.3}),
        ("reset_alarm", {"alarm_id": 7}, {"state": "active", "severity": "minor"}),
        ("reset_alarm", {"alarm_id": 7}, {"state": "acknowledged", "severity": "critical"}),
        ("create_work_order", {"asset_no": "EQ-0001", "type": "故障检修"}, {}),
        ("ghost_action", {}, base),
    ]


def test_pack_tool_precheck_matches_app_rules(server) -> None:
    """⭐ 对拍：随包工具与 app/ontology/rules.py 的判定必须完全一致。"""
    from app.ontology.contract import parse_contract_yaml
    from app.ontology.rules import check_action

    contract = parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))
    for action_id, params, state in _cases():
        tool_result = server.evaluate_action(action_id, params, "subject", state)
        app_result = check_action(contract, action_id, params, "subject", state).to_dict()
        for key in ("allow", "violated", "reasons", "evidence", "required_actions", "warnings", "triggered"):
            assert tool_result[key] == app_result[key], (
                f"对拍失败 {action_id} state={state}: 字段 {key}\n"
                f"  pack tool: {tool_result[key]!r}\n"
                f"  app rules: {app_result[key]!r}"
            )
