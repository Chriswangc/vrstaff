"""
================================================================
模块名: app/tasks/watchdog.py
作用: 任务级看门狗 —— 卡死/连续失败检测与善后（重试子任务 / 死信）。
      纯函数判据层 + 巡检轮执行层, 支撑 Super-agent「持久」特征
      （specs/super-agent-alignment-spec.md §3）。
级别: Super-agent 架构对齐 批次 2
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/tasks/test_watchdog.py

设计思路:
  1. 为什么是纯函数判据 + 执行层两半?
     → 与 office.py / escalation.py 同款分层: 判据"卡没卡死"必须能在没有
       DB、没有 LLM、没有时钟(Environment 注入 now)的环境下被完整覆盖,
       否则只能靠慢且脆的集成测试。执行层只做判据说了算的事。
  2. 为什么 stalled 的善后是 EXECUTING→FAILED + 新建子任务, 而不是改回
     PENDING?
     → 状态机转移表是穷尽的, EXECUTING→PENDING **不在表里** —— 发明一条
       非法迁移等于把 I1/I2 不变量凿了个洞。FAILED 是终态, 重试语义由
       **子任务**承担(parent_task_id 保留谱系), 与过期审批清扫
       (sweep_expired_approvals)"重做由人新建子任务"同一条先例 ——
       区别只在看门狗替人新建。
  3. 为什么"重试超上限"沿 parent 链数, 而不是给 tasks 加一列 retry_count?
     → 零 schema 变更(spec 承诺); 审计链上本来就有全部事实, 再存一份
       计数就是第二真相源, 迟早漂。
  4. 为什么进程内 _INFLIGHT_TASKS 里的任务要跳过?
     → 正在跑 ≠ 卡死。看门狗与执行器在同一个巡检循环里, EXECUTING 且
       事件新鲜的任务根本不该被它看到; 但"最新事件就是旧"的长任务
       (合法的慢)与"进程崩在半路"的任务在 DB 上无法区分 —— 能区分的
       只有"本进程还有没有人拿着它"。多进程部署需要 DB 级租约(不做,
       spec §9 已知限制)。
  5. 投机任务超时取消也挂在这轮扫描里(批次 4): [投机] 前缀 + 超过
     SPECULATIVE_TTL_HOURS → CANCELLED。放这里是因为它们共享"巡检轮里
     的一次扫描 + 开关闸"同一个形态, 不是因为语义相同(语义见 speculative.py)。

LangChain/LangGraph 抽象映射:
  - 与 LangGraph 无耦合: 看的是 DB 里的任务事实, 不是图 state
运行方式: python -m app.tasks.watchdog   (自检)
================================================================
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.config import settings
from app.tasks.state_machine import TERMINAL_STATES, TaskStatus

logger = logging.getLogger(__name__)

#: 投机任务 title 前缀(批次 4 建任务时打上; 看门狗按它识别投机任务)
SPECULATIVE_TITLE_PREFIX = "[投机]"

#: 看门狗 actor(写 task_events 用, 可回溯是谁判的)
ACTOR = "watchdog"


@dataclass(frozen=True)
class WatchdogVerdict:
    """判据输出。action ∈ none | kill | dead_letter。

    kill 与 dead_letter 都把任务送进 FAILED 终态; 区别在 kill 会建重试
    子任务, dead_letter 不会。两者共用一个终态是刻意的: 状态机没有
    "死信"状态, 死信是 FAILED + 一条写明原因的审计事件, 不该发明新状态。
    """

    action: str
    reason: str


def evaluate_watchdog(
    task: dict,
    *,
    last_event_at: str | None,
    failure_chain_len: int,
    now: datetime,
    stall_seconds: int | None = None,
    max_failures: int | None = None,
) -> WatchdogVerdict:
    """纯函数判据: 这个任务此刻该被看门狗怎么处置?

    Args:
        task: tasks 行(dict, 至少含 status / title / created_at)。
        last_event_at: 该任务最新一条 task_events 的 created_at(ISO 串);
            None 表示没有任何事件(建出来就没动过)。
        failure_chain_len: 沿 parent 链已连续 FAILED 的任务数(执行层算好传入;
            纯函数不算链 —— 那需要查库)。
        now: 当前时刻(注入, 保证可测)。
        stall_seconds / max_failures: 阈值, 缺省读 config。
    """
    stall_seconds = settings.WATCHDOG_STALL_SECONDS if stall_seconds is None else stall_seconds
    max_failures = settings.WATCHDOG_MAX_FAILURES if max_failures is None else max_failures
    status = task.get("status") or ""
    if status in TERMINAL_STATES:
        return WatchdogVerdict("none", "终态任务不归看门狗管")
    if status != TaskStatus.EXECUTING.value:
        return WatchdogVerdict("none", f"status={status} 不在停滞检测范围")

    stalled = _is_stalled(last_event_at, now, stall_seconds)
    if not stalled:
        return WatchdogVerdict("none", "事件新鲜, 不判停滞")

    # 死信判据: 本任务若再判失败, 失败链将达到 max_failures → 不再重试
    if failure_chain_len + 1 >= max_failures:
        return WatchdogVerdict(
            "dead_letter",
            f"执行停滞超 {stall_seconds}s 且重试已达上限({failure_chain_len} 次失败), 死信",
        )
    return WatchdogVerdict("kill", f"执行停滞超 {stall_seconds}s, 判失败并新建重试子任务")


def _is_stalled(last_event_at: str | None, now: datetime, stall_seconds: int) -> bool:
    if not last_event_at:
        return True
    try:
        last = datetime.fromisoformat(last_event_at)
    except ValueError:
        # 解析不了的时间戳按"停滞"处理: 看门狗站在失败方向,
        # 宁可误杀一条脏数据也不让任务永久卡死(审计里留得下原因)
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return (now - last).total_seconds() > stall_seconds


def failure_chain_len(task_id: str) -> int:
    """沿 parent_task_id 向上数连续 FAILED 的任务数。

    ⚠️ 自身不是 FAILED 时(典型: 正在执行的停滞任务)不算 break —— 那样
    永远数到 0, 死信判据失效; 此时只数 FAILED **祖先**, 然后遇到第一个
    非 FAILED 的祖先为止。
    """
    from app.tasks import repo

    count = 0
    current_id: str | None = task_id
    is_self = True
    seen: set[str] = set()  # 防御: 谱系环(不该有, 但环会让循环永不终止)
    while current_id and current_id not in seen:
        seen.add(current_id)
        task = repo.get_task(current_id)
        if task is None:
            break
        if (task.get("status") or "") == TaskStatus.FAILED.value:
            count += 1
            is_self = False
            current_id = task.get("parent_task_id")
        elif is_self:
            # 自身还没失败(正在跑/停滞中): 跳过自己, 接着数祖先
            is_self = False
            current_id = task.get("parent_task_id")
        else:
            break
    return count


# ============================================================
# 执行层(碰 DB; 判据全部来自上面的纯函数)
# ============================================================


def sweep_stalled_tasks(*, now: datetime | None = None) -> dict:
    """巡检轮里的一轮看门狗扫描。开关关闭 → 零行为。

    Returns:
        {"checked": int, "retried": [...], "dead_lettered": [...], "expired_speculative": [...]}
    """
    from app import settings_store

    if not settings_store.is_switch_enabled("super_agent.watchdog"):
        return {"checked": 0, "retried": [], "dead_lettered": [], "expired_speculative": []}

    now = now or datetime.now(UTC)
    from app.tasks import repo

    repo.ensure_schema()
    inflight = _inflight_task_ids()
    checked = 0
    retried: list[dict] = []
    dead_lettered: list[dict] = []

    executing = repo.list_tasks(status=TaskStatus.EXECUTING.value, limit=200)
    for task in executing:
        task_id = task.get("task_id") or ""
        if task_id in inflight:
            continue  # 正在本进程跑 ≠ 卡死(见设计思路 4)
        checked += 1
        events = repo.list_events(task_id)
        last_event_at = events[-1]["created_at"] if events else None
        verdict = evaluate_watchdog(
            task,
            last_event_at=last_event_at,
            failure_chain_len=failure_chain_len(task_id),
            now=now,
        )
        if verdict.action == "none":
            continue
        if not repo.compare_and_set_status(
            task_id,
            from_status=TaskStatus.EXECUTING.value,
            to_status=TaskStatus.FAILED.value,
            actor=ACTOR,
            reason=verdict.reason,
        ):
            continue  # 被并发推进了(如刚恢复执行) —— 尊重并发赢家
        repo.set_result(task_id, {"verdict": verdict.reason, "watchdog": True}, finished=True)
        # ⭐ 2026-12-16 评审修复: 任务已进终态 (FAILED) ⇒ 队列条目必须释放 ——
        #   此前漏调 ⇒ 队列条目永久停在 CLAIMED (queue.release 的 docstring:
        #   "任务进终态时必须调它")。
        try:
            from app.tasks import queue as task_queue

            task_queue.release(task_id, outcome="watchdog_failed")
        except Exception as exc:  # noqa: BLE001 - 释放失败不该炸巡检轮
            logger.warning("[watchdog] 释放队列条目失败 task_id=%s: %s", task_id, exc)
        if verdict.action == "kill":
            child_id = _spawn_retry_child(task)
            retried.append({"task_id": task_id, "child_task_id": child_id})
        else:
            dead_lettered.append({"task_id": task_id})

    expired_speculative = sweep_expired_speculative(now=now)
    return {
        "checked": checked,
        "retried": retried,
        "dead_lettered": dead_lettered,
        "expired_speculative": expired_speculative,
    }


def _inflight_task_ids() -> set[str]:
    """进程内正在执行的任务集合(harness 运行器的并发护栏集合)。

    ⚠️ 切片 3：旧的 `app/tasks/runner.py`（单步执行路径）已删除 ⇒
      在跑的任务集合改读 `harness_run._INFLIGHT_TASKS`（**同一份**护栏，
      换一份就等于看门狗看不见正在跑的任务 ⇒ 会误判卡死）。
    """
    try:
        from app.tasks import harness_run

        return set(harness_run._INFLIGHT_TASKS)
    except Exception:  # noqa: BLE001 - 读不到就当空集(判据由事件时间兜底)
        return set()


def _spawn_retry_child(task: dict) -> str:
    """为停滞任务新建重试子任务并标记到期（下一轮 scan_due 自然入队）。

    ⚠️ 不走 queue.enqueue —— 它内部自己 create_task, 再调一次会造出两个
    任务(一个孤儿)。正确姿势: repo.create_task(带 parent_task_id 谱系) +
    repo.mark_due, 入队交给既有巡检的 scan_due 流程(dedup_key 由它生成)。
    失败不抛 —— 看门狗不能反过来把巡检轮炸掉(降级不崩但吭声: 返回空串)。
    """
    from app.tasks import repo

    try:
        child_id = repo.create_task(
            title=f"{task.get('title') or ''}（看门狗重试）",
            goal=task.get("goal") or task.get("title") or "",
            acceptance_criteria=task.get("acceptance_criteria") or "",
            employee_id=task.get("employee_id") or "",
            source="watchdog_retry",
            created_by=task.get("created_by") or "",
            parent_task_id=task.get("task_id"),
            # ⭐ 2026-12-16 评审修复: 重试子任务必须**继承父任务的工作流快照** ——
            #   此前漏传 ⇒ 自定义工作流任务被重试后退化成 LLM 重新规划, 冻结步骤丢失。
            workflow_id=task.get("workflow_id"),
            workflow_version=task.get("workflow_version"),
            workflow_snapshot_json=task.get("workflow_snapshot_json") or "",
        )
        # mark_due 即刻到期 ⇒ 下一轮 scan_due 入队执行
        repo.mark_due(child_id, repo._now())
        return child_id
    except Exception as exc:  # noqa: BLE001
        logger.error("[watchdog] 建重试子任务失败 task_id=%s: %s", task.get("task_id"), exc)
        return ""


def sweep_expired_speculative(*, now: datetime | None = None) -> list[str]:
    """投机任务超时取消(PENDING→CANCELLED 是转移表合法迁移)。

    与 stalled 检测独立: 投机任务大多停在 PENDING(后台预跑), 判"超时"
    用 created_at 而不是事件时间。空串/解析不了的时间按未超时处理 ——
    取消是删事实的动作, 宁可漏(下轮再扫)不可错杀。

    ⚠️ 2026-12-06 切片 1: 投机执行机制随旧编排退役, `super_agent.speculative`
    开关也已摘除 ⇒ 这里**不再有开关闸**。
      为什么保留这段清理: 库里可能**残留**旧机制建的投机任务
      （存量数据不会随代码删除而消失）⇒ 超时清理仍要跑。
      没有投机任务时它是**空转**（扫一遍 PENDING，无 `[投机]` 前缀就跳过）。
    """
    now = now or datetime.now(UTC)
    ttl = timedelta(hours=settings.SPECULATIVE_TTL_HOURS)
    from app.tasks import repo

    repo.ensure_schema()
    expired: list[str] = []
    for task in repo.list_tasks(status=TaskStatus.PENDING.value, limit=200):
        title = task.get("title") or ""
        if not title.startswith(SPECULATIVE_TITLE_PREFIX):
            continue
        created = task.get("created_at") or ""
        try:
            created_dt = datetime.fromisoformat(created)
        except ValueError:
            continue
        if created_dt.tzinfo is None:
            created_dt = created_dt.replace(tzinfo=UTC)
        if now - created_dt <= ttl:
            continue
        if repo.compare_and_set_status(
            task["task_id"],
            from_status=TaskStatus.PENDING.value,
            to_status=TaskStatus.CANCELLED.value,
            actor=ACTOR,
            reason=f"投机任务超时({settings.SPECULATIVE_TTL_HOURS}h)未交付, 自动取消",
        ):
            repo.set_result(
                task["task_id"], {"verdict": "投机超时取消", "watchdog": True}, finished=True
            )
            expired.append(task["task_id"])
    return expired


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys
    import tempfile
    from pathlib import Path

    problems: list[str] = []
    now = datetime.now(UTC)
    from app.tasks import repo

    with tempfile.TemporaryDirectory(prefix="vrstaff_watchdog_") as tmp:
        with repo.using_db(str(Path(tmp) / "wd.db")):
            repo.ensure_schema()
            fresh = {
                "task_id": "a",
                "status": "EXECUTING",
                "title": "t",
                "created_at": now.isoformat(),
            }
            v = evaluate_watchdog(
                fresh, last_event_at=now.isoformat(), failure_chain_len=0, now=now
            )
            if v.action != "none":
                problems.append(f"新鲜事件应 none, 实际 {v}")
            v = evaluate_watchdog(
                fresh,
                last_event_at=(now - timedelta(seconds=3600)).isoformat(),
                failure_chain_len=0,
                now=now,
            )
            if v.action != "kill":
                problems.append(f"停滞应 kill, 实际 {v}")
            v = evaluate_watchdog(
                fresh,
                last_event_at=(now - timedelta(seconds=3600)).isoformat(),
                failure_chain_len=2,
                now=now,
            )
            if v.action != "dead_letter":
                problems.append(f"重试超限应 dead_letter, 实际 {v}")
            v = evaluate_watchdog(
                {**fresh, "status": "DONE"},
                last_event_at=(now - timedelta(seconds=3600)).isoformat(),
                failure_chain_len=0,
                now=now,
            )
            if v.action != "none":
                problems.append(f"终态应 none, 实际 {v}")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: watchdog 纯函数判据 全部通过")
