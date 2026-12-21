"""
模块名: modules.workspace.service
作用: 聚合设备、报警、工单、任务与待审批，逐数据源隔离失败。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · M09

设计思路: 每个数据源独立 try/except；调用方得到 `sources[name].status`，
失败时不会把空列表误写成 0。CRM 指标在 M11/M14 落地后由后续扩展补齐。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.api.deps import UserContext

ACTIVE_TASK_STATUSES = {
    "PENDING",
    "PLANNING",
    "PLANNED",
    "EXECUTING",
    "WAITING_APPROVAL",
    "VERIFYING",
}


def _source(fn: Callable[[], Any]) -> dict[str, Any]:
    try:
        data = fn()
        return {"status": "ok", "data": data, "as_of": datetime.now(UTC).isoformat()}
    except PermissionError as exc:
        return {
            "status": "error",
            "data": None,
            "error": str(exc) or "forbidden",
            "error_code": "forbidden",
            "as_of": datetime.now(UTC).isoformat(),
        }
    except Exception as exc:  # noqa: BLE001 - 单个面板失败不能拖垮整张工作台
        return {
            "status": "error",
            "data": None,
            "error": str(exc),
            "error_code": "source_unavailable",
            "as_of": datetime.now(UTC).isoformat(),
        }


def _equipment_source() -> dict[str, Any]:
    from app.data import db

    rows = db.list_equipment(limit=500)
    states: Counter[str] = Counter()
    for row in rows:
        state = db.get_device_state(row["asset_no"])
        states[str(state["state"]) if state else "unrecorded"] += 1
    alarms = db.list_alarms(status="active", limit=500)
    orders = db.list_work_orders(limit=500)
    return {
        "total": len(rows),
        "by_state": dict(states),
        "active_alarms": len(alarms),
        "open_work_orders": sum(1 for order in orders if not order.get("closed_at")),
        "active_alarm_items": [
            {
                "id": str(row.get("id") or row.get("alarm_id") or index),
                "title": str(row.get("message") or row.get("title") or row.get("alarm_code") or "活动报警"),
                "asset_no": row.get("asset_no") or row.get("device_key"),
            }
            for index, row in enumerate(alarms[:5])
        ],
    }


def _visible_user_ids(user: UserContext) -> set[str]:
    if not user.team_id:
        return {user.id}
    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute("SELECT id FROM users WHERE team_id = ?", (user.team_id,)).fetchall()
        return {str(row[0]) for row in rows} | {user.id}
    finally:
        conn.close()


def _tasks_source(user: UserContext, perspective: str) -> dict[str, Any]:
    from app.agent.tasks import repo

    rows = repo.list_tasks(limit=500)
    if perspective == "self":
        rows = [row for row in rows if str(row.get("created_by") or "") == user.id]
    elif perspective == "team":
        allowed = _visible_user_ids(user)
        rows = [row for row in rows if str(row.get("created_by") or "") in allowed]
    by_status = Counter(str(row.get("status") or "") for row in rows)
    return {
        "total": len(rows),
        "active": sum(1 for row in rows if row.get("status") in ACTIVE_TASK_STATUSES),
        "by_status": dict(by_status),
        "recent": rows[:8],
    }


def _approvals_source(user: UserContext) -> dict[str, Any]:
    from app.agent.tasks import repo

    if "action:approve" not in user.permissions:
        return {"pending": 0, "recent": []}
    rows = repo.list_approvals(status="pending", limit=8)
    return {
        "pending": repo.count_approvals(status="pending"),
        "recent": rows,
    }


def build_workspace(user: UserContext, perspective: str = "all") -> dict[str, Any]:
    """返回工作台首版聚合；未知 perspective 由路由层校验为 422。"""
    sources = {
        "equipment": _source(_equipment_source),
        "tasks": _source(lambda: _tasks_source(user, perspective)),
        "approvals": _source(lambda: _approvals_source(user)),
        "crm": _source(
            lambda: __import__("app.modules.analytics.service", fromlist=["overview"]).overview(
                user, perspective
            )
        ),
    }
    equipment = sources["equipment"]["data"] or {}
    tasks = sources["tasks"]["data"] or {}
    approvals = sources["approvals"]["data"] or {}
    crm = sources["crm"]["data"] or {}
    priorities: list[dict[str, Any]] = []
    if sources["equipment"]["status"] == "ok":
        for alarm in equipment.get("active_alarm_items", []):
            priorities.append(
                {
                    "id": f"alarm:{alarm['id']}",
                    "kind": "alarm",
                    "title": alarm["title"],
                    "detail": alarm.get("asset_no"),
                    "domain": "equipment",
                    "severity": "critical",
                    "target_view": "ops-alarms",
                    "target_query": {"status": "active"},
                }
            )
    if sources["approvals"]["status"] == "ok":
        for approval in approvals.get("recent", [])[:3]:
            priorities.append(
                {
                    "id": f"approval:{approval.get('id')}",
                    "kind": "approval",
                    "title": str(approval.get("task_title") or f"审批 #{approval.get('id')}"),
                    "detail": "等待业务审批",
                    "domain": "finance",
                    "severity": "attention",
                    "target_view": "approvals",
                    "target_query": {},
                }
            )
    if sources["tasks"]["status"] == "ok":
        for task in tasks.get("recent", []):
            status = str(task.get("status") or "")
            if status not in {"FAILED", "WAITING_APPROVAL"}:
                continue
            priorities.append(
                {
                    "id": f"task:{task.get('task_id')}",
                    "kind": "task",
                    "title": str(task.get("title") or task.get("task_id") or "智能体任务"),
                    "detail": "执行失败" if status == "FAILED" else "等待审批",
                    "domain": "governance",
                    "severity": "critical" if status == "FAILED" else "attention",
                    "target_view": "tasks",
                    "target_query": {"status": status},
                }
            )
    return {
        "perspective": perspective,
        "available_perspectives": ["all", "team", "self"],
        "default_perspective": "all",
        "generated_at": datetime.now(UTC).isoformat(),
        "kpis": {
            "equipment_total": equipment.get("total"),
            "active_alarms": equipment.get("active_alarms"),
            "open_work_orders": equipment.get("open_work_orders"),
            "active_tasks": tasks.get("active"),
            "pending_approvals": approvals.get("pending"),
        },
        "equipment": equipment,
        "tasks": tasks,
        "approvals": approvals,
        "crm": crm,
        "priorities": priorities,
        "domains": {
            "equipment": {
                "status": sources["equipment"]["status"],
                "as_of": sources["equipment"]["as_of"],
                "primary_view": "devices",
                "metrics": {
                    "total": equipment.get("total"),
                    "active_alarms": equipment.get("active_alarms"),
                    "open_work_orders": equipment.get("open_work_orders"),
                },
            },
            "customer": {
                "status": sources["crm"]["status"],
                "as_of": sources["crm"]["as_of"],
                "primary_view": "business-overview",
                "metrics": crm.get("metrics") or {},
            },
            "work": {
                "status": "ok"
                if sources["tasks"]["status"] == "ok" and sources["approvals"]["status"] == "ok"
                else "error",
                "as_of": max(sources["tasks"]["as_of"], sources["approvals"]["as_of"]),
                "primary_view": "tasks",
                "metrics": {
                    "active_tasks": tasks.get("active"),
                    "pending_approvals": approvals.get("pending"),
                },
            },
        },
        "sources": {
            name: {k: v for k, v in value.items() if k != "data"} for name, value in sources.items()
        },
        "crm_ready": sources["crm"]["status"] == "ok",
    }
