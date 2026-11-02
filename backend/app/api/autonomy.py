"""
================================================================
模块名: autonomy.py
作用: 「自主运行」观测端点 —— Watchdog 事件流 / Trigger 过滤漏斗 /
      投机任务列表的汇总读侧（specs/super-agent-alignment-spec.md §7）。
级别: Super-agent 架构对齐 批次 6
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/api/test_autonomy_endpoint.py

设计思路:
  1. 为什么三个源聚到一个端点?
     → 面板一次拉取, 三块数据同源同时刻, 不会出现"漏斗是 10:00 的、
       看门狗是 10:01 的"这种拼贴时间线。
  2. ⭐ 状态码纪律: 这是**部分失败的数据端点**, 不是二元就绪端点 ——
     降级必须 **200 + body 说真话**(各源独立 degraded 标记), 503 会把
     整页变成错误页, 用户连"哪一路挂了"都看不到。判据只有一条:
     "这个端点的答案是不是二元的" —— 不是(与 GET /api/office 同款)。
  3. 为什么每个源独立 try/except?
     → SQLite 整体不可达时全站都挂, 那时 /api/health 报 503 才对;
       单源(如 trigger_inbox 表还没建)失败不该拖垮另外两块真话。
================================================================
"""

import logging
import sqlite3

from fastapi import APIRouter, Depends

from app.api.deps import UserContext, require_permission
from app.config import settings

router = APIRouter(prefix="/api/observability", tags=["observability"])

logger = logging.getLogger(__name__)


def _watchdog_events(limit: int = 20) -> dict:
    """看门狗事件流: task_events 里 actor='watchdog' 的最近判罚。"""
    from app.tasks import repo

    repo.ensure_schema()
    conn = sqlite3.connect(settings.SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT e.task_id, e.from_status, e.to_status, e.reason, e.created_at, "
            "t.title, t.source FROM task_events e "
            "LEFT JOIN tasks t ON t.task_id = e.task_id "
            "WHERE e.actor = 'watchdog' ORDER BY e.id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    finally:
        conn.close()
    return {"events": [dict(r) for r in rows], "degraded": False}


def _trigger_funnel() -> dict:
    from app.tasks import trigger_inbox

    return {"funnel": trigger_inbox.funnel_counts(), "degraded": False}


def _speculative_tasks(limit: int = 20) -> dict:
    from app.tasks import repo
    from app.tasks.state_machine import TaskStatus

    repo.ensure_schema()
    tasks = repo.list_tasks(source="speculative", limit=limit)
    active = {
        TaskStatus.PENDING.value,
        TaskStatus.PLANNING.value,
        TaskStatus.PLANNED.value,
        TaskStatus.EXECUTING.value,
        TaskStatus.WAITING_APPROVAL.value,
        TaskStatus.VERIFYING.value,
    }
    return {
        "tasks": [
            {
                "task_id": t.get("task_id"),
                "title": t.get("title"),
                "status": t.get("status"),
                "employee_id": t.get("employee_id"),
                "conversation_id": t.get("conversation_id"),
                "created_at": t.get("created_at"),
                "is_active": (t.get("status") or "") in active,
            }
            for t in tasks
        ],
        "degraded": False,
    }


def _switch_snapshot() -> dict:
    from app import settings_store

    return {"values": settings_store.get_all_switches(), "degraded": False}


@router.get("/autonomy")
def autonomy_snapshot(
    _: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """自主运行快照(观测页「自主运行」面板数据源)。

    恒 200: 每源独立 degraded —— 单源失败在 body 里说真话, 不用状态码
    把整页打成错误(健康语义分界线: 本端点的答案不是二元的)。
    """
    watchdog: dict = {"events": [], "degraded": True}
    trigger: dict = {"funnel": {}, "degraded": True}
    speculative: dict = {"tasks": [], "degraded": True}
    switches: dict = {"degraded": True}
    for name, fn, slot in (
        ("watchdog", _watchdog_events, "watchdog"),
        ("trigger", _trigger_funnel, "trigger"),
        ("speculative", _speculative_tasks, "speculative"),
        ("switches", _switch_snapshot, "switches"),
    ):
        try:
            result = fn()
            if slot == "watchdog":
                watchdog = result
            elif slot == "trigger":
                trigger = result
            elif slot == "switches":
                switches = result
            else:
                speculative = result
        except Exception as exc:  # noqa: BLE001 - 单源失败不拖垮真话(设计思路 3)
            logger.warning("[autonomy] %s 数据源失败: %s: %s", name, type(exc).__name__, exc)
    return {
        "watchdog": watchdog,
        "trigger": trigger,
        "speculative": speculative,
        # 机制开关快照(面板用它显示"当前哪些机制在跑", 不另开端点)
        "switches": switches,
    }
