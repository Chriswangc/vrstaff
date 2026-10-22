"""
================================================================
test_office_derivation.py — 虚拟办公室「工作态」推导守卫
================================================================
对应实现: app/tasks/office.py
对应 SPEC: 虚拟办公室实施计划 §目标架构 (1) / §测试与验收

⭐ 本文件守的是**判据**, 不是渲染。判据错了, 界面上"谁在动、谁卡住了"
   全是错的, 而这类错误**不报错** —— 界面照常渲染, 只是骗人。

⚠️ 最重要的一条是 TestWorkStateAnchorConsistency::test_groups_cover_every_status:
   四态分组是状态机之外的**第二份状态名单**。历史上
   "risk.APPROVAL_REQUIRED 与本地档位名单各存一份" 导致静默分叉
   (app/tasks/repo.py:492-496 的注释)。这条守卫让分叉**在加载期就红**。
================================================================
"""

import pytest
from app.tasks.office import (
    WORK_STATE_AWAITING_APPROVAL,
    WORK_STATE_GROUPS,
    WORK_STATE_IDLE,
    WORK_STATE_PRIORITY,
    WORK_STATE_QUEUED,
    WORK_STATE_RUNNING,
    WORK_STATE_UNKNOWN,
    count_by_status,
    derive_work_state,
    pick_current_task,
)
from app.tasks.state_machine import TERMINAL_STATES, TaskStatus


def _t(status: str, **extra) -> dict:
    return {"task_id": extra.get("task_id", "t1"), "status": status, **extra}


# ============================================================
# 一、锚点一致性 —— 最重要的一条
# ============================================================


class TestWorkStateAnchorConsistency:
    """四态分组 vs 状态机: 两份名单必须对得上。"""

    def test_groups_cover_every_status(self):
        """分组 ∪ 终态集 == 全部 TaskStatus。

        ⭐ 状态机新增一个状态而忘了归类时, 这条守卫立刻变红 ——
           而不是等到界面上有人显示成"空闲"。
        """
        grouped = set().union(*WORK_STATE_GROUPS.values())
        terminals = {s.value for s in TERMINAL_STATES}
        assert grouped | terminals == {s.value for s in TaskStatus}, (
            "四态分组与状态机对不上: 状态机新增了状态却没有归类 "
            f"(分组覆盖 {sorted(grouped)}, 终态 {sorted(terminals)})"
        )

    def test_groups_are_disjoint(self):
        """一个状态不能同时属于两组 —— 否则优先级就成了摆设。"""
        seen: set[str] = set()
        for statuses in WORK_STATE_GROUPS.values():
            overlap = seen & statuses
            assert not overlap, f"状态 {sorted(overlap)} 同时属于多组"
            seen |= statuses

    def test_no_terminal_status_in_groups(self):
        """终态不该出现在任何工作态分组里 —— 它已经"结束了"。"""
        terminals = {s.value for s in TERMINAL_STATES}
        grouped = set().union(*WORK_STATE_GROUPS.values())
        assert not (grouped & terminals), f"终态混进了工作态分组: {sorted(grouped & terminals)}"

    def test_priority_covers_all_non_idle_groups(self):
        """优先级序列必须覆盖每个非空闲分组, 否则某个分组永远轮不到当主状态。"""
        for group in WORK_STATE_GROUPS:
            assert group in WORK_STATE_PRIORITY, f"分组 {group} 不在优先级序列里"


# ============================================================
# 二、四态判定
# ============================================================


class TestDeriveWorkState:
    def test_no_tasks_is_idle(self):
        assert derive_work_state([]) == (WORK_STATE_IDLE, 0)

    @pytest.mark.parametrize(
        "status",
        ["EXECUTING", "PLANNING", "VERIFYING"],
    )
    def test_active_statuses_are_running(self, status):
        state, waiting = derive_work_state([_t(status)])
        assert state == WORK_STATE_RUNNING
        assert waiting == 0

    @pytest.mark.parametrize("status", ["PENDING", "PLANNED"])
    def test_queued_statuses(self, status):
        state, waiting = derive_work_state([_t(status)])
        assert state == WORK_STATE_QUEUED
        assert waiting == 0

    def test_waiting_approval_is_its_own_state(self):
        """⭐ 等审批**不是**"在忙" —— 它是卡住了。"""
        state, waiting = derive_work_state([_t("WAITING_APPROVAL")])
        assert state == WORK_STATE_AWAITING_APPROVAL
        assert waiting == 1

    @pytest.mark.parametrize("status", ["DONE", "FAILED", "CANCELLED"])
    def test_terminal_tasks_do_not_make_busy(self, status):
        state, waiting = derive_work_state([_t(status)])
        assert state == WORK_STATE_IDLE
        assert waiting == 0

    def test_unknown_status_yields_unknown_not_idle(self):
        """⭐ 认不出的状态不能被静默忽略 —— 那样会显示成"空闲"。"""
        state, _ = derive_work_state([_t("SOMETHING_NEW")])
        assert state == WORK_STATE_UNKNOWN

    def test_missing_status_yields_unknown(self):
        state, _ = derive_work_state([{"task_id": "t1"}])
        assert state == WORK_STATE_UNKNOWN


