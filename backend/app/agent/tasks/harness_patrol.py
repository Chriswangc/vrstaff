"""
================================================================
模块名: app/agent/tasks/harness_patrol.py
作用: 无人值守巡检 —— 到期任务入队 → 串行认领执行 → 清扫（审批过期 / 停滞动作）
级别: 数字员工重构 · 切片 3
对应 SPEC: specs/anthropic-alignment-refactor-spec.md · 决策 38/40/41
对应测试: tests/tasks/test_harness_patrol_guard.py

设计思路:
  1. ⭐ 为什么**另起**一个模块而不是改旧的 `app/agent/tasks/runner.py`：
     旧的运行器是「**单步**执行路径」（一张假计划 + 走一次内核图），
     随旧编排一起退役（规约切片 3 的删除表：「旧的单步执行路径」）。
     ⇒ 巡检的**语义**（入队 / 认领 / 清扫 / 心跳）留下来，
        **执行**换成 harness（多步 + 预算 + 验收）。
  2. ⭐ 决策 39：**事件入口只留一条** ⇒ 巡检轮里**不再有** Trigger 收件箱的
     LLM 二筛（那是被删掉的一级过滤）。⇒ 巡检轮的四件事：
     过期审批清扫 → 停滞动作清扫 → 看门狗 → 到期入队与执行。
  3. ⭐ 决策 40：调度默认**关闭**（`TASK_SCHEDULER_ENABLED`）⇒
     测试与开发的确定性不受影响；生产/演示置 True。
  4. ⭐ 串行执行（宁可慢，不要竞态）：每轮最多 `MAX_DRAIN_PER_ROUND` 个任务。
================================================================
"""

from __future__ import annotations

import asyncio
import logging

from app.agent.tasks import repo
from app.agent.tasks.state_machine import TaskStatus

logger = logging.getLogger(__name__)

#: 单轮巡检最多执行的任务数（串行消费，上限只是防"队列被灌爆后跑不完"）。
MAX_DRAIN_PER_ROUND = 10


def _pending_actions(task_id: str) -> list[dict]:
    """真正**还在等人批**的动作：动作行 PENDING_APPROVAL 且审批单仍是 pending。

    ⚠️ 只看动作行会把"审批单早已 expired/rejected"的动作也算成等待 ——
      过期清扫后任务永远带着"还在等人批"的假象，收敛分支永远走不到，
      表现是任务卡在 WAITING_APPROVAL 且看不出为什么。
    """
    out: list[dict] = []
    for a in repo.list_actions(task_id):
        if (a.get("status") or "") != "PENDING_APPROVAL":
            continue
        ap = repo.find_pending_approval_by_action(a["id"])
        if ap is not None and (ap.get("status") or "") == repo.APPROVAL_PENDING:
            out.append(a)
    return out


def sweep_expired_approvals(*, actor: str = "system") -> list[dict]:
    """过期审批清扫：置 expired，并把等它的任务收敛到 CANCELLED。

    语义决策：过期 = 这条审批之路被封，与"审批被拒"同类 —— 任务走 CANCELLED
    （转移表合法迁移），要重做由人**新建子任务**（parent_task_id 保留追溯），
    而不是悄悄滚回 PLANNED 让工作者再跑一轮没人批的动作。
    """
    from app.agent.tasks import queue as task_queue

    expired = repo.sweep_expired_approvals()
    settled: list[dict] = []
    for ap in expired:
        # ⭐ 2026-12-16 评审修复: 审批过期 ⇒ 对应的动作行永远等不到批准 ——
        #   从 PENDING_APPROVAL 收敛为 REJECTED (与"审批被拒"同处置, 审计账本
        #   闭合; 否则终态任务上留下永久的"等审批"动作行)。
        if ap.get("action_id"):
            try:
                from app.agent.actions.bus import STATUS_REJECTED

                repo.finish_action(
                    ap["action_id"], STATUS_REJECTED, error="审批超时未决(默认72h), 动作作废"
                )
            except Exception as exc:  # noqa: BLE001 - 单行收敛失败不该炸整轮巡检
                logger.warning(
                    "[harness_patrol] 收敛过期审批的动作行失败 action_id=%s: %s",
                    ap.get("action_id"),
                    exc,
                )
        task_id = ap["task_id"]
        task = repo.get_task(task_id)
        if task is None:
            continue
        if (task.get("status") or "") != TaskStatus.WAITING_APPROVAL.value:
            continue
        if _pending_actions(task_id):
            # 还有别的审批单在等，任务保持挂起
            continue
        if repo.compare_and_set_status(
            task_id,
            from_status=TaskStatus.WAITING_APPROVAL.value,
            to_status=TaskStatus.CANCELLED.value,
            actor=actor,
            reason="审批超时未决(默认72h), 任务取消; 重做请新建子任务",
        ):
            repo.set_result(
                task_id, {"verdict": "审批超时未决, 任务取消"}, finished=True
            )
            task_queue.release(task_id, outcome="expired")
            settled.append({"task_id": task_id, "approval_id": ap["id"]})
    return settled


