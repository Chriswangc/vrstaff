"""
================================================================
test_office_endpoint.py — 虚拟办公室「工作态」语义守卫（切片 1 纯函数化）
================================================================
对应实现: app/tasks/office.py（纯函数层）+ app/api/tasks.py::_office_employee_payload
对应 SPEC: 虚拟办公室实施计划 §目标架构 (1) / §测试与验收

⭐⭐⭐ 为什么这个文件在切片 1 被**改写**而不是删掉
--------------------------------------------------
切片 1 决策 71: 被停用的功能**显式返回 503 + 迁移标记**
⇒ `GET /api/office` 与 `GET /api/office/{employee_id}` 现在恒 503
⇒ 任何走 HTTP 的办公室断言都会变成"断言 503"—— 那是**停用闸门**的活,
   ⭐ 切片 4 起停用闸门机制已彻底摘除 ⇒ 端点一律先走鉴权；
   「闸门不许复活」由 `tests/test_migration_gate_retired_guard.py` 守。

但这个文件守的是**活着的**语义（办公室降级语义在承重墙清单里）:
  - 端点通了但把"查询失败"显示成"全员空闲" —— 那是**骗人**, 不是功能。
  - 端点通了但把"等审批"显示成"在忙" —— 那是**误导**, 不是功能。
⇒ 这些语义**住在纯函数里**, 不住在 HTTP 里 ⇒ 改写成**直接测函数**的守卫,
   断言一条不减, 只是不再经过 HTTP。

📌 原文件 → 新文件的逐条对照（语义断言一条没丢）
--------------------------------------------------
| 原用例（HTTP）                              | 现在（纯函数）                                    | 处置 |
|--------------------------------------------|--------------------------------------------------|------|
| test_requires_auth                          | —                                                | 删（503 由迁移闸门守卫） |
| test_lists_all_six_employees_on_empty_db    | —                                                | 删（名册端点切片 2 恢复） |
| test_employee_fields_present                 | —                                                | 删（HTTP 形状） |
| test_sorted_by_employee_id                  | —                                                | 删（排序是端点层的事） |
| test_viewer_can_read                        | —                                                | 删（鉴权由迁移闸门守卫） |
| test_empty_db_all_idle                      | 同名（判据层）                                    | 改写 |
| test_queued_task_is_queued                  | 同名                                              | 改写 |
| test_executing_task_is_running              | 同名                                              | 改写 |
| test_waiting_approval_task_is_its_own_state | 同名                                              | 改写 |
| test_terminal_task_is_idle                  | 同名                                              | 改写 |
| test_waiting_approval_count_is_independent  | 同名                                              | 改写 |
| test_current_task_is_the_most_recently_updated | 同名                                           | 改写 |
| test_active_task_count                      | 同名                                              | 改写 |
| test_stats_present_for_employee_without_tasks | 同名                                            | 改写 |
| test_degraded_stats_yield_unknown_not_idle  | 同名                                              | 改写 |
| test_degraded_active_tasks_yield_unknown   | 同名                                              | 改写 |
| test_healthy_response_is_not_degraded       | 同名                                              | 改写 |
| test_unknown_employee_is_404                | —                                                | 删（HTTP 形状） |
| test_detail_has_expected_sections           | —                                                | 删（HTTP 形状） |
| test_detail_requires_auth                   | —                                                | 删（鉴权由迁移闸门守卫） |
| test_detail_lists_actions_across_tasks      | —                                                | 删（HTTP 形状） |
| test_no_inflight_claim_in_payload           | 同名（打在 payload 上）                            | 改写 |
| test_last_action_is_null_when_never_acted  | 同名（打在 payload 上）                            | 改写 |

⚠️ **用例名一律沿用原名** —— 变异实测快照（7X∪8Y 合并证据集）是**按用例名**
   记账的 ⇒ 改名会让"这条用例已被证明过"的证据当场失效（清单守卫 R5 会红）。
================================================================
"""

from app.tasks.office import (
    WORK_STATE_AWAITING_APPROVAL,
    WORK_STATE_GROUPS,
    WORK_STATE_IDLE,
    WORK_STATE_QUEUED,
    WORK_STATE_RUNNING,
    WORK_STATE_UNKNOWN,
    derive_work_state,
    derive_work_state_from_counts,
    pick_current_task,
)
from app.tasks.state_machine import TERMINAL_STATES, TaskStatus

# ============================================================
# 夹具 / 小工具
# ============================================================


def _t(status: str, **extra) -> dict:
    """一条任务行（纯函数层只需要 status 字段）。"""
    return {"task_id": extra.get("task_id", "t1"), "status": status, **extra}


def _spec():
    """拿一个员工 spec（名册注册表里的任意一个）。

    ⚠️ 切片 1: 名册的唯一真相源是**领域包** ⇒ 指向 `app/packs/employees.py`
       （包 → 名册视图的只读派生）；旧的 `app/domain/employees.py`
       （Python 岗位档案）随旧编排删除。
    """
    from app.packs.employees import load_employees

    specs = load_employees()
    assert specs, "员工注册表读不出来 ⇒ 前置条件不成立"
    return specs["hr_assistant"]


