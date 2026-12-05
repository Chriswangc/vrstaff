"""
================================================================
模块名: app/tasks/runner.py
作用: 任务运行器 —— 把 PENDING 任务真正驱动到终态
      (PENDING → PLANNING → PLANNED → EXECUTING → VERIFYING → DONE/FAILED,
       遇审批停在 WAITING_APPROVAL)
级别: 数字员工重构 · 实施验证补全(计划 §2.5 人工派单 / §4 恢复语义)
对应 SPEC: 重构计划 §2.2 任务状态机 / §4 状态、并发、失败与恢复语义
对应测试: tests/tasks/test_runner.py

设计思路:
  1. 为什么必须有这个模块?
     → 机制层(四表 / 状态机 / ActionBus / 队列)交付后, **没有任何生产代码
       驱动任务进图**: chat.py 不传 task_id, queue.claim_next() 无消费方,
       员工分支只有测试能走到 —— "任务是一等公民"端到端不通, 而每一层的
       单测全绿。运行器是缺的那根轴: 建任务 → 有人(或巡检)调它 → 任务
       沿状态机走完。
  2. 为什么 thread_id 用 task_id?
     → 计划 §2.4 的决策。任务的恢复依据是 checkpoint(thread_id=task_id) +
       task_actions / task_approvals(纯数据态), 两者都能跨进程重启。
       对话路径的 thread_id 仍是 conversation_id —— 两条线各自隔离,
       任务不混进会话的 checkpoint 谱系。
  3. 为什么规划是"单步计划"?
     → 当前员工节点是"检索一次 → 作答一次"的单趟调用(计划里的 ReAct
       回环属于转交策略切片)。计划就如实声明一个步骤, 而不是生成一份
       不会被执行的多步假计划 —— 假计划比没计划更误导验收。
  4. 为什么 WAITING_APPROVAL 是"返回"而不是"等待"?
     → 审批等待是纯数据态(不在图里 interrupt): 本函数返回 waiting,
       任务停留在 WAITING_APPROVAL; 审批人批完后由 actions/resume.py
       重放动作并 finalize。这与计划 §4"恢复时读 task_approvals 而非
       checkpoint"一致。

LangChain/LangGraph 抽象映射:
  - graph.ainvoke(state, config): 与 chat.py 同一执行入口, 但 config 的
    thread_id 绑 task_id(任务谱系), state 带 task_id/status(员工分支)
  - 状态推进一律走 repo.compare_and_set_status(乐观并发 + 状态机校验)

运行方式:
  python -m app.tasks.runner   (自检: 状态推进 / 终态跳过 / 验收分支)
================================================================
"""

from __future__ import annotations

import logging

from app.tasks import queue as task_queue
from app.tasks import repo
from app.tasks.state_machine import TERMINAL_STATES, TaskStatus

logger = logging.getLogger(__name__)

#: 单轮巡检最多执行的任务数。串行消费(计划 §4: 宁可慢, 不要竞态),
#: 上限只是防"队列被灌爆后一个巡检端点跑不完"的兜底。
MAX_DRAIN_PER_ROUND = 10


def _cas(task_id: str, from_status: str, to_status: str, actor: str, reason: str) -> bool:
    return repo.compare_and_set_status(
        task_id, from_status=from_status, to_status=to_status, actor=actor, reason=reason
    )


def _short_roles(user_id: str) -> list[str]:
    """user_id → RBAC 短角色名(admin/editor/viewer)。

    deps.py 的 get_current_user 做过同样的映射; 这里复用它的表 —— 复制一份
    会在角色种子改名时静默分叉。
    """
    if not user_id:
        return []
    try:
        from app.auth.user_repo import get_user_roles
        from app.rbac import SYSTEM_ROLE_ID_TO_NAME

        return [SYSTEM_ROLE_ID_TO_NAME.get(r, r) for r in get_user_roles(user_id)]
    except Exception as exc:  # noqa: BLE001 - 角色查询失败按"无角色"降级
        logger.warning("[runner] 查询用户角色失败 user_id=%s: %s", user_id, exc)
        return []


