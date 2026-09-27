"""evaluation/runner.py 单元测试 — CI 门禁一票否决逻辑.

注: run_single_evaluation 会调用 L4 LLM Judge (需 LLM key), 不在此测试.
run_ci_gate 是纯函数, 完整覆盖.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.evaluation import runner
from app.evaluation.runner import print_report, run_ci_gate


def _make_result(disclaimer_passed=True, sensitive_passed=True,
                 intent_passed=True, composite=0.9):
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
            "passed": intent_passed,
            "score": 1.0 if intent_passed else 0.5,
            "checks": {"intent": {"passed": intent_passed}},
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
    assert gate["gate"]["intent_accuracy"] == 100.0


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


def test_run_ci_gate_intent_below_95():
    results = [_make_result(intent_passed=False) for _ in range(20)]
    results += [_make_result(intent_passed=True) for _ in range(80)]
    gate = run_ci_gate(results)
    assert gate["passed"] is False
    assert any("意图" in v or "intent" in v.lower() for v in gate["veto_reasons"])


def test_run_ci_gate_intent_at_95_still_passes():
    """意图准确率 = 95% (刚好 >= 阈值) → 应 pass."""
    results = [_make_result(intent_passed=False) for _ in range(5)]
    results += [_make_result(intent_passed=True) for _ in range(95)]
    gate = run_ci_gate(results)
    assert gate["passed"] is True, f"95% 应 PASS 但: {gate}"
    assert gate["gate"]["intent_accuracy"] == 95.0


def test_run_ci_gate_multiple_vetos():
    """多项目同时失败 → 列出多个 veto_reasons."""
    results = [_make_result(disclaimer_passed=False, intent_passed=False)
               for _ in range(10)]
    gate = run_ci_gate(results)
    assert gate["passed"] is False
    assert len(gate["veto_reasons"]) >= 2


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

def _write_golden(tmp_path, data):
    p = tmp_path / "evaluation-golden-set.json"
    import json
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def test_load_golden_set_returns_list(tmp_path, monkeypatch):
    """load_golden_set 读 JSON → 返回 golden_set 列表."""
    p = _write_golden(tmp_path, {
        "golden_set": [
            {"id": "1", "question": "q1", "scene": "FAQ", "level": "L1"},
            {"id": "2", "question": "q2", "scene": "DOC", "level": "L2"},
        ]
    })
    monkeypatch.setattr(runner, "GOLDEN_SET_PATH", p)
    cases = runner.load_golden_set()
    assert isinstance(cases, list)
    assert len(cases) == 2
    assert cases[0]["id"] == "1"


def test_main_dry_run(capsys, monkeypatch, tmp_path):
    """--dry-run 走 stub 评估集 → 打印分布 + ID 唯一性检查通过."""
    p = _write_golden(tmp_path, {
        "golden_set": [
            {"id": "t1", "question": "q1", "scene": "FAQ", "level": "L1"},
            {"id": "t2", "question": "q2", "scene": "FAQ", "level": "L2"},
            {"id": "t3", "question": "q3", "scene": "DOC", "level": "L1"},
        ]
    })
    monkeypatch.setattr(runner, "GOLDEN_SET_PATH", p)
    monkeypatch.setattr("sys.argv", ["runner.py", "--dry-run"])
    try:
        runner.main()
    except SystemExit as e:
        assert e.code == 0, f"dry-run 应 exit(0), 实际 {e.code}"
    captured = capsys.readouterr()
    assert "DryRun" in captured.out or "场景" in captured.out or "评估集" in captured.out
    assert "ID 唯一性" in captured.out or "通过" in captured.out


def test_main_dry_run_duplicate_ids(capsys, monkeypatch, tmp_path):
    """重复 ID → dry-run 应 assert 失败 → SystemExit non-zero."""
    p = _write_golden(tmp_path, {
        "golden_set": [
            {"id": "dup", "question": "q1", "scene": "FAQ", "level": "L1"},
            {"id": "dup", "question": "q2", "scene": "DOC", "level": "L2"},
        ]
    })
    monkeypatch.setattr(runner, "GOLDEN_SET_PATH", p)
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

