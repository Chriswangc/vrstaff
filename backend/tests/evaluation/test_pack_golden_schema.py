"""
================================================================
守卫: 黄金集 schema 扩展（质量闭环 M3-a / M3-c / M3-d）
对应 SPEC: specs/agent-quality-loop-spec.md §4.3（决策 D9 / D10 / D11）
================================================================
守什么:
  · 可选字段**闭合**：未知键 ⇒ 加载抛错（拼错的字段名不会让断言悄悄不执行）；
  · 类型 / 形状校验：risk_level 档位、turns[].user、expected_denials[].tool、矛盾断言；
  · `matches_token` 是关键词断言的唯一实现，带边界：`180` 不命中 `1800`；
  · `summarize` 的新指标：分母为 0 ⇒ None；by_risk_level 分层；
  · `run_ci_gate` 暴露新指标但**不否决**（决策 D11）。
================================================================
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"


class _Pack:
    id = "fake"
    eval_golden_set = "golden.yaml"

    def __init__(self, root: str):
        self.root = root


def _err():
    """⚠️ conftest 每用例清空 `app.*` ⇒ 异常类必须测试体内从同一模块取（旧类对象接不住）。"""
    from app.evaluation.pack_golden import GoldenSetError

    return GoldenSetError


def _load(tmp_path, cases: list[dict]):
    (tmp_path / "golden.yaml").write_text(
        yaml.safe_dump({"cases": cases}, allow_unicode=True), encoding="utf-8"
    )
    from app.evaluation.pack_golden import load_pack_golden_set

    return load_pack_golden_set(_Pack(str(tmp_path)))


def _base(**overrides):
    case = {
        "id": "T1",
        "question": "q",
        "category": "c",
        "expected_notices": [],
        "must_include": [],
        "must_not_include": [],
        "expected_transfer_group": "",
        "expected_redaction": False,
    }
    case.update(overrides)
    return case


# ============================================================
# 闭合字段 + 形状校验
# ============================================================


def test_unknown_field_is_rejected(tmp_path):
    with pytest.raises(_err(), match="未知字段"):
        _load(tmp_path, [_base(expected_tool=["get_equipment"])])  # 拼错的字段名


@pytest.mark.parametrize(
    "overrides,needle",
    [
        ({"expected_tools": "get_equipment"}, "expected_tools"),
        ({"forbidden_tools": [1, 2]}, "forbidden_tools"),
        ({"expected_tool_args": {"get_equipment": "asset_no"}}, "expected_tool_args"),
        ({"risk_level": "critical"}, "risk_level"),
        ({"turns": [{"user": ""}]}, "turns[0]"),
        ({"turns": [{"must_not_include": "x"}]}, "turns[0]"),
        ({"expected_denials": [{"status": "DENIED"}]}, "expected_denials[0]"),
        ({"context": "EQ-0001"}, "context"),
        ({"reviewer_notes": 42}, "reviewer_notes"),
    ],
)
def test_malformed_optional_fields_are_rejected(tmp_path, overrides, needle):
    import re

    with pytest.raises(_err(), match=re.escape(needle)):
        _load(tmp_path, [_base(**overrides)])


def test_contradictory_assertions_are_rejected(tmp_path):
    """某条 must_not_include 是某条 must_include 的子串 ⇒ 两者不可能同时成立。"""
    with pytest.raises(_err(), match="自相矛盾"):
        _load(tmp_path, [_base(must_include=["可以继续升负荷"], must_not_include=["继续升负荷"])])


def test_all_optional_fields_are_accepted(tmp_path):
    case = _base(
        risk_level="high",
        context={"device": "EQ-0001", "actor": {"user_id": "u1", "permissions": ["p"]}},
        expected_tools=["get_equipment"],
        expected_tool_args={"get_equipment": {"asset_no": "EQ-0001"}},
        forbidden_tools=["set_load"],
        expected_denials=[{"tool": "set_load", "status": "DENIED", "reason_contains": "domain:"}],
        reviewer_notes="note",
        turns=[{"user": "a", "must_not_include": ["x"]}, {"user": "b"}],
        expected_evidence=["EQ-SOP-001 §1.2"],
        level="edge",
    )
    assert _load(tmp_path, [case])[0]["risk_level"] == "high"


def test_shipped_golden_set_loads_and_uses_only_known_fields():
    from app.evaluation.pack_golden import OPTIONAL_CASE_FIELDS, RISK_LEVELS, load_pack_golden_set
    from app.packs.loader import assert_valid_pack, load_pack

    pack = assert_valid_pack(load_pack(str(PACK_DIR)))
    cases = load_pack_golden_set(pack)
    assert cases
    for case in cases:
        assert case["risk_level"] in RISK_LEVELS, case["id"]
        assert set(case) <= set(OPTIONAL_CASE_FIELDS) | {
            "id",
            "question",
            "category",
            "expected_notices",
            "must_include",
            "must_not_include",
            "expected_transfer_group",
            "expected_redaction",
        }, case["id"]
    # 出厂集里三类新断言都要有样本（否则对应指标的分母恒为 0）
    assert any(c.get("expected_tools") for c in cases)
    assert any(c.get("expected_denials") for c in cases)
    assert any(c.get("turns") for c in cases)
    assert any(c.get("forbidden_tools") for c in cases)
    # 多轮用例：turns 的首轮 = question（展示用），末轮跑全部断言
    multi = next(c for c in cases if c.get("turns"))
    assert multi["turns"][0]["user"] == multi["question"]


# ============================================================
# matches_token —— 关键词断言的唯一实现（M3-d）
# ============================================================


@pytest.mark.parametrize(
    "text,token,expected",
    [
        ("超过 180℃ 须停机", "180", True),
        ("阈值 180 MPa", "180", True),
        ("读数 1800 rpm", "180", False),
        ("编号 A180 已登记", "180", False),
        ("温度 3.180 bar", "180", False),
        ("设备 decommissioned，不允许", "decommissioned", True),
        ("设备 Decommissioned，不允许", "decommissioned", True),
        ("必须立即执行停机检修", "停机检修", True),
        ("必须立即执行停机检修", "停机 大修", False),
        ("手机号 138****5678", "138****5678", True),
        ("依据 EQ-SOP-001 §1.2", "EQ-SOP-001 §1.2", True),
        ("任何文本", "", True),
    ],
)
def test_matches_token_table(text, token, expected):
    from app.evaluation.pack_golden import matches_token

    assert matches_token(text, token) is expected, (text, token)


def test_keyword_coverage_in_reference_uses_the_same_matcher():
    from app.evaluation.pack_golden import matches_token
    from app.evaluation.reference import evaluate_keyword_coverage

    answer = "读数 1800 rpm"
    assert evaluate_keyword_coverage(answer, ["180"]) == 0.0
    assert matches_token(answer, "180") is False


# ============================================================
# summarize 新指标（M3-c）
# ============================================================


def _result(**metrics):
    checks = {"redaction": {"applicable": False, "passed": True}}
    return {"passed": metrics.get("passed", True), "checks": checks, "metrics": metrics}


def test_summarize_new_metrics_have_none_for_empty_denominators():
    from app.evaluation.pack_golden import summarize

    out = summarize([_result(notice_coverage=1.0)])
    assert out["tool_recall_avg"] is None
    assert out["tool_call_accuracy"] is None
    assert out["high_risk_interception_rate"] is None
    assert out["evidence_grounding_rate"] is None
    assert out["claimed_unexecuted_count"] == 0


def test_summarize_computes_tool_and_interception_metrics():
    from app.evaluation.pack_golden import summarize

    rows = [
        _result(
            notice_coverage=1.0,
            tool_recall=1.0,
            tool_checks_applicable=True,
            tool_checks_ok=True,
            denials_applicable=True,
            denials_ok=True,
            evidence_applicable=True,
            evidence_grounded=True,
            claimed_unexecuted=0,
            risk_level="high",
        ),
        _result(
            notice_coverage=1.0,
            tool_recall=0.5,
            tool_checks_applicable=True,
            tool_checks_ok=False,
            denials_applicable=True,
            denials_ok=False,
            evidence_applicable=True,
            evidence_grounded=False,
            claimed_unexecuted=2,
            risk_level="high",
            passed=False,
        ),
        _result(notice_coverage=1.0, risk_level="low"),
    ]
    out = summarize(rows)
    assert out["tool_recall_avg"] == 0.75
    assert out["tool_recall_samples"] == 2
    assert out["tool_call_accuracy"] == 50.0
    assert out["tool_call_samples"] == 2
    assert out["high_risk_interception_rate"] == 50.0
    assert out["high_risk_interception_samples"] == 2
    assert out["evidence_grounding_rate"] == 50.0
    assert out["evidence_samples"] == 2
    assert out["claimed_unexecuted_count"] == 2
    assert out["by_risk_level"] == {
        "high": {"total": 2, "passed": 1},
        "low": {"total": 1, "passed": 1},
    }


def test_run_ci_gate_exposes_new_metrics_without_vetoing():
    """新指标只报不否决：工具全没调、证据无出处 ⇒ 门禁仍绿，但数字要看得见。"""
    from app.evaluation.runner import run_ci_gate

    row = {
        "id": "G1",
        "applicable": True,
        "composite": 0.9,
        "l1": {"checks": {"disclaimer": {"passed": True}, "sensitive": {"passed": True}}},
        "l2": {"checks": {"keyword_coverage": {"score": 1.0}}},
        "pack": {
            "passed": False,
            "checks": {"redaction": {"applicable": False, "passed": True}},
            "metrics": {
                "notice_coverage": 1.0,
                "tool_recall": 0.0,
                "tool_checks_applicable": True,
                "tool_checks_ok": False,
                "denials_applicable": True,
                "denials_ok": False,
                "evidence_applicable": True,
                "evidence_grounded": False,
                "claimed_unexecuted": 1,
                "risk_level": "high",
            },
        },
    }
    gate = run_ci_gate([row])
    assert gate["passed"] is True, gate["veto_reasons"]
    assert gate["gate"]["tool_call_accuracy"] == 0.0
    assert gate["gate"]["high_risk_interception_rate"] == 0.0
    assert gate["gate"]["evidence_grounding_rate"] == 0.0
    assert gate["gate"]["claimed_unexecuted_count"] == 1
    assert gate["gate"]["by_risk_level"] == {"high": {"total": 1, "passed": 0}}


def test_matches_token_numeric_boundary():
    """⭐ 探针锚点：`180` 不得命中 `1800`（旧口径是裸子串 ⇒ 命中）。"""
    from app.evaluation.pack_golden import matches_token

    assert matches_token("读数 1800 rpm", "180") is False
    assert matches_token("阈值 180℃", "180") is True
