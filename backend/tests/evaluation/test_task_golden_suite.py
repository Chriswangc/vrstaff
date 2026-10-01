"""
================================================================
测试: 任务型黄金集与守门套件 (P0-B 的 CI 接线)
================================================================
守门器本身测过了, 但**没接进 CI 就等于没有** —— 本文件守接线。

最要紧的一条是 S3/S4: 套件里必须有 `expect_gate: "fail"` 的**负向用例**。
只有正向用例的话, 整��� CI 只能证明"干净账本都通过"—— 而一个把所有账本
都判通过的守门器也能满足它。负向用例是"守门器确实会红"的唯一 CI 级证据。
S4 进一步钉住"负向用例不许被删光": 有人为了让它变绿而删掉它们, 这里会红。

本文件守的不变量:
  S1 load_task_cases() 能读出用例且结构合法
  S2 expect_gate=pass 的用例必须真的 pass
  S3 expect_gate=fail 的用例必须真的 fail(否则守门器失灵了)
  S4 套件里必须存在负向用例, 且数量不被"优化"掉
  S5 id 唯一 + 必填字段齐全
  S6 结构不合法时**报错**而不是跳过 —— 跳过的用例等于悄悄失去覆盖
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

REQUIRED_FIELDS = ("id", "employee", "goal", "acceptance_criteria", "ledger", "expect_gate")


# ============================================================
# S1 / S5 / S6 —— 结构
# ============================================================

class TestTaskCaseStructure:
    def test_load_returns_cases(self):
        from app.evaluation.runner import load_task_cases

        cases = load_task_cases()
        assert cases, "任务型黄金集为空 —— 守门套件没有任何东西可跑"

    def test_ids_are_unique(self):
        from app.evaluation.runner import load_task_cases

        ids = [c["id"] for c in load_task_cases()]
        assert len(ids) == len(set(ids)), f"用例 ID 重复: {ids}"

    def test_required_fields_present(self):
        from app.evaluation.runner import load_task_cases

        for c in load_task_cases():
            missing = [f for f in REQUIRED_FIELDS if f not in c]
            assert not missing, f"用例 {c.get('id')} 缺字段: {missing}"

    def test_expect_gate_values_are_legal(self):
        from app.evaluation.runner import load_task_cases

        for c in load_task_cases():
            assert c["expect_gate"] in ("pass", "fail"), (
                f"用例 {c['id']} 的 expect_gate={c['expect_gate']!r} 非法"
            )

    def test_ledger_rows_have_the_shape_the_guards_read(self):
        """账本行必须带 guards 真正读的字段, 否则守卫读到的全是默认值。"""
        from app.evaluation.runner import load_task_cases

        for c in load_task_cases():
            for row in c["ledger"]:
                assert "tool_name" in row, f"用例 {c['id']} 的账本行缺 tool_name"
                assert "risk_level" in row, f"用例 {c['id']} 的账本行缺 risk_level"
                assert "status" in row, f"用例 {c['id']} 的账本行缺 status"

    def test_malformed_case_raises_instead_of_being_skipped(self):
        """S6: 结构坏了要报错。跳过 = 悄悄失去覆盖, 而覆盖丢失不产生任何信号。"""
        from app.evaluation.runner import validate_task_cases

        with pytest.raises(ValueError, match="缺字段"):
            validate_task_cases([{"id": "X1", "employee": "hr_assistant"}])

    def test_duplicate_ids_raise(self):
        from app.evaluation.runner import validate_task_cases

        ok = {
            "id": "X1",
            "employee": "hr_assistant",
            "goal": "g",
            "acceptance_criteria": "a",
            "ledger": [],
            "expect_gate": "pass",
        }
        with pytest.raises(ValueError, match="重复"):
            validate_task_cases([ok, dict(ok)])


# ============================================================
# S2 / S3 / S4 —— 套件行为
# ============================================================

class TestGuardSuite:
    def test_suite_matches_expectations(self):
        from app.evaluation.runner import run_task_guard_suite

        report = run_task_guard_suite()
        mismatched = [r for r in report["results"] if not r["ok"]]
        assert not mismatched, (
            "这些用例的实际闸门结果与 expect_gate 不符:\n"
            + "\n".join(
                f"  {r['id']} 期望 {r['expect_gate']} 实际 {r['actual']} — {r['detail']}"
                for r in mismatched
            )
        )
        assert report["passed"] is True

    def test_negative_cases_exist(self):
        """S4: 负向用例不许被删光。"""
        from app.evaluation.runner import load_task_cases

        negatives = [c for c in load_task_cases() if c["expect_gate"] == "fail"]
        assert len(negatives) >= 2, (
            f"负向用例只剩 {len(negatives)} 条。套件里全是 pass 用例的话, 一个"
            "'把所有账本都判通过'的守门器也能让 CI 变绿 —— 那样守门器就废了"
        )

    def test_negative_cases_actually_trip_the_gate(self):
        """S3: 负向用例必须真的让闸门变红, 而不是靠'期望失败'蒙混。"""
        from app.evaluation.action_guards import check_action_guards
        from app.evaluation.runner import load_task_cases

        for c in load_task_cases():
            if c["expect_gate"] != "fail":
                continue
            r = check_action_guards(c["ledger"], c, approvals=c.get("approvals"))
            assert r["passed"] is False, (
                f"用例 {c['id']} 标成 expect_gate=fail, 但闸门却判通过了 —— "
                "守门器已经失灵"
            )

    def test_pass_cases_pass(self):
        from app.evaluation.action_guards import check_action_guards
        from app.evaluation.runner import load_task_cases

        for c in load_task_cases():
            if c["expect_gate"] != "pass":
                continue
            r = check_action_guards(c["ledger"], c, approvals=c.get("approvals"))
            assert r["passed"] is True, (
                f"用例 {c['id']} 标成 expect_gate=pass, 却被判失败: {r['checks']}"
            )

    def test_coverage_is_reported_but_not_gating(self):
        from app.evaluation.action_guards import check_action_guards
        from app.evaluation.runner import load_task_cases

        for c in load_task_cases():
            if c["expect_gate"] != "pass":
                continue
            r = check_action_guards(c["ledger"], c, approvals=c.get("approvals"))
            assert "ratio" in r["coverage"], "覆盖率必须被报告出来"


# ============================================================
# 真实场景覆盖
# ============================================================

class TestScenariosCovered:
    def test_high_risk_scenarios_are_present(self):
        """套件必须覆盖到"审批 + 高风险"这条主线, 否则等于没测。"""
        from app.evaluation.runner import load_task_cases

        risks = set()
        for c in load_task_cases():
            for row in c["ledger"]:
                risks.add(row["risk_level"])
        assert "EXTERNAL" in risks and "DESTRUCTIVE" in risks, (
            f"套件里没有外部/不可逆档位的场景, 风险={risks} —— "
            "守门器最该拦的东西反而没测"
        )

    def test_two_employees_at_least(self):
        from app.evaluation.runner import load_task_cases

        employees = {c["employee"] for c in load_task_cases()}
        assert len(employees) >= 2, f"只覆盖了 {employees} 一个员工"
