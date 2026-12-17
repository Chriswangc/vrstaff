"""
================================================================
守卫: ActionBus 审批原子性 + EXECUTING 停滞动作行恢复
(SPEC orchestration-review-fix-spec S2 · C1/C2)
================================================================

C1: create_approval 曾在 _record 的 try 之外 —— 建单失败异常穿透 invoke 的
    「永不抛异常」契约; 与任务挂起 CAS 又是两个独立事务, 建单后崩溃留下
    "动作等人批、任务却没挂起"的半态。现在合并为
    repo.create_approval_and_suspend_task 同一事务, 失败路径收敛 FAILED
    并吞异常。

C2: claim_pending_action 置 EXECUTING 后进程崩溃 → 动作行永久卡 EXECUTING
    (幂等键让重试只回显)。watchdog 只看 tasks 表; run_due_tasks 的
    sweep_stuck_executing_actions 是 task_actions 这条恢复路径的**唯一执行者**
    —— 摘掉它, 停滞行永远无人收敛。

能红证明(登记于 scripts/dev/verify_e2e_catches_regressions.py):
  ① 摘掉 bus._record 建单段的 try(让异常穿透) →
     test_create_approval_failure_yields_failed_outcome_not_raise 红
  ② 注释掉 run_due_tasks 里的 sweep_stuck_executing_actions 调用 →
     test_run_due_tasks_sweeps_stuck_actions 红
================================================================
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

#: 远古时间戳: 伪造"审批定案发生在很久以前"的停滞现场
ANCIENT = "1999-01-01T00:00:00+00:00"


def _task(tmp_db_path, **over):
    from app.agent.tasks import repo

    repo.ensure_schema()
    kw = {
        "title": "审批恢复演练",
        "goal": "验证审批原子性与停滞恢复语义",
        "employee_id": "hr_assistant",
        "source": "manual",
        "created_by": "u1",
    }
    kw.update(over)
    return repo.create_task(**kw)


def _action(task_id: str, key: str, status: str = "PENDING_APPROVAL") -> int:
    from app.agent.tasks import repo

    return repo.insert_action(
        task_id=task_id,
        step_index=0,
        server_id="ext_hr",
        tool_name="create_ticket",
        args_json="{}",
        risk_level="EXTERNAL",
        status=status,
        idempotency_key=key,
        result_json="{}",
        error=None,
    )


def _age_and_claim(action_id: int) -> None:
    """把审批单伪造成"很久以前已批准", 再认领动作行 → 停滞 EXECUTING 现场。

    直接 UPDATE 而不走 decide_approval: 后者带自审批拦截/过期判定等业务闸,
    这里只需要"一行老 decided_at 的已批审批单"这个物理事实。
    连接走 repo._conn() —— 尊重测试的 tmp 库隔离, 不另开路径。
    """
    from app.agent.tasks import repo

    conn = repo._conn()
    try:
        conn.execute(
            "UPDATE task_approvals SET status=?, decided_by='admin', "
            "decided_at=? WHERE action_id=?",
            (repo.APPROVAL_APPROVED, ANCIENT, action_id),
        )
        conn.commit()
    finally:
        conn.close()
    assert repo.claim_pending_action(action_id) is True


# ============================================================
# C1 —— 审批原子性 + invoke 永不抛契约
# ============================================================


class TestApprovalAtomicity:
    def test_create_approval_failure_yields_failed_outcome_not_raise(
        self, tmp_db_path, monkeypatch
    ):
        """建单抛异常 → invoke 返回 FAILED outcome, 不向上抛, 动作行收敛 FAILED。"""
        from app.agent.actions.bus import ActionBus
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)

        def _boom(*args, **kwargs):
            raise RuntimeError("db disk full")

        monkeypatch.setattr(repo, "create_approval_and_suspend_task", _boom)

        class _Noop:
            def __call__(self, tool_name, args):
                return "ok"

        from app.agent.validation.action_gate import GateDecision

        bus = ActionBus(
            executor=_Noop(),
            gate=lambda aid, args: GateDecision(
                allowed=True, status="OK", reason="stub", action_id=aid
            ),
        )
        from app.agent.actions.bus import ActionRequest

        outcome = bus.invoke(
            ActionRequest(
                task_id=tid,
                step_index=0,
                server_id="ext_hr",
                tool_name="create_ticket",
                args={"amount": 100},
                declared_risk="EXTERNAL",
                action_id="create_ticket",
                requested_by="u1",
                task_status="EXECUTING",
            )
        )
        assert outcome.status == "FAILED", (
            f"建单失败必须以 outcome 表达, 实际 {outcome.status} —— "
            f"契约被打破(异常穿透)或语义漂移"
        )
        assert outcome.needs_approval is False
        rows = repo.list_actions(tid)
        assert len(rows) == 1
        assert rows[0]["status"] == "FAILED", "动作行必须收敛 FAILED, 不能停在 PENDING_APPROVAL"

    def test_approval_and_suspend_are_atomic(self, tmp_db_path):
        """建单 + 挂起 + 审计事件同事务: 三者同时成立。"""
        from app.agent.tasks import repo

        # 直接以 EXECUTING 建任务: PENDING→EXECUTING 不在转移表里(runner 走
        # 中间态), 这里只需要"任务在 EXECUTING"这个前置事实
        tid = _task(tmp_db_path, status="EXECUTING")
        aid = _action(tid, "k-atomic")

        approval_id, suspended = repo.create_approval_and_suspend_task(
            tid, aid, requested_by="u1", reason="等审批"
        )
        assert suspended is True, "任务在 EXECUTING, CAS 必须成功"
        assert repo.get_approval(approval_id)["status"] == repo.APPROVAL_PENDING
        assert (repo.get_task(tid)["status"]) == "WAITING_APPROVAL"
        events = repo.list_events(tid)
        assert any(
            e["to_status"] == "WAITING_APPROVAL" for e in events
        ), "挂起必须留审计事件(与 compare_and_set_status 同款)"

    def test_suspend_miss_is_not_an_error(self, tmp_db_path):
        """任务不在 EXECUTING(纯数据态演练) → CAS 落空 suspended=False, 不是错误。"""
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)  # 默认 PENDING, 不推 EXECUTING
        aid = _action(tid, "k-miss")
        approval_id, suspended = repo.create_approval_and_suspend_task(
            tid, aid, requested_by="u1", reason="等审批"
        )
        assert suspended is False
        assert repo.get_approval(approval_id) is not None, "审批单仍要建"
        assert (repo.get_task(tid)["status"]) == "PENDING", "任务状态不得被误改"


# ============================================================
# C2 —— EXECUTING 停滞动作行恢复
# ============================================================


class TestStuckExecutingRecovery:
    def test_stuck_executing_converges_to_failed(self, tmp_db_path):
        """停滞行(认领久未落终态)被巡检收敛 FAILED, 绝不留在 EXECUTING。"""
        from app.agent.tasks import repo
        from app.agent.tasks.harness_patrol import sweep_stuck_executing_actions

        tid = _task(tmp_db_path)
        aid = _action(tid, "k-stuck")
        repo.create_approval(tid, aid, requested_by="u1")
        _age_and_claim(aid)

        settled = sweep_stuck_executing_actions()
        assert len(settled) == 1 and settled[0]["action_id"] == aid
        row = repo.list_actions(tid)[0]
        assert row["status"] == "FAILED", "停滞 EXECUTING 必须收敛, 不能永久悬挂"
        assert "EXECUTING" in (row["error"] or ""), "错误文案要写明原因(可观测)"

    def test_fresh_executing_action_is_not_swept(self, tmp_db_path):
        """刚认领的动作(合法执行窗口)不得被误伤 —— 慢执行≠卡死。"""
        from app.agent.tasks import repo
        from app.agent.tasks.harness_patrol import sweep_stuck_executing_actions

        tid = _task(tmp_db_path)
        aid = _action(tid, "k-fresh")
        repo.create_approval(tid, aid, requested_by="u1")
        # decided_at 用当前时刻(不老化): 正常窗口内
        # ⚠️ 必须用 Python 侧 ISO 串: SQLite datetime('now') 是 "YYYY-MM-DD HH:MM:SS"
        #   (空格分隔), 与 ISO 的字典序比较恒为"更早" → 假阳性停滞
        from datetime import UTC, datetime

        conn = repo._conn()
        try:
            conn.execute(
                "UPDATE task_approvals SET status='APPROVED', decided_by='admin', "
                "decided_at=? WHERE action_id=?",
                (datetime.now(UTC).isoformat(), aid),
            )
            conn.commit()
        finally:
            conn.close()
        assert repo.claim_pending_action(aid) is True

        settled = sweep_stuck_executing_actions()
        assert settled == [], "窗口内的 EXECUTING 行不许被巡检碰"
        assert repo.list_actions(tid)[0]["status"] == "EXECUTING"

    def test_run_due_tasks_sweeps_stuck_actions(self, tmp_db_path):
        """run_due_tasks 整轮巡检必须带上这条清扫(接线守卫)。

        能红证明: 注释掉 run_due_tasks 里的 sweep_stuck_executing_actions 调用
        → 本测试红(停滞行无人收敛)。
        """
        from app.agent.tasks import repo
        from app.agent.tasks.harness_patrol import run_due_tasks

        tid = _task(tmp_db_path)
        aid = _action(tid, "k-wired")
        repo.create_approval(tid, aid, requested_by="u1")
        _age_and_claim(aid)

        result = asyncio.run(run_due_tasks())
        assert result.get("stuck_executing_actions", 0) >= 1, (
            f"巡检整轮必须汇报停滞清扫数, 实际 {result.get('stuck_executing_actions')} "
            f"—— sweep_stuck_executing_actions 的接线被摘了?"
        )
        assert repo.list_actions(tid)[0]["status"] == "FAILED"
