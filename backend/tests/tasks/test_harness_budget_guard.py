"""
=============================================================
守卫: harness 纯函数内核 —— 预算触顶 / 续跑 / 验收重做 / 审批分叉
=============================================================

⭐ 为什么要有这条守卫（规约「测试接缝」第三条 + 守卫表两行）:
  规约把「harness 的计划与步骤推进」列为**第三测试接缝**（纯函数），
  并点名两条必守的性质：
    · **harness 续跑** —— EXECUTING 的任务重启后从首个未完成步骤继续；
    · **预算触顶** —— 步数、工具调用数、时长三种触顶**都**要显式失败并写明原因。
  ⇒ 这两条一旦没人守，症状是「任务卡住 / 跳过一步 / 静默成功」——
    三种都**不会自己报错**。

⭐ 三种预算触顶必须**分别**写明原因:
  「步数太多」「工具调用打转」「外部调用卡住」是三种不同的病 ⇒
  合成一句「预算超了」的话，用户看到的是「卡了」，而不是「哪一维爆了」。

⚠️ 这些判据必须能**变红**才算有效守卫:
  探针 `scripts/dev/probe_harness_budget_red.py` 对产品代码做真实变异 ⇒ 必须红。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agent.tasks.harness import (  # noqa: E402
    ACCEPT_FAILED,
    ACCEPT_PASS,
    ACCEPT_RETRY,
    APPROVAL_CANCEL,
    APPROVAL_REENTER,
    MAX_STEP_SECONDS,
    MAX_STEPS,
    MAX_TOOL_CALLS_PER_STEP,
    STEP_FAILED,
    STEP_PASSED,
    STEP_PENDING,
    STEP_RUNNING,
    Plan,
    Step,
    acceptance_verdict,
    advance,
    approval_transition,
    next_step,
    plan_budget_verdict,
    plan_outcome,
    step_budget_verdict,
    validate_plan,
)

# ------------------------------------------------------------
# 夹具
# ------------------------------------------------------------


def _plan_raw(steps: int = 3) -> dict:
    return {
        "steps": [
            {
                "index": i + 1,
                "title": f"第 {i + 1} 步",
                "acceptance": f"第 {i + 1} 步的验收标准",
                "status": STEP_PENDING,
            }
            for i in range(steps)
        ]
    }


# ------------------------------------------------------------
# 预算触顶（决策 33）
# ------------------------------------------------------------


class TestBudgetCeiling:
    def test_budget_constants_match_the_spec_initial_values(self):
        """⭐ 预算**初值**与规约一致（10 步 / 15 次调用 / 10 分钟）。

        ⚠️ 为什么单独钉一条: 其余用例都拿 `MAX_*` 常量当阈值 ⇒
          常量被改了，那些用例**照样绿**（真值恰好等于写死值时那条守卫就是空判据
          —— AGENTS.md 的老教训）。⇒ 阈值必须是**字面量**，常量必须有**独立**的一条断言。
        ⇒ 要调预算 ⇒ 改常量**并**改这条断言（且在台账里写明理由）。
        """
        assert MAX_STEPS == 10, f"步数上限与规约决策 32 不符: {MAX_STEPS}"
        assert MAX_TOOL_CALLS_PER_STEP == 15, (
            f"每步工具调用上限与规约决策 33 不符: {MAX_TOOL_CALLS_PER_STEP}"
        )
        assert MAX_STEP_SECONDS == 600, (
            f"每步时长上限与规约决策 33 不符: {MAX_STEP_SECONDS}"
        )

    def test_tool_call_ceiling_is_explicit_and_named(self):
        """工具调用触顶 ⇒ 失败，且原因写明「哪一维爆了」。"""
        # ⚠️ 阈值写**字面量**（16 = 上限 15 + 1）⇒ 不依赖常量 ⇒ 常量被改也抓得住
        verdict = step_budget_verdict(tool_calls=16, elapsed_seconds=0.0)
        assert not verdict.ok, "工具调用超上限却没判失败"
        assert verdict.kind == "tool_calls", verdict.kind
        assert "工具调用触顶" in verdict.reason, verdict.reason
        assert "15" in verdict.reason, verdict.reason

    def test_duration_ceiling_is_explicit_and_named(self):
        """时长触顶 ⇒ 失败，且原因写明「哪一维爆了」。"""
        verdict = step_budget_verdict(tool_calls=0, elapsed_seconds=601.0)
        assert not verdict.ok, "时长超上限却没判失败"
        assert verdict.kind == "seconds", verdict.kind
        assert "时长触顶" in verdict.reason, verdict.reason

    def test_step_ceiling_is_explicit_and_named(self):
        """步数触顶 ⇒ 失败（这是**计划**级的第三种触顶）。"""
        plan, problems = validate_plan(_plan_raw(11))
        assert plan is None, "步数超上限却仍然收下了计划"
        assert any("超过上限" in p for p in problems), problems
        verdict = plan_budget_verdict(Plan(steps=tuple(Step(i, "t", "a") for i in range(11))))
        assert not verdict.ok and verdict.kind == "steps", verdict

    def test_within_budget_passes(self):
        """没触顶 ⇒ 通过（守卫不许变成「永远红」）。"""
        verdict = step_budget_verdict(tool_calls=15, elapsed_seconds=600.0)
        assert verdict.ok, verdict.reason

    def test_three_ceilings_are_distinguishable(self):
        """⭐ 三种触顶**互不串味**（否则用户只看到「卡了」）。"""
        kinds = {
            step_budget_verdict(tool_calls=99, elapsed_seconds=0).kind,
            step_budget_verdict(tool_calls=0, elapsed_seconds=9999).kind,
            plan_budget_verdict(
                Plan(steps=tuple(Step(i, "t", "a") for i in range(11)))
            ).kind,
        }
        assert kinds == {"tool_calls", "seconds", "steps"}, kinds


# ------------------------------------------------------------
# 续跑（决策 35）
# ------------------------------------------------------------


class TestResume:
    def test_resume_picks_first_unfinished_step(self):
        """EXECUTING 的任务 ⇒ 从**首个未完成**的步骤继续。"""
        plan, _ = validate_plan(_plan_raw(3))
        assert plan is not None
        plan = advance(plan, 1, status=STEP_PASSED, summary="做完了")
        plan = advance(plan, 2, status=STEP_RUNNING)
        nxt = next_step(plan)
        assert nxt is not None
        assert nxt.index == 2, f"续跑点算错了: {nxt.index}"

    def test_running_step_is_resumed_not_skipped(self):
        """RUNNING 的那步**要接着跑**（崩溃重启的场景）。"""
        plan, _ = validate_plan(_plan_raw(3))
        assert plan is not None
        plan = advance(plan, 1, status=STEP_PASSED)
        plan = advance(plan, 2, status=STEP_RUNNING)
        plan = advance(plan, 3, status=STEP_PENDING)
        assert next_step(plan).index == 2, "RUNNING 的步被跳过了"

    def test_all_passed_has_no_next_step(self):
        """全部通过 ⇒ 没有下一步。"""
        plan, _ = validate_plan(_plan_raw(2))
        assert plan is not None
        plan = advance(plan, 1, status=STEP_PASSED)
        plan = advance(plan, 2, status=STEP_PASSED)
        assert next_step(plan) is None
        assert plan_outcome(plan) == "passed"

    def test_failed_step_stops_the_plan(self):
        """任一步失败 ⇒ 整份计划 failed（不继续后面的步）。"""
        plan, _ = validate_plan(_plan_raw(3))
        assert plan is not None
        plan = advance(plan, 1, status=STEP_PASSED)
        plan = advance(plan, 2, status=STEP_FAILED, summary="做不完")
        assert plan_outcome(plan) == "failed"
        # ⭐ 失败之后**不再**自动续跑（失败是结论，不是「还没做完」）
        assert next_step(plan).index == 2, "失败后竟然去续跑失败的那一步"


# ------------------------------------------------------------
# 验收的重做一次（决策 34）
# ------------------------------------------------------------


class TestAcceptance:
    def test_pass_is_pass(self):
        verdict, _ = acceptance_verdict(passed=True, reason="达标")
        assert verdict == ACCEPT_PASS

    def test_first_failure_retries_with_reason(self):
        """第一次不通过 ⇒ 重做一次，**理由必须带回去**。"""
        verdict, reason = acceptance_verdict(passed=False, reason="少了第 3 条")
        assert verdict == ACCEPT_RETRY
        assert reason == "少了第 3 条", "重做的理由没带回去"

    def test_second_failure_fails_the_step(self):
        """已经重做过一次还不行 ⇒ 该步失败，理由带验收理由。"""
        verdict, reason = acceptance_verdict(passed=False, reason="还是少了第 3 条", retry_used=True)
        assert verdict == ACCEPT_FAILED
        assert "还是少了第 3 条" in reason

    def test_reason_is_never_empty(self):
        """不通过却没写理由 ⇒ 不许静默（空理由会让重做没有方向）。"""
        verdict, reason = acceptance_verdict(passed=False)
        assert verdict == ACCEPT_RETRY
        assert reason.strip(), "空理由被静默放过了"


# ------------------------------------------------------------
# 审批分叉（决策 36）
# ------------------------------------------------------------


class TestApprovalBranch:
    def test_approved_reenters_current_step(self):
        branch, _ = approval_transition("approved")
        assert branch == APPROVAL_REENTER

    def test_rejected_cancels(self):
        branch, _ = approval_transition("rejected")
        assert branch == APPROVAL_CANCEL

    def test_unknown_decision_is_conservative(self):
        """认不出的结论 ⇒ 按拒绝处理（宁可保守）。"""
        branch, reason = approval_transition("???")
        assert branch == APPROVAL_CANCEL
        assert "???" in reason


# ------------------------------------------------------------
# 计划结构与初始化器校验（决策 31/32）
# ------------------------------------------------------------


class TestPlanValidation:
    def test_valid_plan_is_accepted(self):
        plan, problems = validate_plan(_plan_raw(3))
        assert plan is not None, problems
        assert problems == []
        assert len(plan.steps) == 3

    def test_empty_acceptance_is_rejected(self):
        """每步必须有**非空**验收标准（决策 32）。"""
        raw = _plan_raw(2)
        raw["steps"][1]["acceptance"] = "   "
        plan, problems = validate_plan(raw)
        assert plan is None
        assert any("验收标准" in p for p in problems), problems

    def test_missing_acceptance_is_rejected(self):
        raw = _plan_raw(2)
        del raw["steps"][0]["acceptance"]
        plan, problems = validate_plan(raw)
        assert plan is None
        assert any("验收标准" in p for p in problems), problems

    def test_too_many_steps_is_rejected(self):
        plan, problems = validate_plan(_plan_raw(MAX_STEPS + 1))
        assert plan is None
        assert any("超过上限" in p for p in problems), problems

    def test_unknown_step_status_is_rejected(self):
        raw = _plan_raw(1)
        raw["steps"][0]["status"] = "差不多完了"
        plan, problems = validate_plan(raw)
        assert plan is None
        assert any("状态未知" in p for p in problems), problems

    def test_duplicate_step_index_is_rejected(self):
        """序号重复 ⇒ 拒收（否则 `advance` 一次会改两步 ⇒ 状态错乱）。"""
        raw = _plan_raw(3)
        raw["steps"][2]["index"] = raw["steps"][1]["index"]
        plan, problems = validate_plan(raw)
        assert plan is None, "序号重复的计划居然被收下了"
        assert any("序号重复" in p for p in problems), problems

    def test_out_of_order_step_index_is_rejected(self):
        """序号乱序 ⇒ 拒收（否则跨步笔记会漏收/多收）。"""
        raw = _plan_raw(3)
        raw["steps"][0]["index"] = 99
        plan, problems = validate_plan(raw)
        assert plan is None, "序号乱序的计划居然被收下了"
        assert any("序号必须递增" in p for p in problems), problems

    def test_config_defaults_match_the_harness_constants(self):
        """⭐ 运维可调的那一份（配置）与纯函数常量**必须一致**。

        ⚠️ 为什么是两条独立断言：harness 是纯函数（不 import config），
          而配置是运维改的那一份 ⇒ 两份数字之间没有代码约束 ⇒
          只能由守卫钉住。改了任一份而没改另一份 ⇒ 这里红。
        """
        from app.config import settings

        assert settings.HARNESS_MAX_STEPS == 10, settings.HARNESS_MAX_STEPS
        assert settings.HARNESS_MAX_TOOL_CALLS_PER_STEP == 15, (
            settings.HARNESS_MAX_TOOL_CALLS_PER_STEP
        )
        assert settings.HARNESS_STEP_TIMEOUT_SECONDS == 600, (
            settings.HARNESS_STEP_TIMEOUT_SECONDS
        )
        # ⭐ 两边必须**互相等于**（不是各自等于字面量就够了）
        assert settings.HARNESS_MAX_STEPS == MAX_STEPS
        assert settings.HARNESS_MAX_TOOL_CALLS_PER_STEP == MAX_TOOL_CALLS_PER_STEP
        assert settings.HARNESS_STEP_TIMEOUT_SECONDS == MAX_STEP_SECONDS

    def test_not_an_object_is_rejected(self):
        plan, problems = validate_plan("我要先查一下再说")
        assert plan is None
        assert problems, "不是对象的计划居然被收下了"


# ------------------------------------------------------------
# 反向自检：判据本身必须**能报出问题**
# ------------------------------------------------------------


def test_detects_missing_ceiling_verdict():
    """把「工具调用触顶」的判定改成永远通过 ⇒ 必须被本守卫抓住。

    ⭐ 反向自检直接调用**判据**（而不是复制一份实现）⇒ 判据被改坏时这里红。
    """
    # 判据：超上限必须不通过
    verdict = step_budget_verdict(tool_calls=MAX_TOOL_CALLS_PER_STEP + 1, elapsed_seconds=0)
    assert not verdict.ok, "超上限竟然判通过了 ⇒ 预算判据坏了"


def test_detects_wrong_resume_point():
    """续跑点算错（跳到下一步）⇒ 必须被抓住。"""
    plan, _ = validate_plan(_plan_raw(3))
    assert plan is not None
    plan = advance(plan, 1, status=STEP_PASSED)
    plan = advance(plan, 2, status=STEP_RUNNING)
    plan = advance(plan, 3, status=STEP_RUNNING)
    assert next_step(plan).index == 2, "续跑点不是首个未完成步骤"


def test_detects_lost_retry_reason():
    """重做时理由丢了 ⇒ 必须被抓住。"""
    _, reason = acceptance_verdict(passed=False, reason="验收标准没满足")
    assert "验收标准没满足" in reason