def _permitted_for_user(user_id: str, roles: list[str], team_id: str) -> list[str]:
    """无人值守场景按 created_by 重建 permitted_doc_ids。

    与 chat.py 的预算逻辑同一套底层(compute_permitted_doc_ids + row_adapter
    投影); 失败降级为仅公开文档并 **logger.error** —— 权限层挂了必须吭声,
    否则表现为"检索变差"而不是"权限计算失败"(AGENTS.md 约定 #14)。
    """
    if not user_id:
        return []
    try:
        from app.ingestion.ingest import list_documents
        from app.permissions.retrieval_filter import compute_permitted_doc_ids
        from app.permissions.row_adapter import to_checkable_doc

        docs = [
            to_checkable_doc(d, context="tasks/runner.py:permitted_doc_ids")
            for d in list_documents()
        ]
        # ⭐ 权限在这里解析**一次**再传下去 —— compute_permitted_doc_ids 内部
        #   是逐文档循环, 若让它每次自己解析就是 N 次 DB 查询。
        #   自定义角色的权限来自 role_permissions 表, 无人值守场景同样认。
        from app.rbac import resolve_user_permissions

        return compute_permitted_doc_ids(
            docs,
            {
                "id": user_id,
                "roles": roles,
                "team_id": team_id,
                "permissions": resolve_user_permissions(roles),
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "[runner] 计算 permitted_doc_ids 失败, 降级为仅公开文档: %s: %s",
            type(exc).__name__, exc,
        )
        try:
            # ⭐ 兜底口径只有一份 (retrieval_filter.public_fallback_doc_ids, 与 chat.py
            #   同源): 此前这里内联的兜底不看 is_public / read_deny_user, 字段缺失还
            #   默认公开 —— 无人值守的任务在降级期间读到了不该读的文档。
            from app.ingestion.ingest import list_documents as _docs
            from app.permissions.retrieval_filter import public_fallback_doc_ids

            return public_fallback_doc_ids(_docs())
        except Exception:  # noqa: BLE001 - 连文档表都读不到: 零权限(严格侧)
            return []


def _pending_actions(task_id: str) -> list[dict]:
    """真正**还在等人批**的动作: 动作行 PENDING_APPROVAL 且审批单仍是 pending。

    ⚠️ 只看动作行会把"审批单早已 expired/rejected"的动作也算成等待 ——
      过期清扫后任务永远带着"还在等人批"的假象, 收敛分支永远走不到,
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


def finalize_task(task_id: str, *, answer: str = "", actor: str = "system") -> dict:
    """把 EXECUTING/WAITING_APPROVAL 的任务收敛到终态(同步, 纯 SQLite)。

    验收判据(最小实现): 动作账本里**没有** FAILED/REJECTED 行 → DONE;
    有 → FAILED(原因列出坏行)。acceptance_criteria 的语义级判定属于
    L3 任务完成度评估(evaluation/task_metrics.py), 运行器只做可确定性
    判定 —— 让验收"看起来智能"但判不出真伪, 比诚实的确定性验收更糟。

    Returns:
        {"task_id", "status", "skipped"?}。skipped 表示本次没有推进。
    """
    task = repo.get_task(task_id)
    if task is None:
        raise LookupError(f"任务不存在: {task_id}")
    status = task.get("status") or ""
    if status in TERMINAL_STATES:
        return {"task_id": task_id, "status": status, "skipped": "already_terminal"}

    if status == TaskStatus.WAITING_APPROVAL.value:
        if _pending_actions(task_id):
            return {
                "task_id": task_id,
                "status": status,
                "skipped": "仍有动作等待审批",
            }
        # 全部待审动作已处理(批的批了/拒的拒了) → 恢复执行再验收
        if not _cas(
            task_id, "WAITING_APPROVAL", "EXECUTING", actor, "待审动作已全部处理, 恢复执行"
        ):
            return {"task_id": task_id, "status": status, "skipped": "状态被并发推进"}
        status = TaskStatus.EXECUTING.value

    if status == TaskStatus.EXECUTING.value:
        if not _cas(task_id, "EXECUTING", "VERIFYING", actor, "执行完毕, 进入验收"):
            return {"task_id": task_id, "status": status, "skipped": "状态被并发推进"}
    elif status != TaskStatus.VERIFYING.value:
        return {"task_id": task_id, "status": status, "skipped": f"status={status} 不可验收"}

    actions = repo.list_actions(task_id)
    bad = [
        f"{a.get('tool_name')}({a.get('status')})"
        for a in actions
        if (a.get("status") or "") in ("FAILED", "REJECTED")
    ]
    to_status = TaskStatus.FAILED.value if bad else TaskStatus.DONE.value
    reason = ("验收未通过, 存在失败/被拒动作: " + ", ".join(bad)) if bad else "验收通过(无失败动作)"
    if not _cas(task_id, "VERIFYING", to_status, actor, reason):
        return {"task_id": task_id, "status": "VERIFYING", "skipped": "状态被并发推进"}

    # ⭐⭐ 降级明细**必须在这里被带上**(2026-12-04 P1 批次)。
    #   为什么: 任务结果有**两个写入方** ——
    #     ① 图执行后: _execute_task_inner 落降级明细(merge_result);
    #     ② 状态收敛: 本函数落 answer/verdict/actions(**整体覆盖** result_json)。
    #   ② 若不带 ①, 降级明细就被抹掉 ⇒ 任务卡显示 DONE 而答案正文说
    #   「工具调用未完成」⇒ 状态说成功、答案说没干完(本批要修的不一致)。
    #   审批往返路径(app/actions/resume.py)也是调本函数 ⇒ 自动覆盖。
    result = {"answer": answer, "verdict": reason, "actions": len(actions)}
    existing_degradations = repo.get_result(task_id).get("degradations")
    if isinstance(existing_degradations, list) and existing_degradations:
        result["degradations"] = existing_degradations
    repo.set_result(task_id, result, finished=True)
    task_queue.release(task_id, outcome="done" if to_status == TaskStatus.DONE.value else "crashed")
    return {"task_id": task_id, "status": to_status, "verdict": reason}


#: ⭐⭐⭐ 8-X: 正在执行中的任务 id (**进程内**)。
#:
#:   `execute_task` 的 EXECUTING 重入是给「进程重启后恢复」留的口子 ——
#:   但**并发**的第二次运行也会命中同一条路径 ⇒ 两次 graph.ainvoke 写同一个
#:   thread_id 的 checkpoint、两次 LLM 调用、两次 set_result 覆盖同一份答案。
#:   动作级副作用不会重复(幂等键兜住了), 但图执行与 checkpoint 是真并发。
#:
#:   ⇒ 这里加一道护栏: 同一 task_id 已在跑 ⇒ 直接返回 skipped="任务正在运行中",
#:     **不进图**。检查与登记之间没有 await ⇒ 在事件循环里是原子的。
#:   ⚠️ **进程内** ⇒ 多进程部署还需要 DB 级租约(本批不做, 如实登记)。
_INFLIGHT_TASKS: set[str] = set()


async def execute_task(task_id: str, *, actor: str = "system") -> dict:
    """驱动一个任务沿状态机走到终态或 WAITING_APPROVAL。

    状态入口: PENDING(完整推进) / EXECUTING(重入, 如进程重启后恢复)。
    其余状态一律跳过 —— 尤其终态与 WAITING_APPROVAL(后者要等审批)。

    ⭐⭐⭐ 8-X: 同一任务**并发**跑第二次 ⇒ skipped="任务正在运行中"(不进图)。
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
        return await _execute_task_inner(task_id, actor=actor)
    finally:
        _INFLIGHT_TASKS.discard(task_id)


async def _execute_task_inner(task_id: str, *, actor: str = "system") -> dict:
    """execute_task 的本体。并发护栏在 execute_task 里(它得包住整个执行)。"""
    task = repo.get_task(task_id)
    if task is None:
        raise LookupError(f"任务不存在: {task_id}")
    status = task.get("status") or ""
    if status in TERMINAL_STATES:
        return {"task_id": task_id, "status": status, "skipped": "already_terminal"}

    if status == TaskStatus.PENDING.value:
        plan = {
            "steps": [
                {
                    "index": 0,
                    "kind": "employee_run",
                    "employee_id": task.get("employee_id"),
                    "goal": task.get("goal") or task.get("title") or "",
                }
            ]
        }
        if not _cas(task_id, "PENDING", "PLANNING", actor, "任务运行器开始规划"):
            return _skipped_status(task_id)
        repo.set_plan(task_id, plan)
        if not _cas(
            task_id, "PLANNING", "PLANNED", actor, "计划就绪(单步: 受理员工检索并执行)"
        ):
            return _skipped_status(task_id)
        if not _cas(task_id, "PLANNED", "EXECUTING", actor, "开始执行"):
            return _skipped_status(task_id)
    elif status != TaskStatus.EXECUTING.value:
        return {
            "task_id": task_id,
            "status": status,
            "skipped": f"status={status} 不在可执行集(PENDING/EXECUTING)",
        }

    # ---- 经图执行(员工分支) ----
    user_id = task.get("created_by") or ""
    roles = _short_roles(user_id)
    team_id = ""
    try:
        from app.auth.user_repo import get_user_by_id

        team_id = (get_user_by_id(user_id) or {}).get("team_id") or ""
    except Exception as exc:  # noqa: BLE001 - 用户表读不到按无团队降级
        logger.warning("[runner] 读取任务发起人失败 user_id=%s: %s", user_id, exc)

    state = _build_initial_state(
        user_message=task.get("goal") or task.get("title") or "",
        conversation_id=task.get("conversation_id") or "",
        user_id=user_id,
        user_roles=roles,
        team_id=team_id,
        permitted_doc_ids=_permitted_for_user(user_id, roles, team_id),
        task_id=task_id,
        status=TaskStatus.EXECUTING.value,
    )
    # thread_id=task_id(计划 §2.4): 任务谱系与对话谱系在 checkpoint 上隔离
    config = {"configurable": {"thread_id": task_id}}

    try:
        final = await _run_graph(state, config)
    except Exception as exc:  # noqa: BLE001 - 单任务失败不炸调用方
        err = f"{type(exc).__name__}: {exc}"
        logger.error("[runner] 任务 %s 图执行失败: %s", task_id, err)
        if _cas(task_id, "EXECUTING", "FAILED", actor, f"图执行失败: {err}"):
            repo.set_result(task_id, {"error": err}, finished=True)
            task_queue.release(task_id, outcome="crashed")
        return {"task_id": task_id, "status": TaskStatus.FAILED.value, "error": err}

    # ⭐ 切片 1：内核的答案在 **messages** 里（内核没有 `agent_outputs["final"]`）。
    #   合规层用同一个 id 原地替换最后一条消息 ⇒ 取 messages[-1]。
    outputs = (final.get("messages") or []) if isinstance(final, dict) else []
    last = outputs[-1] if outputs else None
    answer = str(getattr(last, "content", "") or "") if last is not None else ""

    # ⭐⭐ 降级明细落库(2026-12-04 P1 批次)。
    #   降级侧车在图状态的 `degradations` 字段里(list[dict], 每条带 stage/reason),
    #   此前**只经 trace span 暴露**(observability/tracer.py)⇒ 任务列表页看不到。
    #   ⇒ 在这里**原样**写进 result_json, 任务卡就能直接显示"有降级"。
    #   为什么要 merge 而不是 set: 后面 finalize_task 会整体覆盖 result_json,
    #   它负责把这份明细带过去(见 finalize_task 里的注释)。
    #   为什么放在"是否有待审批动作"的早退**之前**: 审批往返时
    #   finalize_task 由 app/actions/resume.py 稍后再调 ⇒ 早退了就没人落明细了。
    degradations = final.get("degradations") if isinstance(final, dict) else None
    if isinstance(degradations, list) and degradations:
        repo.merge_result(task_id, {"degradations": degradations})

    if _pending_actions(task_id):
        # 总线已把任务推进 WAITING_APPROVAL; 这里只如实报告等待态。
        # 队列条目保持 CLAIMED: 审批恢复 → finalize → release。
        current = (repo.get_task(task_id) or {}).get("status") or ""
        return {"task_id": task_id, "status": current, "waiting_approval": True}
    return finalize_task(task_id, answer=answer, actor=actor)


def _skipped_status(task_id: str) -> dict:
    return {
        "task_id": task_id,
        "status": (repo.get_task(task_id) or {}).get("status") or "",
        "skipped": "状态被并发推进",
    }


def _build_initial_state(**kwargs) -> dict:
    """包一层以便测试替身。

    ⭐ 切片 1：旧图（`app/graph/state.py`）已删 ⇒ 初值构造改用**内核**状态
    （`app/kernel/state.py`）。内核的入参名与旧图**同名同义**
    （user_message / conversation_id / user_id / user_roles / team_id /
      permitted_doc_ids / task_id / status）⇒ 调用点不用改。
    """
    from app.kernel.state import create_kernel_state

    return dict(create_kernel_state(**kwargs))


async def _run_graph(state: dict, config: dict) -> dict:
    """生产入口 await get_kernel_graph_async()（带 AsyncSqliteSaver）。测试替身替换这里。

    ⭐ 切片 1：旧图的 `get_graph_async()` 已删 ⇒ 走内核图（3 节点：
    agent / tools / safety）。
    """
    from app.kernel.router import get_kernel_graph_async

    graph = await get_kernel_graph_async()
    return await graph.ainvoke(state, config=config)


def sweep_expired_approvals(*, actor: str = "system") -> list[dict]:
    """过期审批清扫: 置 expired, 并把等它的任务收敛到 CANCELLED。

    语义决策(计划 §4 说"过期任务回 PLANNED 由员工重新规划", 但
    WAITING_APPROVAL→PLANNED **不在转移表里**, 这两处本来就冲突):
    过期 = 这条审批之路被封, 与"审批被拒"同类 —— 任务走 CANCELLED
    (转移表合法迁移), 要重做由人**新建子任务**(parent_task_id 保留追溯),
    而不是悄悄滚回 PLANNED 让 worker 再跑一轮没人批的动作。
    """
    expired = repo.sweep_expired_approvals()
    settled: list[dict] = []
    for ap in expired:
        task_id = ap["task_id"]
        task = repo.get_task(task_id)
        if task is None:
            continue
        if (task.get("status") or "") != TaskStatus.WAITING_APPROVAL.value:
            continue
        if _pending_actions(task_id):
            # 还有别的审批单在等, 任务保持挂起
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
    """EXECUTING 停滞动作行清扫 (SPEC orchestration-review-fix-spec S2 · C2)。

    为什么需要: claim_pending_action 置 EXECUTING 后进程若崩溃, 动作行永久卡
    EXECUTING —— 幂等键让重试只回显不重跑, watchdog 只看 tasks 表不看
    task_actions, 此前这条恢复路径**不存在**。为什么收敛为 FAILED 而不是
    重放执行: 认领后执行器可能已产生部分副作用(如 shell 命令已跑), 自动重跑
    会把"不确定是否执行过"变成"确定执行两次"; 收敛为 FAILED + 错误文案留审计,
    要重做由人/上层重新发起(与过期审批清扫"重做由人新建子任务"同一先例)。
    """
    from app.config import settings

    threshold = settings.EXECUTING_STUCK_THRESHOLD_SECONDS
    stuck = repo.find_stuck_executing_actions(threshold_seconds=threshold)
    settled: list[dict] = []
    for row in stuck:
        err = (
            f"EXECUTING 停留超过 {threshold}s(认领于 {row.get('claimed_at_proxy')}), "
            f"判定为进程崩溃遗留, 巡检收敛为 FAILED; 要重做请重新发起动作"
        )
        # 动作状态常量唯一出处 = bus.STATUS_* (与 finish_action 其它调用方一致)
        from app.actions.bus import STATUS_FAILED

        repo.finish_action(row["id"], STATUS_FAILED, error=err)
        logger.warning(
            "[runner] 动作行 %s(task=%s, tool=%s) 卡 EXECUTING 超阈值, 已收敛 FAILED",
            row["id"], row.get("task_id"), row.get("tool_name"),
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
    """定时巡检的完整一轮: 到期任务入队 → 串行认领执行。

    事件/定时触发面的"无人值守完成"就落在这一条上: webhook 入队, 巡检
    (调度器或手动端点)取走并跑完; 审批等待的任务在审批通过后由
    actions/resume.py 收尾。

    ⭐ Super-agent 批次 2: 看门狗扫描在 scan_due **之前**跑 —— 先把卡死
      的 EXECUTING 清理成 FAILED(并按需建重试子任务标记到期), scan_due
      才能把新到期任务(含刚建的重试子任务)收进队列。
    ⭐ S2 (SPEC orchestration-review-fix-spec): EXECUTING 停滞**动作行**清扫
      与看门狗同轮 —— 看门狗看 tasks 表, 它看 task_actions 表, 两张表两条
      崩溃遗留恢复路径, 正交不重复。
    ⭐ Super-agent 批次 3: Trigger 收件箱的 LLM 二筛也在这轮做 —— 采纳的
      收件经 queue.enqueue(dedup_key=hook:{source}:{event_id}) 入队,
      同一轮 drain 就能被认领执行。
    """
    from app.tasks import trigger_inbox
    from app.tasks import watchdog as task_watchdog

    expired = sweep_expired_approvals()
    # EXECUTING 停滞动作行清扫 (S2 · C2): 认领后进程崩溃遗留的行收敛 FAILED
    stuck_actions = sweep_stuck_executing_actions()
    # 看门狗: 开关关闭时零行为(内部自己判), 与未上线逐字一致
    watchdog_result = task_watchdog.sweep_stalled_tasks()
    # Trigger 第二级过滤(LLM 二筛): 开关关闭时零行为
    trigger_screen = trigger_inbox.screen_pending_with_llm()
    enqueued = task_queue.scan_due()
    executed: list[dict] = []
    for _ in range(max(1, limit)):
        item = task_queue.claim_next()
        if item is None:
            break
        tid = item["task_id"]
        try:
            executed.append(await execute_task(tid))
        except Exception as exc:  # noqa: BLE001 - 单任务崩溃不阻塞整轮巡检
            logger.exception("[runner] 巡检执行任务 %s 崩溃", tid)
            task_queue.release(tid, outcome="crashed")
            executed.append({"task_id": tid, "error": str(exc)})
    result = {
        "enqueued": enqueued,
        "executed": executed,
        "expired_approvals": len(expired),
        "stuck_executing_actions": len(stuck_actions),
        "watchdog": watchdog_result,
        "trigger_screen": trigger_screen,
    }
    # ⭐ B0-1: 巡检心跳（观测端点的「上次巡检时间 / 有无产出」）。
    #   心跳只记**这一轮有没有产出**, 不改巡检轮的任何行为;
    #   开关全关时 patrol.record_round 自己不落盘（与现状逐字一致）。
    _record_patrol_round(result)
    return result


def _record_patrol_round(result: dict) -> None:
    """把这一轮的产出情况落成心跳（失败不炸巡检轮）。"""
    from app.tasks import patrol

    watchdog = result.get("watchdog") or {}
    trigger = result.get("trigger_screen") or {}
    produced = _produced_count(result) > 0
    try:
        patrol.record_round(
            produced=produced,
            detail={
                "executed": len(result.get("executed") or []),
                "enqueued": int(result.get("enqueued") or 0),
                "expired_approvals": int(result.get("expired_approvals") or 0),
                "watchdog_checked": int(watchdog.get("checked") or 0),
                "trigger_accepted": int(trigger.get("accepted") or 0),
            },
        )
    except Exception as exc:  # noqa: BLE001 - 观测失败不许把巡检轮带崩
        logger.warning("[runner] 巡检心跳落盘失败(不影响本轮): %s: %s", type(exc).__name__, exc)


def _produced_count(result: dict) -> int:
    """这一轮的**产出计数**（入队 + 执行 + 清扫 + 判罚 + 采纳）。

    ⭐ 为什么是计数而不是布尔: 计数能被面板直接显示（"这一轮干了几件事"）,
      也让"有没有产出"只有一个推导口径（`> 0`）—— 两处各判一次迟早漂。
    """
    watchdog = result.get("watchdog") or {}
    trigger = result.get("trigger_screen") or {}
    return (
        len(result.get("executed") or [])
        + int(result.get("enqueued") or 0)
        + int(result.get("expired_approvals") or 0)
        + int(result.get("stuck_executing_actions") or 0)
        + len(watchdog.get("retried") or [])
        + len(watchdog.get("dead_lettered") or [])
        + len(watchdog.get("expired_speculative") or [])
        + int(trigger.get("accepted") or 0)
    )


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys
    import tempfile
    from pathlib import Path

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vrstaff_runner_") as tmp:
        with repo.using_db(str(Path(tmp) / "runner.db")):
            repo.ensure_schema()
            task_queue.ensure_schema()

            tid = repo.create_task(
                title="t", goal="g", employee_id="it_support", source="manual", created_by=""
            )

            # 图替身: 不跑真图, 只返回一个 agent_outputs
            async def _fake_graph(state, config):
                return {"agent_outputs": {"final": "done-answer"}}

            import asyncio

            import app.tasks.runner as runner_mod

            runner_mod._run_graph = _fake_graph
            res = asyncio.run(runner_mod.execute_task(tid))
            if res.get("status") != "DONE":
                problems.append(f"正常任务应 DONE, 实际 {res}")
            _done = repo.get_task(tid)
            assert _done is not None, "自检任务必然存在"
            if _done["result_json"] == "{}":
                problems.append("终态任务没有落 result_json")
            again = asyncio.run(runner_mod.execute_task(tid))
            if again.get("skipped") != "already_terminal":
                problems.append(f"终态任务应跳过, 实际 {again}")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: 状态推进 / 结果落库 / 终态幂等 全部通过")