# ============================================================
# 三、⭐ 多任务时的优先级 + 独立计数 (R3.1)
# ============================================================


class TestMultiTaskDerivation:
    def test_running_wins_over_waiting_approval(self):
        """主状态优先级: 在动 > 卡着 > 排队。"""
        state, waiting = derive_work_state([_t("WAITING_APPROVAL"), _t("EXECUTING")])
        assert state == WORK_STATE_RUNNING
        assert waiting == 1, "等审批计数**不能**被主状态吞掉"

    def test_waiting_approval_wins_over_queued(self):
        state, waiting = derive_work_state([_t("PENDING"), _t("WAITING_APPROVAL")])
        assert state == WORK_STATE_AWAITING_APPROVAL
        assert waiting == 1

    def test_waiting_count_is_independent_of_main_state(self):
        """⭐ 一个既在执行、又有两个任务等人批的员工:
        主状态是"执行中", 但等审批计数必须仍然是 2。
        这正是 R3.1 决策的落点 —— 两件事不互相吞。
        """
        tasks = [
            _t("EXECUTING", task_id="a"),
            _t("WAITING_APPROVAL", task_id="b"),
            _t("WAITING_APPROVAL", task_id="c"),
            _t("PENDING", task_id="d"),
        ]
        state, waiting = derive_work_state(tasks)
        assert state == WORK_STATE_RUNNING
        assert waiting == 2

    def test_many_queued_still_queued(self):
        tasks = [_t("PENDING", task_id=str(i)) for i in range(5)]
        state, waiting = derive_work_state(tasks)
        assert state == WORK_STATE_QUEUED
        assert waiting == 0


# ============================================================
# 四、当前任务选取
# ============================================================


class TestPickCurrentTask:
    def test_none_when_empty(self):
        assert pick_current_task([]) is None

    def test_none_when_all_terminal(self):
        assert pick_current_task([_t("DONE"), _t("FAILED")]) is None

    def test_picks_most_recently_updated(self):
        tasks = [
            _t("EXECUTING", task_id="old", updated_at="2026-01-01T00:00:00"),
            _t("PENDING", task_id="new", updated_at="2026-10-01T00:00:00"),
        ]
        assert pick_current_task(tasks)["task_id"] == "new"

    def test_falls_back_to_created_at(self):
        tasks = [
            _t("EXECUTING", task_id="a", created_at="2026-01-01T00:00:00"),
            _t("PENDING", task_id="b", created_at="2026-10-01T00:00:00"),
        ]
        assert pick_current_task(tasks)["task_id"] == "b"

    def test_ignores_terminal_even_if_newer(self):
        tasks = [
            _t("EXECUTING", task_id="live", updated_at="2026-01-01T00:00:00"),
            _t("DONE", task_id="finished", updated_at="2026-10-01T00:00:00"),
        ]
        assert pick_current_task(tasks)["task_id"] == "live"

    def test_treats_dirty_status_name_as_terminal(self):
        # ⭐ 脏状态名(旧库残留 / 人工改库)归一后必须与主状态口径一致。
        #   口径分裂的后果是**自相矛盾**: derive_work_state 会把小写 "done"
        #   归一成终态 → 主状态"空闲", 而选当前任务时若直接比字符串,
        #   这条已完成的任务就会以"在办"的身份出现在卡片上。
        tasks = [
            _t("EXECUTING", task_id="live", updated_at="2026-01-01T00:00:00"),
            _t("done", task_id="finished", updated_at="2026-10-01T00:00:00"),
        ]
        assert pick_current_task(tasks)["task_id"] == "live"


# ============================================================
# 五、状态计数
# ============================================================


class TestCountByStatus:
    def test_counts(self):
        tasks = [_t("EXECUTING"), _t("EXECUTING"), _t("PENDING")]
        assert count_by_status(tasks) == {"EXECUTING": 2, "PENDING": 1}

    def test_empty(self):
        assert count_by_status([]) == {}

    def test_missing_status_skipped(self):
        assert count_by_status([{"task_id": "x"}]) == {}
