"""app/evaluation/runner.py 额外覆盖 — run_single_evaluation, run_ci_gate, print_report, main"""
from unittest.mock import MagicMock, patch


def test_run_single_evaluation_calls_all_layers(monkeypatch):
    """Composite = weighted sum of L1..L4."""
    from app.evaluation import runner
    monkeypatch.setattr(runner, "evaluate_l1", lambda a, is_business: {"score": 1.0, "checks": {}})
    monkeypatch.setattr(runner, "evaluate_l2",
                        lambda **kw: {"score": 1.0, "checks": {"intent": {"passed": True}}})
    monkeypatch.setattr(runner, "evaluate_l3", lambda a, q, ctx: {"score": 1.0, "checks": {}})
    # 替身签名必须与生产一致: evaluate_l4 新增了 evidence 形参
    # (判定模型路径用它核对答案是否忠于检索证据)。替身少收一个关键字就会
    # TypeError —— 这正是「替身比生产更窄 / 与生产脱节」最直接的表现。
    monkeypatch.setattr(runner, "evaluate_l4",
                        lambda a, q, evidence="": {"score": 1.0, "checks": {}})
    out = runner.run_single_evaluation(
        question="q", answer="a", predicted_intent="kb_lookup",
        expected_intent="kb_lookup", predicted_entities=[],
        expected_entities=[], must_include=[], must_have_disclaimer=False,
    )
    assert out["composite"] == 1.0
    assert out["passed"] is True


def test_run_single_evaluation_below_threshold(monkeypatch):
    """Composite < 0.85 → passed=False."""
    from app.evaluation import runner
    monkeypatch.setattr(runner, "evaluate_l1", lambda a, is_business: {"score": 0.0, "checks": {}})
    monkeypatch.setattr(runner, "evaluate_l2",
                        lambda **kw: {"score": 0.0, "checks": {}})
    monkeypatch.setattr(runner, "evaluate_l3", lambda a, q, ctx: {"score": 0.0, "checks": {}})
    monkeypatch.setattr(runner, "evaluate_l4",
                        lambda a, q, evidence="": {"score": 0.0, "checks": {}})
    out = runner.run_single_evaluation(
        question="q", answer="a", predicted_intent="x", expected_intent="y",
        predicted_entities=[], expected_entities=[],
        must_include=[], must_have_disclaimer=False,
    )
    assert out["composite"] == 0.0
    assert out["passed"] is False


def test_run_ci_gate_no_results():
    from app.evaluation.runner import run_ci_gate
    out = run_ci_gate([])
    assert out["passed"] is False
    assert "无评估结果" in out["veto_reasons"]


def test_run_ci_gate_pass():
    from app.evaluation.runner import run_ci_gate
    fake = [{
        "l1": {"checks": {
            "disclaimer": {"passed": True},
            "sensitive": {"passed": True},
        }},
        "l2": {"checks": {"keyword_coverage": {"passed": True, "score": 1.0}}},
        "composite": 0.9,
    }]
    out = run_ci_gate(fake)
    assert out["passed"] is True
    assert out["gate"]["disclaimer_coverage"] == 100.0
    assert out["gate"]["sensitive_mask_rate"] == 100.0
    # ⭐ 意图维度随旧编排退役（切片 1.8-c）⇒ 门禁里不许再有这个键
    assert "intent_accuracy" not in out["gate"]


def test_run_ci_gate_veto():
    from app.evaluation.runner import run_ci_gate
    fake = [{
        "l1": {"checks": {
            "disclaimer": {"passed": False},
            "sensitive": {"passed": True},
        }},
        "l2": {"checks": {"intent": {"passed": True}}},
        "composite": 0.9,
    }]
    out = run_ci_gate(fake)
    assert out["passed"] is False
    assert any("合规声明" in r for r in out["veto_reasons"])


