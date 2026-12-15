"""
================================================================
模块名: app/tasks/harness_run.py
作用: harness 的**编排器** —— 把一个任务沿状态机驱动到终态
      (PENDING → PLANNING → PLANNED → EXECUTING → VERIFYING → DONE/FAILED,
       动作停进待审批 ⇒ WAITING_APPROVAL)
级别: 数字员工重构 · 切片 3
对应 SPEC: specs/anthropic-alignment-refactor-spec.md
          · 决策 30 状态机沿用现有 9 个状态
          · 决策 31 计划结构落在任务的计划字段里
          · 决策 32 初始化器 · 决策 33 工作者 · 决策 34 验收 · 决策 35 持久化与续跑
          · 决策 36 审批：批准 ⇒ 重入当前步骤；拒绝 ⇒ CANCELLED
对应测试: tests/tasks/test_harness_run_guard.py（编排判据）
          tests/tasks/test_harness_budget_guard.py（纯函数口径）

设计思路:
  1. ⭐ 为什么**同步**函数而不是 async：
     LLM 调用（`chat_invoke` → `llm.invoke`）本来就是同步的，
     而内核图用 async 只是因为 LangGraph 的图是 async 的。
     ⇒ harness 里的 LLM 调用是**阻塞**的 ⇒ 放在 async 端点里会卡住事件循环
     ⇒ 本模块是**同步**的，由 API 层用 `asyncio.to_thread` 兜住
     （见 `app/api/tasks.py::run_task`）。
  2. ⭐ 每步结束**立刻写回计划**（决策 35）：
     进程重启后从库里未完成的步骤续跑 ⇒ 计划必须是最新的。
     事件流水（`repo.record_event`）追加式记录状态迁移。
  3. ⭐ 失败是**结论**（决策 34）：
     某步验收两次都不通过 ⇒ 该步 FAILED ⇒ 任务 FAILED，原因里带验收理由。
     ⇒ 不再自动续跑（续跑点由 `harness.next_step` 判：FAILED 的步不会被重跑）。
  4. ⭐ 审批挂起**不是失败**：
     动作停在待审批时，总线已把任务挂成 WAITING_APPROVAL ⇒ 本步**暂停**，
     步骤保持 RUNNING ⇒ 批准后从**当前步骤**重入（决策 36）。
================================================================
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any

from app.tasks import repo
from app.tasks.harness import (
    ACCEPT_PASS,
    ACCEPT_RETRY,
    STEP_RUNNING,
    Budget,
    Plan,
    Step,
    acceptance_verdict,
    advance,
    next_step,
    plan_outcome,
    step_context,
)
from app.tasks.harness_llm import WorkerResult, acceptance, initializer, worker_step
from app.tasks.state_machine import TERMINAL_STATES, TaskStatus
from app.tasks.workflow import plan_from_snapshot

logger = logging.getLogger(__name__)


def _cas(task_id: str, from_status: str, to_status: str, actor: str, reason: str) -> bool:
    return repo.compare_and_set_status(
        task_id, from_status=from_status, to_status=to_status, actor=actor, reason=reason
    )


def _plan_of(task: dict) -> Plan:
    """从任务行读回计划（`plan_json`）。"""
    try:
        raw = json.loads(task.get("plan_json") or "{}")
    except (TypeError, ValueError):
        raw = {}
    return Plan.from_dict(raw if isinstance(raw, dict) else {})


def _budget() -> Budget:
    """步内预算（配置优先 ⇒ 运维可调；纯函数层保持默认不变）。"""
    from app.config import settings

    return Budget(
        max_tool_calls=int(settings.HARNESS_MAX_TOOL_CALLS_PER_STEP),
        max_seconds=float(settings.HARNESS_STEP_TIMEOUT_SECONDS),
    )


def _max_steps() -> int:
    from app.config import settings

    return int(settings.HARNESS_MAX_STEPS)


def _pack_and_employee(task: dict) -> tuple[Any, Any]:
    """当前包 + 任务对应的岗位（找不到岗位 ⇒ None ⇒ 按主管身份跑）。"""
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    employee_id = task.get("employee_id") or ""
    employee = next((e for e in pack.employees if e.id == employee_id), None)
    return pack, employee


def _action_ledger(task_id: str) -> list[str]:
    """本步的动作账本（验收的输入之一，决策 34）。"""
    return [
        f"{a.get('tool_name')}({a.get('status')})" for a in repo.list_actions(task_id)
    ]


#: ⭐⭐⭐ 正在执行中的任务 id（**进程内**）。
#:
#: 同一 task_id 并发跑第二次 ⇒ 两次 LLM 调用、两次写计划 ⇒ 步骤状态会打架
#: （幂等键只兜住**动作**，兜不住**计划**）。
#: ⇒ 这里加一道护栏：已在跑 ⇒ 直接返回 skipped="任务正在运行中"，**不进**。
#: 检查与登记之间没有 await ⇒ 在事件循环里是原子的。
#: ⚠️ **进程内** ⇒ 多进程部署还需要 DB 级租约（如实登记，不假装有）。
_INFLIGHT_TASKS: set[str] = set()


def run_task(task_id: str, *, actor: str = "system") -> dict:
    """驱动一个任务沿状态机走到终态或 WAITING_APPROVAL。

    状态入口：PENDING / PLANNING（规划）、PLANNED / EXECUTING（执行）、
    VERIFYING（收敛）。终态与 WAITING_APPROVAL 直接跳过。

    ⭐⭐⭐ 同一任务**并发**跑第二次 ⇒ skipped="任务正在运行中"（不进循环）。
    """
    if task_id in _INFLIGHT_TASKS:
        task = repo.get_task(task_id)
        return {
            "task_id": task_id,
            "status": (task or {}).get("status") or "",
            "skipped": "任务正在运行中",
        }
    _INFLIGHT_TASKS.add(task_id)
    try:
        return _run_task_inner(task_id, actor=actor)
    finally:
        _INFLIGHT_TASKS.discard(task_id)


def _run_task_inner(task_id: str, *, actor: str = "system") -> dict:
    """`run_task` 的本体（并发护栏在 `run_task` 里 —— 它得包住整个执行）。

    ⭐ **异常不许把任务留在半空**：LLM 挂了 / 库炸了 ⇒ 任务收敛为 FAILED
      并写明错误（而不是永远停在 EXECUTING —— 界面上那是一个不会再动的「执行中」）。
    """
    try:
        return _run_task_body(task_id, actor=actor)
    except LookupError:
        raise
    except Exception as exc:  # noqa: BLE001 - 单任务失败不炸调用方
        err = f"{type(exc).__name__}: {exc}"
        logger.error("[harness_run] 任务 %s 执行失败: %s", task_id, err)
        _fail_task(task_id, err, actor=actor)
        return {"task_id": task_id, "status": TaskStatus.FAILED.value, "error": err}


def _fail_task(task_id: str, reason: str, *, actor: str = "system") -> None:
    """把任务收敛为 FAILED。

    ⭐ 只走**转移表里合法**的迁移（`compare_and_set_status` 对非法迁移直接抛
    ValueError —— 收敛动作自己把异常抛出来，比任务卡住更糟）。
    """
    from app.tasks.state_machine import can_transition

    for from_status in (
        TaskStatus.PLANNING.value,
        TaskStatus.PLANNED.value,
        TaskStatus.EXECUTING.value,
        TaskStatus.VERIFYING.value,
    ):
        if not can_transition(from_status, TaskStatus.FAILED.value):
            continue
        if _cas(task_id, from_status, TaskStatus.FAILED.value, actor, reason):
            repo.set_result(task_id, {"error": reason, "verdict": reason}, finished=True)
            _release(task_id, "crashed")
            return
    # 状态已经不在可失败集合里（并发推进或终态）⇒ 不强改（不写终态的行）。
    logger.warning("[harness_run] 任务 %s 未能收敛为 FAILED（状态已变）", task_id)


def _run_task_body(task_id: str, *, actor: str = "system") -> dict:
    """`run_task` 的真正流程（异常收敛在 `_run_task_inner`）。"""
    task = repo.get_task(task_id)
    if task is None:
        raise LookupError(f"任务不存在: {task_id}")
    status = task.get("status") or ""
    if status in TERMINAL_STATES:
        return {"task_id": task_id, "status": status, "skipped": "already_terminal"}
    if status == TaskStatus.WAITING_APPROVAL.value:
        return {"task_id": task_id, "status": status, "skipped": "等待审批中"}

    if status in (TaskStatus.PENDING.value, TaskStatus.PLANNING.value):
        outcome = _plan(task, actor=actor)
        if outcome is not None:
            return outcome
        task = repo.get_task(task_id) or task
        status = task.get("status") or ""

    if status == TaskStatus.PLANNED.value:
        if not _cas(task_id, "PLANNED", "EXECUTING", actor, "开始执行"):
            return {"task_id": task_id, "status": status, "skipped": "状态被并发推进"}
        status = TaskStatus.EXECUTING.value

    if status == TaskStatus.EXECUTING.value:
        return _execute(task, actor=actor)

    if status == TaskStatus.VERIFYING.value:
        return _finalize(task, actor=actor)

    return {"task_id": task_id, "status": status, "skipped": f"status={status} 不可执行"}


# ============================================================
# 规划（决策 32）
# ============================================================


def _plan(task: dict, *, actor: str) -> dict | None:
    """初始化器 + 落计划。成功返回 None（继续走）；失败返回终态结论。

    ⭐ 自定义工作流模式: 任务带 `workflow_id` ⇒ 计划来自**建任务时冻结的快照**,
      **一次 LLM 调用都不发**（跳过初始化器）。状态迁移与 CAS **完全照旧**
      （PENDING → PLANNING → PLANNED）⇒ 状态机零改动。
    """
    task_id = task["task_id"]
    if not _cas(task_id, "PENDING", "PLANNING", actor, "开始规划"):
        # 已经在 PLANNING（续跑）⇒ 继续规划
        current = (repo.get_task(task_id) or {}).get("status") or ""
        if current != TaskStatus.PLANNING.value:
            return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}

    if (task.get("workflow_id") or "").strip():
        return _plan_from_workflow(task, actor=actor)

    pack, employee = _pack_and_employee(task)
    identity = _identity(task)
    tool_names = _tool_catalog(pack, employee, identity)

    goal = task.get("goal") or task.get("title") or ""
    plan, problems = initializer(
        goal=goal,
        employee=_employee_label(employee),
        tools=tool_names,
        max_steps=_max_steps(),
    )
    if plan is None:
        reason = "计划不合法（重试一次后仍不合法）: " + "; ".join(problems)
        # ⭐ 2026-12-16 评审修复: 尊重 CAS 返回值 —— 落空 = 状态被并发推进,
        #   此时 set_result/_release 会把别人的终态/队列覆盖掉。
        if _cas(task_id, "PLANNING", "FAILED", actor, reason):
            repo.set_result(task_id, {"verdict": reason, "problems": problems}, finished=True)
            _release(task_id, "crashed")
            return {"task_id": task_id, "status": TaskStatus.FAILED.value, "verdict": reason}
        current = (repo.get_task(task_id) or {}).get("status") or ""
        return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}

    repo.set_plan(task_id, plan.to_dict())
    # ⭐ 2026-12-16 评审修复: `_cas` (compare_and_set_status) 已在**同一事务**里
    #   写一条 PLANNING→PLANNED 的 task_events ⇒ 不再另写 record_event
    #   (此前每次成功迁移写**两行**重复事件, 且 CAS 落空也照写)。
    if not _cas(task_id, "PLANNING", "PLANNED", actor, f"计划就绪（{len(plan.steps)} 步）"):
        current = (repo.get_task(task_id) or {}).get("status") or ""
        return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}
    return None


def _plan_from_workflow(task: dict, *, actor: str) -> dict | None:
    """工作流模式: 计划 = 快照（**不调初始化器**）。

    ⭐ 为什么读**快照**而不是现读工作流定义:
      建任务那一刻冻结的步骤才是这个任务该跑的步骤 ⇒ 之后工作流被编辑/
      停用/删除, 这个任务的计划都不变（已建任务不受影响）。
    ⭐ 失败语义与自动计划**一致**: 快照不合法 ⇒ PLANNING → FAILED,
      写明逐条原因 ⇒ 不带着半个计划往下跑。
    """
    task_id = task["task_id"]
    raw = task.get("workflow_snapshot_json") or ""
    try:
        snapshot = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        snapshot = None
    plan, problems = plan_from_snapshot(snapshot)
    if plan is None:
        reason = "工作流快照不合法: " + "; ".join(problems)
        if _cas(task_id, "PLANNING", "FAILED", actor, reason):
            repo.set_result(task_id, {"verdict": reason, "problems": problems}, finished=True)
            _release(task_id, "crashed")
            return {"task_id": task_id, "status": TaskStatus.FAILED.value, "verdict": reason}
        current = (repo.get_task(task_id) or {}).get("status") or ""
        return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}

    label = f"工作流 {task.get('workflow_id') or ''} v{task.get('workflow_version') or 1}"
    repo.set_plan(task_id, plan.to_dict())
    # ⭐ 2026-12-16 评审修复: 同 `_plan` —— `_cas` 已写迁移事件, 不再重复 record_event。
    if not _cas(task_id, "PLANNING", "PLANNED", actor, f"计划就绪（{label}，{len(plan.steps)} 步）"):
        current = (repo.get_task(task_id) or {}).get("status") or ""
        return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}
    return None


def _employee_label(employee: Any) -> str:
    if employee is None:
        return "主管"
    return f"{employee.name}（{employee.title}）"


def _identity(task: dict) -> dict:
    from app.tasks.task_context import identity_for

    return identity_for(task)


def _tool_catalog(pack: Any, employee: Any, identity: dict) -> list[dict]:
    """可用工具清单（初始化器的输入之一，决策 32）。"""
    from app.kernel.pack_tools import build_domain_tools
    from app.kernel.tools import ToolContext, build_builtin_tools

    employee_id = getattr(employee, "id", "") or ""
    tool_ctx = ToolContext(
        pack=pack,
        permitted_doc_ids=list(identity.get("permitted_doc_ids") or []) or None,
        user_id=identity.get("user_id") or "",
        user_roles=identity.get("user_roles") or (),
        team_id=identity.get("team_id") or "",
        ask_user_enabled=False,
        graph_enabled=bool(getattr(pack, "graph_enabled", False)),
        current_employee=employee_id,
    )
    tools = [*build_builtin_tools(tool_ctx), *build_domain_tools(pack, employee_id)]
    return [{"name": t.name, "description": (t.description or "")[:160]} for t in tools]


# ============================================================
# 执行（决策 33 / 34 / 35）
# ============================================================


def _execute(task: dict, *, actor: str) -> dict:
    """跑完剩下的步骤。"""
    task_id = task["task_id"]
    pack, employee = _pack_and_employee(task)
    identity = _identity(task)
    employee_id = getattr(employee, "id", "") or task.get("employee_id") or ""
    employee_name = getattr(employee, "name", "") or ""
    goal = task.get("goal") or task.get("title") or ""
    plan = _plan_of(task)

    while True:
        step = next_step(plan)
        if step is None:
            break
        # ---- 标记 RUNNING 并**立刻写回**（决策 35：每步结束即写回）----
        plan = advance(plan, step.index, status=STEP_RUNNING)
        repo.set_plan(task_id, plan.to_dict())

        outcome = _run_one_step(
            task_id=task_id,
            plan=plan,
            step=step,
            goal=goal,
            pack=pack,
            identity=identity,
            employee_id=employee_id,
            employee_name=employee_name,
            actor=actor,
        )
        if outcome.get("paused"):
            # ⭐ 动作停在待审批 ⇒ 任务已被总线挂成 WAITING_APPROVAL
            repo.set_plan(task_id, plan.to_dict())
            current = (repo.get_task(task_id) or {}).get("status") or ""
            return {
                "task_id": task_id,
                "status": current,
                "waiting_approval": True,
                "step": step.index,
            }
        if outcome.get("failed"):
            reason = str(outcome.get("reason") or "")
            plan = advance(plan, step.index, status="failed", summary=reason)
            repo.set_plan(task_id, plan.to_dict())
            # ⭐ 2026-12-16 评审修复: CAS 落空 (状态被并发推进/已取消) ⇒ 不再
            #   覆盖 result / 释放队列。
            if not _cas(task_id, "EXECUTING", "FAILED", actor, reason):
                current = (repo.get_task(task_id) or {}).get("status") or ""
                return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}
            # ⚠️ 失败路径用 `set_result`（**整体覆盖**）⇒ 先前几步观察到的
            #   降级明细会被抹掉 ⇒ 必须显式**带上**（同 `_finalize` 的保全纪律）。
            failed_result: dict = {
                "verdict": reason,
                "failed_step": step.index,
                "answer": "",
            }
            existing = _existing_degradations(task_id)
            if existing:
                failed_result["degradations"] = existing
            repo.set_result(task_id, failed_result, finished=True)
            _release(task_id, "crashed")
            return {"task_id": task_id, "status": TaskStatus.FAILED.value, "verdict": reason}

        plan = outcome["plan"]
        repo.set_plan(task_id, plan.to_dict())
        # ⚠️ **不写「EXECUTING → EXECUTING」的事件**：
        #   `task_events` 是**状态迁移审计**（append-only，每一行的 from/to
        #   都必须是一次真实的 CAS 迁移）⇒ 往里写「自转移」会让审计流
        #   出现**没有发生过的转移**（端到端守卫 `test_e2e_task_lifecycle.py`
        #   正是按「事件流里的每一对 (from,to) 都在转移表内」断言的）。
        #   ⇒ 每步的进度落在**计划**里（step.status / summary / notes / artifacts，
        #   决策 35 的「每步结束即写回计划」），那里才是它该待的地方。

    # ---- 全部步骤通过 ⇒ 收敛 ----
    # ⭐ 2026-12-16 评审修复: CAS 落空 ⇒ 状态已被并发改走 (如取消), 不再进 _finalize。
    if not _cas(task_id, "EXECUTING", "VERIFYING", actor, "全部步骤通过，进入收敛"):
        current = (repo.get_task(task_id) or {}).get("status") or ""
        return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}
    return _finalize(repo.get_task(task_id) or task, actor=actor)


def _run_one_step(
    *,
    task_id: str,
    plan: Plan,
    step: Step,
    goal: str,
    pack: Any,
    identity: dict,
    employee_id: str,
    employee_name: str,
    actor: str,
) -> dict:
    """跑一步（含验收 + 重做一次）。

    ⭐ 返回 dict（不是 dataclass）：这条路径的「结论」有好几种
      （完成 / 失败 / 暂停），用键名比用枚举更不容易漏判。
    """
    retry_used = False
    retry_reason = ""
    while True:
        ctx = step_context(
            goal=goal,
            plan=plan,
            current_index=step.index,
            employee_id=employee_id,
            employee_name=employee_name,
        )
        result: WorkerResult = worker_step(
            ctx=ctx,
            pack=pack,
            budget=_budget(),
            permitted_doc_ids=identity.get("permitted_doc_ids") or [],
            user_id=identity.get("user_id") or "",
            user_roles=identity.get("user_roles") or (),
            team_id=identity.get("team_id") or "",
            task_id=task_id,
            requested_by=identity.get("user_id") or "",
            retry_reason=retry_reason,
            should_pause=lambda: _is_waiting_approval(task_id),
        )
        # ⭐⭐ 把这一步观察到的**降级**并进任务结果（可观测侧车）。
        #   ⚠️ 为什么必须在**每步之后**就落（而不是等收敛时一起落）:
        #     任务可能停在待审批（往返一次）或直接失败 ⇒ 那时 `_finalize`
        #     根本不会跑 ⇒ 降级就只存在于内存里 ⇒ 界面永远看不到
        #     （"可计算" ≠ "看得见"）。
        _record_degradations(task_id, result.degradations)
        if result.paused:
            return {"paused": True, "reason": result.reason}
        if not result.ok:
            return {"failed": True, "reason": result.reason or "该步执行失败"}

        passed, reason = acceptance(
            criteria=step.acceptance,
            summary=result.summary,
            actions=_action_ledger(task_id),
        )
        verdict, final_reason = acceptance_verdict(
            passed=passed, reason=reason, retry_used=retry_used
        )
        if verdict == ACCEPT_PASS:
            new_plan = advance(
                plan,
                step.index,
                status="passed",
                summary=result.summary,
                notes=result.notes,
                artifacts=result.artifacts,
            )
            return {"plan": new_plan, "summary": result.summary}
        if verdict == ACCEPT_RETRY:
            # ⭐ 决策 34：不通过 ⇒ **带理由重做一次**
            retry_used = True
            retry_reason = final_reason
            continue
        # 已经是重做过一次还不通过（ACCEPT_FAILED）⇒ 该步失败
        return {
            "failed": True,
            "reason": f"第 {step.index} 步验收不通过（已重做一次）: {final_reason}",
        }


def _is_waiting_approval(task_id: str) -> bool:
    """任务是否已被总线挂成 WAITING_APPROVAL（动作停进待审批）。"""
    try:
        row = repo.get_task(task_id) or {}
    except Exception:  # noqa: BLE001 - 读不到就当没挂起
        return False
    return (row.get("status") or "") == TaskStatus.WAITING_APPROVAL.value


def _existing_degradations(task_id: str) -> list[dict]:
    """⭐ 任务结果里**已落**的降级明细（没有就空列表）。

    ⭐ 为什么**抽成一处**（而不是「收敛」与「失败路径」各写一遍）:
      · 两处在做**同一件事**：把先前几步观察到的降级**保全**下来
        （`set_result` 是**整体覆盖** ⇒ 不显式带上就会被抹掉）;
      · 两处各写一遍 ⇒ 一处改了另一处没改 ⇒ 保全纪律只剩一半;
      · 且**变异锚点**会同时命中两行 ⇒ `--check-anchors` 当场拦下
        （锚点必须**恰好命中 1 次**）—— 这条纪律把重复逼成了这个 helper。
    """
    existing = repo.get_result(task_id).get("degradations")
    return list(existing) if isinstance(existing, list) else []


def _record_degradations(task_id: str, entries: Sequence[dict]) -> None:
    """⭐⭐ 把降级明细并进任务的 `result_json`（**产出方**）。

    ⭐ 为什么用 `merge_result` 而不是 `set_result`:
      `set_result` 是**整体覆盖** ⇒ 用它写降级会把别人先落的字段抹掉
      ⇒ 必须走 merge（读-改-写）。

    ⭐ 为什么**去重**:
      · 多步可能观察到**同一条**降级（同一个 `stage/reason`）⇒ 不去重会让
        界面上出现「本次任务完成但有降级（3 条）」而其实只有 1 种降级；
      · 验收不通过会**重做**那一步 ⇒ 同一条降级会被观察两次。

    ⚠️ **没有降级时不落那个键** —— 别把降级做成"总是显示"
    （守卫 `test_degraded_task_visibility.py` 的 N-D3 就在守这条）。
    """
    if not entries:
        return
    current = repo.get_result(task_id).get("degradations")
    merged: list[dict] = list(current) if isinstance(current, list) else []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry not in merged:
            merged.append(entry)
    if not merged:
        return
    repo.merge_result(task_id, {"degradations": merged})


# ============================================================
# 收敛（决策 34：全部步骤通过才 DONE）
# ============================================================


def _finalize(task: dict, *, actor: str) -> dict:
    """把任务收敛到 DONE，并给最终答案**过一遍合规层**。"""
    task_id = task["task_id"]
    plan = _plan_of(task)
    if plan_outcome(plan) != "passed":
        reason = "计划尚未全部通过，不能收敛为 DONE"
        # ⭐ 2026-12-16 评审修复: CAS 落空 (状态被并发推进/已取消) ⇒ 不覆盖 result/队列。
        if not _cas(task_id, "VERIFYING", "FAILED", actor, reason):
            current = (repo.get_task(task_id) or {}).get("status") or ""
            return {"task_id": task_id, "status": current, "skipped": "状态被并发推进"}
        repo.set_result(task_id, {"verdict": reason}, finished=True)
        _release(task_id, "crashed")
        return {"task_id": task_id, "status": TaskStatus.FAILED.value, "verdict": reason}

    answer = _compose_answer(plan)
    answer, notices = _apply_compliance(answer, task)

    if not _cas(task_id, "VERIFYING", "DONE", actor, "全部步骤通过"):
        return {"task_id": task_id, "status": "VERIFYING", "skipped": "状态被并发推进"}
    # ⭐ 结果字段与旧运行器**同形**（answer / verdict / actions）⇒ 前端与既有守卫
    #   不必为新形态再写一份解析；降级明细若有则**带上**（不被覆盖语义抹掉）。
    actions = repo.list_actions(task_id)
    result: dict = {
        "answer": answer,
        "verdict": "全部步骤通过",
        "actions": len(actions),
        "notices": notices,
    }
    existing = _existing_degradations(task_id)
    if existing:
        result["degradations"] = existing
    repo.set_result(task_id, result, finished=True)
    # ⭐ 2026-12-16 评审修复: 上面的 `_cas(VERIFYING→DONE)` 已写迁移事件条 ——
    #   不再另写 record_event (此前每次收敛写两行重复事件)。
    _release(task_id, "done")
    return {"task_id": task_id, "status": TaskStatus.DONE.value, "answer": answer}


def _compose_answer(plan: Plan) -> str:
    """最终答案 = 每一步的结果摘要。"""
    lines = [f"{s.index}. {s.title}: {s.summary}" for s in plan.steps if s.summary]
    return "\n".join(lines)


def _apply_compliance(answer: str, task: dict) -> tuple[str, list[str]]:
    """最终答案过合规层（**每条对外答案必过**，与对话同一套）。"""
    try:
        from app.kernel.safety import apply_compliance
        from app.packs.runtime import get_active_pack

        pack = get_active_pack()
        result = apply_compliance(
            answer,
            pack=pack,
            question=task.get("goal") or task.get("title") or "",
        )
        return result.answer, list(getattr(result, "added_notice_ids", []) or [])
    except Exception as exc:  # noqa: BLE001 - 合规层坏了也不能让任务崩
        logger.error("[harness_run] 合规层执行失败: %s: %s", type(exc).__name__, exc)
        return answer, []


def _release(task_id: str, outcome: str) -> None:
    """任务进终态 ⇒ 队列条目必须释放（否则队列永远显示它在跑）。"""
    try:
        from app.tasks import queue as task_queue

        task_queue.release(task_id, outcome=outcome)
    except Exception as exc:  # noqa: BLE001 - 释放失败不该带崩收敛
        logger.warning("[harness_run] 释放队列条目失败 task=%s: %s", task_id, exc)


# ============================================================
# 审批重入（决策 36）
# ============================================================


def _pending_actions(task_id: str) -> list[dict]:
    """真正**还在等人批**的动作（动作行 PENDING_APPROVAL 且审批单仍 pending）。"""
    out: list[dict] = []
    for a in repo.list_actions(task_id):
        if (a.get("status") or "") != "PENDING_APPROVAL":
            continue
        ap = repo.find_pending_approval_by_action(a["id"])
        if ap is not None and (ap.get("status") or "") == repo.APPROVAL_PENDING:
            out.append(a)
    return out


def reenter_after_approval(task_id: str, *, actor: str = "approver") -> dict:
    """审批**批准**后：重入当前步骤（全新上下文）。

    ⭐ 决策 36：「批准后重入当前步骤（全新上下文），已批动作的结果从动作账本读取」。
    ⇒ 本函数只做「继续跑」这一件事；已批动作的**重放**由 `app/actions/resume.py`
      经 ActionBus 完成（幂等键保证不重复执行副作用），结果落在动作账本里，
      验收阶段会读到。
    """
    task = repo.get_task(task_id)
    if task is None:
        return {"task_id": task_id, "skipped": "no_task"}
    status = task.get("status") or ""
    if status in TERMINAL_STATES:
        return {"task_id": task_id, "status": status, "skipped": "already_terminal"}
    if status == TaskStatus.WAITING_APPROVAL.value:
        # ⭐ 还有动作在等人批 ⇒ 任务**保持挂起**（不许提前重入：
        #   否则工作者会在没人批的动作上继续往下跑）。
        if _pending_actions(task_id):
            return {
                "task_id": task_id,
                "status": status,
                "skipped": "仍有动作等待审批",
            }
        if not _cas(task_id, "WAITING_APPROVAL", "EXECUTING", actor, "审批通过，重入当前步骤"):
            return {"task_id": task_id, "status": status, "skipped": "状态被并发推进"}
    return run_task(task_id, actor=actor)