def _payload(**overrides):
    """调 `_office_employee_payload`（**直接调函数**, 不经 HTTP）。

    ⚠️ 为什么可以直接调: 它是**纯函数**（全部入参显式传进来, 不读全局）,
       而"办公室降级 ⇒ unknown"这条语义**就住在它里面**
       (`stats_available=False` 那个分支)。
    """
    from app.api.tasks import _office_employee_payload

    kwargs = {
        "active_tasks": [],
        "status_counts": {},
        "last_action": None,
        "stats": None,
        "capabilities": [],
        "stats_available": True,
    }
    kwargs.update(overrides)
    return _office_employee_payload(_spec(), **kwargs)


# ============================================================
# 一、⭐ 四态映射（判据层）
# ============================================================


class TestWorkStateMapping:
    def test_empty_db_all_idle(self):
        """空 ⇒ idle（"算出来是空闲"必须与"算不出来"可区分）。"""
        assert derive_work_state([]) == (WORK_STATE_IDLE, 0)

    def test_queued_task_is_queued(self):
        assert derive_work_state([_t("PENDING")]) == (WORK_STATE_QUEUED, 0)

    def test_executing_task_is_running(self):
        assert derive_work_state([_t("EXECUTING")]) == (WORK_STATE_RUNNING, 0)

    def test_waiting_approval_task_is_its_own_state(self):
        """⭐ 等审批**不是**"在忙" —— 它是卡住了。

        ⚠️ 顺带钉住主状态优先级: 在动 > 卡着 > 排队。
        """
        state, waiting = derive_work_state([_t("WAITING_APPROVAL")])
        assert state == WORK_STATE_AWAITING_APPROVAL
        assert state != WORK_STATE_RUNNING, "等审批被说成了在执行"
        assert waiting == 1

        state, _ = derive_work_state(
            [_t("WAITING_APPROVAL"), _t("EXECUTING"), _t("PENDING")]
        )
        assert state == WORK_STATE_RUNNING, "主状态优先级坏了: 卡着/排队压过了在动"

    def test_terminal_task_is_idle(self):
        """终态不参与忙闲判定。"""
        for terminal in ("DONE", "FAILED", "CANCELLED"):
            assert derive_work_state([_t(terminal)]) == (WORK_STATE_IDLE, 0)

    def test_waiting_approval_count_is_independent(self):
        """⭐ 主状态是"执行中", 但等审批计数仍然是 1 —— 两件事不互相吞。"""
        tasks = [_t("EXECUTING", task_id="a"), _t("WAITING_APPROVAL", task_id="b")]
        state, waiting = derive_work_state(tasks)
        assert state == WORK_STATE_RUNNING
        assert waiting == 1, "等审批计数被主状态吞掉了"

        # ⭐ 同一件事在 payload 层也是同一口径(办公室端点的载荷)。
        payload = _payload(status_counts={"EXECUTING": 1, "WAITING_APPROVAL": 2})
        assert payload["work_state"] == WORK_STATE_RUNNING
        assert payload["waiting_approval_count"] == 2

    def test_current_task_is_the_most_recently_updated(self):
        """当前任务 = 最近有更新的那个非终态任务。"""
        tasks = [
            _t("EXECUTING", task_id="old", updated_at="2026-01-01T00:00:00"),
            _t("PENDING", task_id="new", updated_at="2026-10-01T00:00:00"),
        ]
        current = pick_current_task(tasks)
        assert current is not None
        assert current["task_id"] == "new"
        assert current["status"] == "PENDING"

        # 没有可挑的 ⇒ None（不是一行垃圾数据）。
        assert pick_current_task([]) is None
        assert pick_current_task([_t("DONE"), _t("FAILED")]) is None

    def test_active_task_count(self):
        """⭐⭐ active_task_count 来自**聚合计数**, 不受 limit 影响。

        取任务行时 limit=50 ⇒ 60 条非终态任务时, 旧实现给 50。
        ⇒ 这里用 60 条把上限顶穿。
        """
        payload = _payload(status_counts={"PENDING": 60})
        assert payload["active_task_count"] == 60, (
            f"active_task_count 必须是聚合计数 60, 实际 {payload['active_task_count']!r} "
            "⇒ 它被 limit 封顶了"
        )

    def test_stats_present_for_employee_without_tasks(self):
        """没有任务 ≠ 没有数据 —— 统计是**真的** 0, 且必须带窗口天数。

        ⭐ 8-P: 窗口是后端的真相源(repo.EMPLOYEE_STATS_WINDOW_DAYS), 前端两个
        渲染点据此显示"N 日完成/失败"。少了这个字段, 前端要么写死窗口
        (界面许诺了做不到的事), 要么干脆不显示(算得出来却不显示)。
        """
        from app.api.tasks import _empty_employee_stats

        stats = _empty_employee_stats()
        assert stats["active"] == 0
        assert stats["done_7d"] == 0
        assert stats["failed_7d"] == 0
        assert "window_days" in stats, "兜底 stats 少了 window_days ⇒ 前端只能写死窗口"