def sweep_stuck_executing_actions(*, actor: str = "system") -> list[dict]:
    """EXECUTING 停滞动作行清扫。

    为什么需要：claim_pending_action 置 EXECUTING 后进程若崩溃，动作行永久卡
    EXECUTING —— 幂等键让重试只回显不重跑，看门狗只看 tasks 表不看 task_actions。
    为什么收敛为 FAILED 而不是重放执行：认领后执行器可能已产生部分副作用
    （如 shell 命令已跑），自动重跑会把"不确定是否执行过"变成"确定执行两次"。
    """
    from app.config import settings

    threshold = settings.EXECUTING_STUCK_THRESHOLD_SECONDS
    stuck = repo.find_stuck_executing_actions(threshold_seconds=threshold)
    settled: list[dict] = []
    for row in stuck:
        err = (
            f"EXECUTING 停留超过 {threshold}s(认领于 {row.get('claimed_at_proxy')}), "
            "判定为进程崩溃遗留, 巡检收敛为 FAILED; 要重做请重新发起动作"
        )
        # 动作状态常量唯一出处 = bus.STATUS_*
        from app.agent.actions.bus import STATUS_FAILED

        repo.finish_action(row["id"], STATUS_FAILED, error=err)
        logger.warning(
            "[harness_patrol] 动作行 %s(task=%s, tool=%s) 卡 EXECUTING 超阈值, 已收敛 FAILED",
            row["id"],
            row.get("task_id"),
            row.get("tool_name"),
        )
        settled.append(
            {
                "action_id": row["id"],
                "task_id": row.get("task_id"),
                "tool_name": row.get("tool_name"),
                "actor": actor,
            }
        )
    return settled


async def run_due_tasks(*, limit: int = MAX_DRAIN_PER_ROUND) -> dict:
    """定时巡检的完整一轮：到期任务入队 → 串行认领执行。

    事件/定时触发面的"无人值守完成"就落在这一条上：webhook 建任务并入队，
    巡检（调度器或手动端点）取走并跑完；审批等待的任务在审批通过后由
    `app/agent/actions/resume.py` 重入当前步骤。

    ⭐ 看门狗扫描在 `scan_due` **之前**跑 —— 先把卡死的 EXECUTING 清理成
      FAILED（并按需建重试子任务标记到期），`scan_due` 才能把新到期任务
      （含刚建的重试子任务）收进队列。
    ⭐ 执行走 `asyncio.to_thread`：harness 的 LLM 调用是**同步阻塞**的
      ⇒ 直接在事件循环里调会卡住整个服务。
    """
    from app.agent.tasks import queue as task_queue
    from app.agent.tasks import watchdog as task_watchdog
    from app.agent.tasks.harness_run import run_task

    expired = sweep_expired_approvals()
    # EXECUTING 停滞动作行清扫：认领后进程崩溃遗留的行收敛 FAILED
    stuck_actions = sweep_stuck_executing_actions()
    # 看门狗：开关关闭时零行为（内部自己判）
    watchdog_result = task_watchdog.sweep_stalled_tasks()
    # ⭐ A2: 崩溃恢复对账 —— 已 EXECUTED 但缺复核事件的动作补跑复核（幂等）。
    #   此前 reconcile_verifications 只有单测调用、生产零接线 ⇒ 进程在
    #   "执行后 / 复核前"崩溃的动作永远没有复核事件。失败不阻塞巡检轮。
    try:
        from app.agent.validation.post_check import reconcile_verifications

        reconciled = reconcile_verifications()
    except Exception as exc:  # noqa: BLE001 - 对账失败不炸整轮巡检
        logger.warning(
            "[harness_patrol] 复核对账失败(不阻塞本轮): %s: %s", type(exc).__name__, exc
        )
        reconciled = {}
    enqueued = task_queue.scan_due()
    executed: list[dict] = []
    for _ in range(max(1, limit)):
        item = task_queue.claim_next()
        if item is None:
            break
        tid = item["task_id"]
        try:
            executed.append(await asyncio.to_thread(run_task, tid))
        except Exception as exc:  # noqa: BLE001 - 单任务崩溃不阻塞整轮巡检
            logger.exception("[harness_patrol] 巡检执行任务 %s 崩溃", tid)
            task_queue.release(tid, outcome="crashed")
            executed.append({"task_id": tid, "error": str(exc)})
    result = {
        "enqueued": enqueued,
        "executed": executed,
        "expired_approvals": len(expired),
        "stuck_executing_actions": len(stuck_actions),
        "watchdog": watchdog_result,
        "reconciled": reconciled,
    }
    _record_patrol_round(result)
    return result


def _record_patrol_round(result: dict) -> None:
    """把这一轮的产出情况落成心跳（失败不炸巡检轮）。"""
    from app.agent.tasks import patrol

    watchdog = result.get("watchdog") or {}
    try:
        patrol.record_round(
            produced=_produced_count(result) > 0,
            detail={
                "executed": len(result.get("executed") or []),
                "enqueued": int(result.get("enqueued") or 0),
                "expired_approvals": int(result.get("expired_approvals") or 0),
                "watchdog_checked": int(watchdog.get("checked") or 0),
                "reconciled_checked": int(
                    (result.get("reconciled") or {}).get("checked") or 0
                ),
            },
        )
    except Exception as exc:  # noqa: BLE001 - 观测失败不许把巡检轮带崩
        logger.warning(
            "[harness_patrol] 巡检心跳落盘失败(不影响本轮): %s: %s", type(exc).__name__, exc
        )


def _produced_count(result: dict) -> int:
    """这一轮的**产出计数**（入队 + 执行 + 清扫 + 判罚）。

    ⭐ 为什么是计数而不是布尔：计数能被面板直接显示（"这一轮干了几件事"），
      也让"有没有产出"只有一个推导口径（`> 0`）—— 两处各判一次迟早漂。
    """
    watchdog = result.get("watchdog") or {}
    reconciled = result.get("reconciled") or {}
    return (
        len(result.get("executed") or [])
        + int(result.get("enqueued") or 0)
        + int(result.get("expired_approvals") or 0)
        + int(result.get("stuck_executing_actions") or 0)
        + int(reconciled.get("checked") or 0)
        + len(watchdog.get("retried") or [])
        + len(watchdog.get("dead_lettered") or [])
        + len(watchdog.get("expired_speculative") or [])
    )
