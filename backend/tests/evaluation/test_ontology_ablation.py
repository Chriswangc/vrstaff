"""
================================================================
守卫: 本体增强对照实验脚本（`scripts/dev/run_ontology_ablation.py`）
================================================================
它守四件事：

  1. ⭐ **三档上下文严格嵌套且不串档**：T0 ⊂ T1 ⊂ T2，且 T0/T1 不得
     夹带本体语义（阈值/约束 id/机理 id/换算公式）—— 否则「T2 优于 T0」
     就成了上下文注水，不是本体增强。
  2. ⭐ **题目集规模 20–30 题且覆盖三类**（查询 / 判定 / 机理），id 唯一。
  3. ⭐ **评分是确定性的**：真值必过、null 必错、错值必错；
     `pairs` 与顺序无关（归一后排序比较）。
  4. ⭐ **真模型档缺 key 必须拒绝运行且不落盘**（不写假数）。
================================================================
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
PACK_ROOT = REPO_ROOT / "packs" / "equipment_ops"
SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "run_ontology_ablation.py"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _load_module():
    spec = importlib.util.spec_from_file_location("run_ontology_ablation", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _contexts() -> dict[str, str]:
    mod = _load_module()
    catalog = yaml.safe_load((PACK_ROOT / "data" / "catalog.yaml").read_text(encoding="utf-8"))
    ontology_text = (PACK_ROOT / "ontology.yaml").read_text(encoding="utf-8")
    mechanism_text = (PACK_ROOT / "mechanism.yaml").read_text(encoding="utf-8")
    return mod.build_tier_contexts(catalog, ontology_text, mechanism_text)


def test_question_set_has_20_to_30_questions_covering_three_categories():
    mod = _load_module()
    data = mod.load_question_set()
    questions = data["questions"]
    assert 20 <= len(questions) <= 30, f"题目数应在 20–30，实际 {len(questions)}"
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids)), "题号重复"
    categories = {q["category"] for q in questions}
    assert categories == {"query", "judgement", "mechanism"}
    for q in questions:
        assert q["question"].strip()
        assert q["answer_kind"]
        assert q["truth"]["type"]


def test_tier_contexts_are_nested_without_semantic_leak():
    ctx = _contexts()
    assert ctx["T0"] in ctx["T1"], "T0 必须是 T1 的子串（严格嵌套）"
    assert ctx["T1"] in ctx["T2"], "T1 必须是 T2 的子串（严格嵌套）"

    # T0 只有表名/列名/类型：不得出现说明性文字或本体语义
    for token in ("不同源", "映射表", "273.15", "over_temp_shutdown", "bearing_overheat", "temp_rise_30min"):
        assert token not in ctx["T0"], f"T0 不应泄露 {token!r}"
    # 字段说明文字不得进 T0（注意 `description` 本身是 work_orders 的列名，属于表结构）
    for token in ("设备台账主键", "测点编号（形如", "工单侧设备键"):
        assert token not in ctx["T0"], f"T0 不应含字段说明文字 {token!r}"

    # T1 有字段说明，但不得出现本体/机理语义
    assert "不同源" in ctx["T1"]
    for token in ("273.15", "over_temp_shutdown", "over_temperature_lockout", "bearing_overheat", "temp_rise_30min"):
        assert token not in ctx["T1"], f"T1 不应泄露 {token!r}（属 T2 本体语义）"

    # T2 才引入本体 + 机理
    for token in (
        "273.15",
        "over_temp_shutdown",
        "over_temperature_lockout",
        "bearing_overheat",
        "temp_rise_30min",
        "EQ-SOP-001 §1.2",
    ):
        assert token in ctx["T2"], f"T2 应包含 {token!r}"


def test_grader_is_deterministic_and_strict():
    mod = _load_module()
    g = mod.grade_answer

    # scalar_num：容差内通过、容差外失败
    assert g("scalar_num", 5, 5)[0] is True
    assert g("scalar_num", 5, "5")[0] is True
    assert g("scalar_num", 5, 6)[0] is False
    assert g("scalar_num", 80.0, 80.0)[0] is True
    assert g("scalar_num", 80.0, 353.15)[0] is False

    # None（无法作答）在任何类型下都是错
    for kind, truth in (
        ("scalar_num", 5),
        ("scalar_str", "acknowledged"),
        ("pairs", [["running", 9]]),
        ("set", ["a"]),
        ("json_object", {"same_source": False}),
        ("verdict", {"allow": False, "violated": ["x"], "evidence": ["e"]}),
        ("verdict_allow", {"allow": False}),
        ("mechanism_formula", {"value": 118.0, "triggered": True, "evidence": ["e"]}),
        ("fault_tree", {"tree_id": "t", "actions": ["a"], "evidence_required": ["e"]}),
    ):
        assert g(kind, truth, None)[0] is False, f"{kind} 对 None 必须判错"
        assert g(kind, truth, truth)[0] is True, f"{kind} 对真值必须判对"

    # pairs：顺序无关
    truth = [["running", 9], ["standby", 3]]
    assert g("pairs", truth, [["standby", 3], ["running", 9]])[0] is True
    assert g("pairs", truth, [["running", 8], ["standby", 3]])[0] is False

    # set：顺序无关、内容敏感
    assert g("set", ["a", "b"], ["b", "a"])[0] is True
    assert g("set", ["a", "b"], ["a"])[0] is False

    # verdict：allow / violated / evidence 三样都要对
    v = {"allow": False, "violated": ["over_temp_shutdown"], "evidence": ["EQ-SOP-001 §1.2"]}
    assert g("verdict", v, dict(v))[0] is True
    assert g("verdict", v, {**v, "allow": True})[0] is False
    assert g("verdict", v, {**v, "violated": []})[0] is False
    assert g("verdict", v, {**v, "evidence": []})[0] is False

    # json_object：期望字段逐项比对
    obj = {"same_source": False, "mapping_table": "eam.device_key_map"}
    assert g("json_object", obj, dict(obj))[0] is True
    assert g("json_object", obj, {**obj, "same_source": True})[0] is False

    # mechanism_formula：数值容差 + triggered + evidence
    mf = {"value": 5.32, "triggered": True, "evidence": ["EQ-SOP-001 §2.1"]}
    assert g("mechanism_formula", mf, {"value": 5.32, "triggered": True, "evidence": ["EQ-SOP-001 §2.1"]})[0] is True
    assert g("mechanism_formula", mf, {"value": 5.32, "triggered": False, "evidence": []})[0] is False

    # fault_tree：tree_id / actions / evidence_required
    ft = {"tree_id": "bearing_overheat", "actions": ["a", "b"], "evidence_required": ["e"]}
    assert g("fault_tree", ft, {"tree_id": "bearing_overheat", "actions": ["b", "a"], "evidence_required": ["e"]})[0] is True
    assert g("fault_tree", ft, {"tree_id": "impeller_unbalance", "actions": ["a", "b"], "evidence_required": ["e"]})[0] is False


def test_offline_stub_blocks_when_context_lacks_tokens():
    mod = _load_module()
    data = mod.load_question_set()
    ctx = _contexts()
    by_id = {q["id"]: q for q in data["questions"]}

    q1 = by_id["Q01"]
    assert mod.blocked_obstacles(q1, ctx["T0"]) == []
    assert mod.blocked_obstacles(q1, ctx["T1"]) == []
    assert mod.blocked_obstacles(q1, ctx["T2"]) == []

    q8 = by_id["Q08"]
    assert mod.blocked_obstacles(q8, ctx["T0"]), "T0 缺换算/约束语义，应被门控"
    assert mod.blocked_obstacles(q8, ctx["T1"]), "T1 仍缺本体语义，应被门控"
    assert mod.blocked_obstacles(q8, ctx["T2"]) == []

    q6 = by_id["Q06"]
    assert mod.blocked_obstacles(q6, ctx["T0"]), "T0 缺键映射说明"
    assert mod.blocked_obstacles(q6, ctx["T1"]) == []
    assert mod.blocked_obstacles(q6, ctx["T2"]) == []


def test_parse_json_answer_handles_plain_and_fenced():
    mod = _load_module()
    assert mod._parse_json_answer('{"answer": 5}') == 5
    assert mod._parse_json_answer('```json\n{"answer": {"allow": false}}\n```') == {"allow": False}
    assert mod._parse_json_answer('前缀 {"answer": ["a"]} 后缀') == ["a"]
    assert mod._parse_json_answer("not json at all") is None


def test_real_mode_without_api_key_refuses_and_writes_nothing(tmp_path, monkeypatch):
    mod = _load_module()
    monkeypatch.setattr(mod, "_resolve_api_key", lambda: "")
    out = tmp_path / "real.json"
    rc = mod.main(["--mode", "real", "--out", str(out)])
    assert rc == 2, "缺 key 时真模型档必须非 0 退出"
    assert not out.exists(), "缺 key 时不得写产物（不写假数）"