# ============================================================
# 二、⭐⭐ 降级: 失败 ≠ 全员空闲（设计纪律 #3，承重墙）
# ============================================================


class TestDegradationIsNotIdle:
    def test_degraded_stats_yield_unknown_not_idle(self):
        """⭐⭐ 统计查询失败时, work_state 必须是 "unknown", **不能**是 "idle"。

        这是整个方案里最容易漏的一处: 一次数据库故障显示成"六个人都没在干活"
        正是"降级把故障伪装成正常"。
        """
        payload = _payload(stats_available=False, stats=None)
        assert payload["work_state"] == WORK_STATE_UNKNOWN, (
            f"降级后应显示状态未知, 实际 {payload['work_state']!r}"
        )
        assert payload["work_state"] != WORK_STATE_IDLE
        assert payload["stats"] is None, "降级时 stats 必须是 null(表示取不到), 不是 {0,0,0}"

    def test_degraded_active_tasks_yield_unknown(self):
        """⭐⭐ 认不出的状态不能被静默忽略 —— 那样会显示成"空闲"。"""
        state, _ = derive_work_state([_t("SOMETHING_NEW")])
        assert state == WORK_STATE_UNKNOWN

        # 状态字段整个缺失 ⇒ 同样不许被当成"空闲"。
        state, _ = derive_work_state([{"task_id": "t1"}])
        assert state == WORK_STATE_UNKNOWN

    def test_healthy_response_is_not_degraded(self):
        """⭐ 正对照: 判据可信时按判据给结论(不是恒 unknown)。"""
        payload = _payload(
            stats_available=True,
            status_counts={"EXECUTING": 1},
            stats={"active": 1, "done_7d": 0, "failed_7d": 0, "window_days": 7},
        )
        assert payload["work_state"] == WORK_STATE_RUNNING
        assert payload["stats"] is not None


# ============================================================
# 三、⭐ payload 层的计数口径（真总数, 不是页长）
# ============================================================


class TestPayloadCounting:
    def test_two_entries_agree_on_the_same_input(self):
        """⭐⭐ 任务行入口与聚合计数入口必须给出**同一个答案**。

        名册拿不到任务行(只有聚合计数), 办公室拿得到行 ⇒ 两个入口各写一套
        推导 = 迟早漂(8-U 实测: 名册把"等审批"的人算成"在忙")。
        """
        for statuses in (
            [],
            ["PENDING"],
            ["EXECUTING"],
            ["WAITING_APPROVAL"],
            ["EXECUTING", "WAITING_APPROVAL"],
            ["PLANNED", "PENDING"],
            ["DONE", "EXECUTING"],
        ):
            rows = [_t(s) for s in statuses]
            counts: dict[str, int] = {}
            for s in statuses:
                counts[s] = counts.get(s, 0) + 1
            assert derive_work_state_from_counts(counts) == derive_work_state(rows), (
                f"两个入口对 {statuses!r} 给出不同答案 ⇒ 判据有两份"
            )


# ============================================================
# 四、诚实性: 办公室不假装实时
# ============================================================


class TestHonestyAboutLiveness:
    def test_no_inflight_claim_in_payload(self):
        """响应里**不许**出现"正在调用工具"这类 in-flight 字段。

        ⭐ in-flight 的工具调用根本不落库, 任何这样的字段都是编的。
        守卫的形状: 契约里没有它, 以后有人加它时这条会红。
        """
        payload = _payload(status_counts={"EXECUTING": 1})
        for forbidden in ("current_tool", "inflight", "running_tool", "active_tool"):
            assert forbidden not in payload, f"办公室不许声称 in-flight 状态: {forbidden}"

    def test_last_action_is_null_when_never_acted(self):
        """从未行动过 ⇒ last_action 必须是 null(不许编一个"最近动作")。"""
        payload = _payload(last_action=None)
        assert payload["last_action"] is None


# ============================================================
# 五、⭐ 锚点一致性 —— 四态分组 vs 状态机
# ============================================================


class TestWorkStateAnchorConsistency:
    """四态分组是状态机之外的**第二份状态名单** ⇒ 必须对得上。"""

    def test_groups_cover_every_status(self):
        """分组 ∪ 终态集 == 全部 TaskStatus。

        状态机新增一个状态而忘了归类时, 这条守卫立刻变红 ——
        而不是等到界面上有人显示成"空闲"。
        """
        grouped = set().union(*WORK_STATE_GROUPS.values())
        terminals = {s.value for s in TERMINAL_STATES}
        assert grouped | terminals == {s.value for s in TaskStatus}, (
            "四态分组与状态机对不上: 状态机新增了状态却没有归类 "
            f"(分组覆盖 {sorted(grouped)}, 终态 {sorted(terminals)})"
        )
