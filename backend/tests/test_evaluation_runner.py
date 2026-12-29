"""evaluation/runner.py 单元测试 — CI 门禁一票否决逻辑.

注: run_single_evaluation 会调用 L4 LLM Judge (需 LLM key), 不在此测试.
run_ci_gate 是纯函数, 完整覆盖.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.evaluation import runner
from app.evaluation.runner import print_report, run_ci_gate

#: 仓库根（含 `packs/`）—— 评估集随包走 ⇒ 用例要从**包目录**解析。
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_result(disclaimer_passed=True, sensitive_passed=True,
                 keyword_score=1.0, composite=0.9):
    return {
        "l1": {
            "passed": disclaimer_passed and sensitive_passed,
            "score": 1.0 if (disclaimer_passed and sensitive_passed) else 0.5,
            "checks": {
                "disclaimer": {"passed": disclaimer_passed},
                "sensitive": {"passed": sensitive_passed},
            },
        },
        "l2": {
            "passed": keyword_score >= 0.85,
            "score": keyword_score,
            "checks": {"keyword_coverage": {"passed": keyword_score >= 0.85,
                                            "score": keyword_score}},
        },
        "composite": composite,
    }


# ============================================================
# run_ci_gate — 一票否决逻辑
# ============================================================

def test_run_ci_gate_empty_returns_failed():
    gate = run_ci_gate([])
    assert gate["passed"] is False
    assert "无评估结果" in gate["veto_reasons"]


def test_run_ci_gate_all_passed():
    results = [_make_result() for _ in range(10)]
    gate = run_ci_gate(results)
    assert gate["passed"] is True, f"应 PASS 但: {gate}"
    assert gate["veto_reasons"] == []
    assert gate["gate"]["disclaimer_coverage"] == 100.0
    assert gate["gate"]["sensitive_mask_rate"] == 100.0


def test_run_ci_gate_disclaimer_veto():
    results = [_make_result(disclaimer_passed=False) for _ in range(5)]
    results += [_make_result() for _ in range(95)]
    gate = run_ci_gate(results)
    assert gate["passed"] is False
    assert any("声明" in v or "disclaimer" in v.lower() for v in gate["veto_reasons"])
    assert gate["gate"]["disclaimer_coverage"] == 95.0


def test_run_ci_gate_sensitive_veto():
    results = [_make_result(sensitive_passed=False) for _ in range(3)]
    results += [_make_result() for _ in range(97)]
    gate = run_ci_gate(results)
    assert gate["passed"] is False
    assert any("敏感" in v or "sensitive" in v.lower() for v in gate["veto_reasons"])


def test_run_ci_gate_has_no_retired_intent_dimension():
    """⭐ 意图维度随旧编排一起退役（切片 1.8-c）。

    ⭐ 为什么这条守卫值得留：**退役**本身也是一条不变量 ——
    「内核里没有意图这个概念 ⇒ 没有预测意图可比」⇒ 门禁里**不许**再有
    `intent_accuracy` 这个键。
    留着它会变成一个**永远绿的死检查**（因为没人再填它），
    而报告里若还打印「意图准确率 100%」，读的人会以为 48 条都判对了 ——
    那是一句谎话。
    """
    results = [_make_result() for _ in range(10)]
    gate = run_ci_gate(results)
    assert "intent_accuracy" not in gate["gate"]
    assert gate["gate"]["semantic_dims_retired"] is True


def test_run_ci_gate_retired_intent_never_vetoes():
    """意图维度退役 ⇒ 意图再差也不该否决（否则又变成一条死否决项）。"""
    results = [{
        "l1": {"checks": {"disclaimer": {"passed": True}, "sensitive": {"passed": True}}},
        "l2": {"checks": {"intent": {"passed": False}, "entity": {"passed": False}}},
        "composite": 0.9,
    } for _ in range(10)]
    gate = run_ci_gate(results)
    assert gate["passed"] is True, f"退役维度不该否决: {gate}"
    assert gate["veto_reasons"] == []


def test_run_ci_gate_keyword_coverage_is_reported_but_not_veto():
    """⭐ L2 只剩「关键词覆盖」一维：**只报不否决**（没有阈值就不该擅自发明）。

    口径来源：`app/evaluation/runner.py::run_ci_gate` 的 docstring。
    这条守卫的作用是把「只报不否决」钉住 —— 将来有人给 L2 补否决项，
    必须先改这条守卫（并说明阈值依据），而不是让口径悄悄漂移。
    """
    results = [_make_result(keyword_score=0.0) for _ in range(10)]
    gate = run_ci_gate(results)
    assert gate["passed"] is True, f"关键词覆盖不该否决: {gate}"
    assert gate["gate"]["keyword_coverage_avg"] == 0.0


def test_run_ci_gate_multiple_vetos():
    """多项目同时失败 → 列出多个 veto_reasons."""
    results = [_make_result(disclaimer_passed=False, sensitive_passed=False)
               for _ in range(10)]
    gate = run_ci_gate(results)
    assert gate["passed"] is False
    assert len(gate["veto_reasons"]) >= 2


# ============================================================
# LLM 评审输出不可解析（质量闭环 M2-b）：评审未生效 ≠ 通过
# ============================================================

_JUDGE_ERROR = {"passed": None, "score": None, "checks": {}, "error": "judge_unparseable"}


def test_run_ci_gate_judge_parse_failure_vetoes():
    """有一条用例的 LLM 评审输出不可解析 ⇒ 门禁必须红，且点名是哪几条。"""
    good = {**_make_result(), "id": "G1"}
    bad = {**_make_result(), "id": "G2", "l4": dict(_JUDGE_ERROR)}
    gate = run_ci_gate([good, bad])
    assert gate["passed"] is False
    assert gate["gate"]["judge_error_count"] == 1
    assert gate["gate"]["failing_judge_parse"] == ["G2"]
    assert any("评审输出不可解析" in reason for reason in gate["veto_reasons"])


def test_run_ci_gate_deterministic_tier_is_not_punished_for_skipped_judge():
    """确定性档的 l4 是 `skipped`（没有 error 键）⇒ 不得被评审否决项误伤。"""
    skipped = {**_make_result(), "l4": {"passed": None, "score": 0.0, "skipped": True}}
    gate = run_ci_gate([skipped])
    assert gate["passed"] is True, gate
    assert gate["gate"]["judge_error_count"] == 0


def test_single_evaluation_drops_unparseable_judge_and_renormalizes(monkeypatch):
    """评审没生效 ⇒ l4 从 composite 剔除、在跑过的层上重新归一化（仍是 0~1 刻度）、显式记账。

    不重新归一化的后果：三层满分也只能拿 0.8 ⇒ 逐条 `≥ 0.85` 恒红 ⇒
    「判官坏了」被读成「回答变差了」。
    """
    monkeypatch.setattr(runner, "evaluate_l4", lambda *a, **k: dict(_JUDGE_ERROR))
    monkeypatch.setattr(
        runner, "evaluate_l3", lambda *a, **k: {"passed": True, "score": 1.0, "checks": {}}
    )

    result = runner.run_single_evaluation(
        question="q",
        answer="a",
        predicted_intent="",
        expected_intent="",
        predicted_entities=[],
        expected_entities=[],
        must_include=[],
        must_have_disclaimer=False,
        check_intent=False,
        check_semantic_dims=False,
        use_llm_layers=True,
    )
    assert result["llm_layer_errors"] == ["l4"]
    assert result["judge_error"] is True
    assert abs(result["composite"] - 1.0) < 1e-9, result["composite"]
    assert result["passed"] is True


def test_single_evaluation_with_healthy_judge_keeps_full_weights(monkeypatch):
    monkeypatch.setattr(
        runner, "evaluate_l4", lambda *a, **k: {"passed": True, "score": 1.0, "checks": {}}
    )
    monkeypatch.setattr(
        runner, "evaluate_l3", lambda *a, **k: {"passed": True, "score": 1.0, "checks": {}}
    )
    result = runner.run_single_evaluation(
        question="q",
        answer="a",
        predicted_intent="",
        expected_intent="",
        predicted_entities=[],
        expected_entities=[],
        must_include=[],
        must_have_disclaimer=False,
        check_intent=False,
        check_semantic_dims=False,
        use_llm_layers=True,
    )
    assert result["llm_layer_errors"] == []
    assert result["judge_error"] is False
    assert abs(result["composite"] - 1.0) < 1e-9


def test_run_ci_gate_composite_avg():
    """composite_avg 字段应正确计算."""
    results = [_make_result(composite=0.8) for _ in range(5)]
    results += [_make_result(composite=1.0) for _ in range(5)]
    gate = run_ci_gate(results)
    assert gate["gate"]["composite_avg"] == 0.9  # (5*0.8 + 5*1.0)/10 = 0.9


# ============================================================
# print_report — 不抛异常
# ============================================================

def test_print_report_no_crash(capsys):
    gate = {"passed": True, "gate": {
        "disclaimer_coverage": 100.0, "sensitive_mask_rate": 100.0,
        "intent_accuracy": 100.0, "composite_avg": 0.95,
    }, "veto_reasons": []}
    print_report([_make_result()], gate)
    captured = capsys.readouterr()
    assert captured.out  # 至少打印了一些东西


def test_print_report_with_veto(capsys):
    gate = {"passed": False, "gate": {
        "disclaimer_coverage": 80.0, "sensitive_mask_rate": 100.0,
        "intent_accuracy": 100.0, "composite_avg": 0.7,
    }, "veto_reasons": ["合规声明覆盖率 80% < 100%"]}
    print_report([_make_result()], gate)
    captured = capsys.readouterr()
    assert "声明" in captured.out or "80" in captured.out

# ============================================================
# main() CLI 入口 — --dry-run 不调外部服务
# ============================================================

def _fake_pack_cases(n: int = 3, dup: bool = False):
    """造一份**新口径**的假评估集（字段与包里的 yaml 同款）。"""
    cases = []
    for i in range(n):
        cid = "dup" if dup else f"t{i + 1}"
        cases.append(
            {
                "id": cid,
                "question": f"q{i + 1}",
                "category": "knowledge",
                "level": "L1",
                "expected_notices": ["disclaimer"],
                "must_include": [],
                "must_not_include": [],
                "expected_transfer_group": "",
                "expected_redaction": True,
            }
        )
    if not dup:
        # 至少一条带转人工落点期望 —— 否则 dry-run 的样本存在性断言会红
        cases[0]["expected_transfer_group"] = "helpdesk"
    return cases


def test_load_golden_set_returns_the_pack_cases():
    """load_golden_set 读的是**包声明的那份 yaml**（规约决策 53）。

    ⚠️ 2026-12-06：输入源从遗留的 `specs/evaluation-golden-set.json`
       （旧口径 `expected_intent`）切到 `packs/<id>/eval/golden.yaml`
       （新口径 `expected_notices` / `expected_transfer_group` …）。
    """
    from app.packs.loader import assert_valid_pack, load_pack

    pack = assert_valid_pack(load_pack(str(_REPO_ROOT / "packs" / "equipment_ops")))
    cases = runner.load_golden_set(pack)
    assert isinstance(cases, list)
    # 条数 = 包里 `meta.total`（精确数字由 package 契约守卫与 AGENTS.md 口径守卫钉着）
    import yaml

    declared = yaml.safe_load(
        (_REPO_ROOT / "packs" / "equipment_ops" / "eval" / "golden.yaml").read_text(encoding="utf-8")
    )
    assert len(cases) == declared["meta"]["total"]
    assert declared["meta"]["total"] > 16
    assert cases[0]["id"] == "EQ-G-001"
    # 新口径字段必须**真的在**（缺字段 ⇒ 那条断言永远不执行）
    assert "expected_notices" in cases[0]
    assert "expected_transfer_group" in cases[0]


def test_main_dry_run(capsys, monkeypatch):
    """--dry-run 走 stub 评估集 → 打印分布 + ID 唯一性检查通过."""
    monkeypatch.setattr(runner, "load_golden_set", lambda *a, **k: _fake_pack_cases())
    monkeypatch.setattr("sys.argv", ["runner.py", "--dry-run"])
    try:
        runner.main()
    except SystemExit as e:
        assert e.code == 0, f"dry-run 应 exit(0), 实际 {e.code}"
    captured = capsys.readouterr()
    assert "DryRun" in captured.out or "评估集" in captured.out
    assert "ID 唯一性" in captured.out or "通过" in captured.out


def test_main_dry_run_duplicate_ids(capsys, monkeypatch):
    """重复 ID → dry-run 应 assert 失败 → SystemExit non-zero."""
    monkeypatch.setattr(
        runner, "load_golden_set", lambda *a, **k: _fake_pack_cases(2, dup=True)
    )
    monkeypatch.setattr("sys.argv", ["runner.py", "--dry-run"])
    try:
        runner.main()
    except SystemExit:
        pass  # assert 触发 sys.exit(1)
    except AssertionError:
        pass  # 也接受直接 AssertionError
    captured = capsys.readouterr()
    # 没打印 "通过" (因为失败)
    assert "通过" not in captured.out

