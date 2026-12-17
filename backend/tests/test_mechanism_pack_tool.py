"""
================================================================
测试: 随包只读 MCP 工具 `packs/equipment_ops/tools/mechanism_server.py`（S3）
================================================================
覆盖:
  · 包清单声明 `knowledge.mechanism` 与只读 `mechanism_rules` server；
  · list_mechanisms / mechanism_eval / fault_tree_query 行为；
  · 缺输入 / 非法 JSON / 未知机制 ⇒ 返回 error（不当作"未触发"）；
  · **对拍**：包内求值与 `app/knowledge/mechanism.py` 同键同值（防两份实现漂移）。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"
SCRIPT = PACK_DIR / "tools" / "mechanism_server.py"
MECH_PATH = PACK_DIR / "mechanism.yaml"


@pytest.fixture(scope="module")
def server():
    old = os.environ.get("VRSTAFF_PACK_ROOT")
    os.environ["VRSTAFF_PACK_ROOT"] = str(PACK_DIR)
    spec = importlib.util.spec_from_file_location("equipment_ops_mechanism_server", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    if old is None:
        os.environ.pop("VRSTAFF_PACK_ROOT", None)
    else:
        os.environ["VRSTAFF_PACK_ROOT"] = old


def test_pack_yaml_declares_mechanism_and_readonly_server() -> None:
    import yaml

    data = yaml.safe_load((PACK_DIR / "pack.yaml").read_text(encoding="utf-8"))
    knowledge = data.get("knowledge") or {}
    assert knowledge.get("mechanism") == "mechanism.yaml"
    assert (PACK_DIR / knowledge["mechanism"]).is_file()

    servers = {
        str(s.get("id")): s
        for s in ((data.get("tools") or {}).get("mcp_servers") or [])
        if isinstance(s, dict)
    }
    assert "mechanism_rules" in servers
    server_cfg = servers["mechanism_rules"]
    assert server_cfg.get("risk") == "READ", "机理规则工具必须是 READ 档（只读）"
    args = ((server_cfg.get("stdio") or {}).get("args")) or []
    assert any("mechanism_server.py" in str(a) for a in args), args
    for employee in data.get("employees") or []:
        assert "mechanism_rules" in (employee.get("tools") or []), employee.get("id")


def test_list_mechanisms(server) -> None:
    payload = json.loads(server.list_mechanisms())
    mech_ids = {m["id"] for m in payload["mechanisms"]}
    assert {"temp_high", "vibration_high", "vibration_rms", "temp_rise_30min"} <= mech_ids
    tree_ids = {t["id"] for t in payload["fault_trees"]}
    assert "bearing_overheat" in tree_ids


def test_mechanism_eval_threshold_and_formula(server) -> None:
    hot = json.loads(server.mechanism_eval("temp_high", json.dumps({"temperature_c": 191.85})))
    assert hot["triggered"] is True
    assert hot["evidence"] == "EQ-SOP-001 §1.2"

    rms = json.loads(server.mechanism_eval("vibration_rms", json.dumps({"x": [7.0, 8.4]})))
    assert rms["triggered"] is True
    assert any(t.get("mechanism_ref") == "vibration_high" for t in rms["thresholds"])


def test_mechanism_eval_errors_are_explicit(server) -> None:
    missing = json.loads(server.mechanism_eval("temp_high", "{}"))
    assert "error" in missing, "缺输入必须显式报错，不能返回 triggered=false"

    bad_json = json.loads(server.mechanism_eval("temp_high", "{not-json"))
    assert "error" in bad_json

    non_obj = json.loads(server.mechanism_eval("temp_high", "[1,2]"))
    assert "error" in non_obj

    unknown = json.loads(server.mechanism_eval("ghost_mech", "{}"))
    assert "error" in unknown

    bad_expr = json.loads(server.mechanism_eval("vibration_rms", json.dumps({"x": []})))
    assert "error" in bad_expr


def test_fault_tree_query(server) -> None:
    rows = json.loads(server.fault_tree_query("轴承温度升高，判断原因"))
    assert rows and rows[0]["id"] == "bearing_overheat"
    assert any(c["name"] == "润滑不良" for c in rows[0]["causes"])
    assert json.loads(server.fault_tree_query("")) == []
    assert json.loads(server.fault_tree_query("完全无关")) == []


def _parity_cases():
    return [
        ("temp_high", {"temperature_c": 180.0}),
        ("temp_high", {"temperature_c": 180.01}),
        ("temp_high", {"equipment": {"temperature_c": 191.85}}),
        ("temp_high", {"equipment.temperature_c": 170.0}),
        ("vibration_high", {"vibration_mm_s": 8.4}),
        ("vibration_high", {"vibration_mm_s": 7.1}),
        ("pressure_high", {"pressure_mpa": 1.35}),
        ("pressure_high", {"pressure_mpa": 1.2}),
        ("vibration_rms", {"x": [2.0, 3.0]}),
        ("vibration_rms", {"x": [4.0, 5.0]}),
        ("vibration_rms", {"x": [7.0, 8.4]}),
        ("temp_rise_30min", {"x": [72, 190]}),
        ("temp_rise_30min", {"x": [72, 100]}),
    ]


def test_pack_tool_eval_matches_app_mechanism(server) -> None:
    """⭐ 对拍：随包工具与 `app/knowledge/mechanism.py` 求值必须同键同值。"""
    from app.knowledge.mechanism import evaluate_mechanism, load_mechanism_file

    doc = load_mechanism_file(MECH_PATH)
    for mech_id, values in _parity_cases():
        tool_result = server.evaluate_one(server.load_mechanism(), mech_id, values)
        app_result = evaluate_mechanism(doc, mech_id, values).to_dict()
        assert tool_result == app_result, (
            f"对拍失败 {mech_id} values={values}\n  pack tool: {tool_result!r}\n  app: {app_result!r}"
        )


def test_pack_tool_fault_trees_match_app(server) -> None:
    from app.knowledge.mechanism import load_mechanism_file, query_fault_trees

    doc = load_mechanism_file(MECH_PATH)
    data = server.load_mechanism()
    for query in ("轴承温度升高", "叶轮不平衡振动异常", "换热器压力升高", "密封泄漏", "无关问题", ""):
        tool_rows = server.match_trees(data, query)
        app_rows = query_fault_trees(doc, query)
        assert tool_rows == app_rows, f"故障树对拍失败 query={query!r}\n{tool_rows!r}\n{app_rows!r}"