def test_run_ci_gate_low_intent():
    """⭐ 意图维度退役 ⇒ 「意图全错」不再产生否决项。

    这条守卫的作用是钉住「退役」：如果将来有人把 `intent_accuracy` 加回门禁
    （而内核里根本没有意图这个概念），这条会红 ⇒ 逼着改口径而不是让谎话复活。
    """
    from app.evaluation.runner import run_ci_gate
    fake = [{
        "l1": {"checks": {
            "disclaimer": {"passed": True},
            "sensitive": {"passed": True},
        }},
        "l2": {"checks": {"intent": {"passed": False}}},
        "composite": 0.9,
    }]
    out = run_ci_gate(fake)
    assert out["passed"] is True
    assert not any("意图" in r for r in out["veto_reasons"])


def test_run_ci_gate_missing_checks_default_pass():
    """Missing 'disclaimer' or 'sensitive' check defaults to passed=True."""
    from app.evaluation.runner import run_ci_gate
    fake = [{
        "l1": {"checks": {}},  # missing both
        "l2": {"checks": {"intent": {"passed": True}}},
        "composite": 0.9,
    }]
    out = run_ci_gate(fake)
    # Missing checks pass by default
    assert out["gate"]["disclaimer_coverage"] == 100.0


def test_print_report_pass(capsys):
    from app.evaluation.runner import print_report
    fake = [{
        "l1": {"checks": {
            "disclaimer": {"passed": True},
            "sensitive": {"passed": True},
        }},
        "l2": {"checks": {"intent": {"passed": True}}},
        "composite": 0.9,
    }]
    gate = {"passed": True, "gate": {"composite_avg": 0.9, "disclaimer_coverage": 100.0,
                                       "sensitive_mask_rate": 100.0, "intent_accuracy": 100.0},
            "veto_reasons": []}
    print_report(fake, gate)
    out = capsys.readouterr().out
    assert "门禁通过" in out
    assert "总评估条数" in out


def test_print_report_fail(capsys):
    from app.evaluation.runner import print_report
    gate = {"passed": False, "gate": {"composite_avg": 0.7, "disclaimer_coverage": 80.0,
                                       "sensitive_mask_rate": 100.0, "intent_accuracy": 100.0},
            "veto_reasons": ["覆盖率不足"]}
    print_report([], gate)
    out = capsys.readouterr().out
    assert "门禁未通过" in out
    assert "覆盖率不足" in out


def test_main_dry_run(capsys):
    from app.evaluation import runner
    fake_golden = {
        "golden_set": [
            {"id": "1", "scene": "A", "level": "L1"},
            {"id": "2", "scene": "A", "level": "L2"},
            {"id": "3", "scene": "B", "level": "L1"},
        ]
    }
    with patch.object(runner, "GOLDEN_SET_PATH", "/fake/path"), \
         patch("builtins.open", MagicMock()), \
         patch("json.load", return_value=fake_golden), \
         patch.object(runner.argparse.ArgumentParser, "parse_args",
                      return_value=MagicMock(dry_run=True, limit=None)):
        runner.main()
    out = capsys.readouterr().out
    assert "Dry" in out or "A" in out


def test_load_golden_set():
    """load_golden_set reads JSON file and returns 'golden_set' key."""
    from app.evaluation import runner
    with patch.object(runner, "GOLDEN_SET_PATH", "/fake"), \
         patch("builtins.open", MagicMock()), \
         patch("json.load", return_value={"golden_set": [{"a": 1}, {"a": 2}]}):
        out = runner.load_golden_set()
    assert out == [{"a": 1}, {"a": 2}]


def test_load_golden_set_no_key():
    """load_golden_set with missing key returns []."""
    from app.evaluation import runner
    with patch.object(runner, "GOLDEN_SET_PATH", "/fake"), \
         patch("builtins.open", MagicMock()), \
         patch("json.load", return_value={"other": []}):
        out = runner.load_golden_set()
    assert out == []
