"""M16：客户运营三资源与服务工单→检修工单 ActionBus 联动。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.api.deps import UserContext
from app.modules.common.errors import ApiError
from app.modules.common.pagination import Page
from app.modules.logging.audit import audit
from app.modules.rbac.data_scope import apply_scope, assert_can_access, resolve_scopes
from app.storage import dbx

FIELDS = {
    "service_tickets": (
        "id",
        "ticket_no",
        "customer_id",
        "contact_id",
        "asset_no",
        "work_order_id",
        "title",
        "description",
        "priority",
        "status",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "deliveries": (
        "id",
        "customer_id",
        "title",
        "status",
        "planned_start",
        "planned_end",
        "progress",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "success_plans": (
        "id",
        "customer_id",
        "title",
        "renewal_date",
        "status",
        "health_score",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
}
MUTABLE = {
    "service_tickets": {
        "customer_id",
        "contact_id",
        "asset_no",
        "title",
        "description",
        "priority",
    },
    "deliveries": {"customer_id", "title", "status", "planned_start", "planned_end", "progress"},
    "success_plans": {"customer_id", "title", "renewal_date", "status", "health_score"},
}


def _dict(kind: str, row: Any) -> dict[str, Any]:
    return {name: row[i] for i, name in enumerate(FIELDS[kind])}


def list_records(kind: str, user: UserContext, page: int, page_size: int) -> Page[dict]:
    resource = {
        "service_tickets": "ops.ticket",
        "deliveries": "ops.delivery",
        "success_plans": "ops.success",
    }[kind]
    scope, params = apply_scope("x", resolve_scopes(user, resource, "read"), user)
    conn = dbx.connect()
    try:
        count_row = conn.execute(
            f"SELECT COUNT(*) FROM crm.{kind} x WHERE x.deleted_at IS NULL AND ({scope})",
            params,  # noqa: S608
        ).fetchone()
        assert count_row is not None
        total = int(count_row[0])
        rows = conn.execute(
            f"SELECT {', '.join('x.' + f for f in FIELDS[kind])} FROM crm.{kind} x "  # noqa: S608
            f"WHERE x.deleted_at IS NULL AND ({scope}) ORDER BY x.created_at DESC LIMIT ? OFFSET ?",
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
        return Page(
            items=[_dict(kind, row) for row in rows],
            page=page,
            page_size=page_size,
            total=total,
            total_pages=(total + page_size - 1) // page_size,
        )
    finally:
        conn.close()


def create_record(kind: str, user: UserContext, raw: dict[str, Any]) -> dict[str, Any]:
    data = {key: value for key, value in raw.items() if key in MUTABLE[kind]}
    if not str(data.get("title") or "").strip():
        raise ApiError(422, "ops.validation.required", "标题必填")
    now = datetime.now(UTC)
    data.update(
        id=str(uuid.uuid4()),
        owner_user_id=user.id,
        team_id=user.team_id,
        created_at=now,
        updated_at=now,
    )
    if kind == "service_tickets":
        data.update(ticket_no=f"ST-{uuid.uuid4().hex[:8].upper()}", status="open")
        data.setdefault("priority", "P2")
    elif kind == "deliveries":
        data.setdefault("status", "planned")
        data.setdefault("progress", 0)
    else:
        data.setdefault("status", "active")
        data.setdefault("health_score", 80)
    fields = [field for field in FIELDS[kind] if field in data]
    conn = dbx.connect()
    try:
        row = conn.execute(
            f"INSERT INTO crm.{kind} ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)}) RETURNING {', '.join(FIELDS[kind])}",  # noqa: S608
            [data[field] for field in fields],
        ).fetchone()
        conn.commit()
        audit.record(user.id, f"ops.{kind}.create", kind, data["id"], "SUCCESS")
        return _dict(kind, row)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_ticket_work_order(ticket_id: str, user: UserContext) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        row = conn.execute(
            f"SELECT {', '.join(FIELDS['service_tickets'])} FROM crm.service_tickets WHERE id = ? AND deleted_at IS NULL",  # noqa: S608
            (ticket_id,),
        ).fetchone()
        if row is None:
            raise ApiError(404, "ops.ticket.not_found", "服务工单不存在")
        ticket = _dict("service_tickets", row)
    finally:
        conn.close()
    # ⭐ 2026-12-21 评审修复: 服务工单是带 owner 的 crm 表, 发起检修工单是写操作,
    #   必须先过数据范围的写断言 (不能凭 id 改写他人/他团队工单)。
    assert_can_access(user, "ops.ticket", "write", ticket)
    if not ticket.get("asset_no"):
        raise ApiError(422, "ops.ticket.asset_required", "服务工单未关联设备")
    import importlib.util
    from pathlib import Path

    from app.agent.actions.bus import ActionBus, ActionRequest
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    server = next(
        (item for item in pack.mcp_servers if "create_work_order" in item.tool_map),
        None,
    )
    if server is None:
        raise ApiError(503, "ops.tool.unavailable", "当前包未声明检修工单工具")
    script = next((arg for arg in server.args if arg.endswith(".py")), "")
    tool_path = Path(pack.root) / script
    spec = importlib.util.spec_from_file_location("vrstaff_work_order_ops", tool_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from app.config import settings

    module.__dict__["_dsn"] = lambda: settings.PG_DSN
    create_work_order = module.create_work_order

    def executor(_tool: str, args: dict[str, Any]) -> str:
        text = create_work_order(**args)
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("error"):
            raise RuntimeError(str(parsed["error"]))
        return text

    bus = ActionBus(executor=executor)
    outcome = bus.invoke(
        ActionRequest(
            task_id=f"service:{ticket_id}",
            tool_name="create_work_order",
            args={
                "asset_no": ticket["asset_no"],
                "type": "故障检修",
                "priority": ticket["priority"],
                "description": ticket["title"],
            },
            server_id=server.id,
            declared_risk="EXTERNAL",
            requested_by=user.id,
            approved_by="policy:manual_ui",
            task_status="EXECUTING",
            action_id="create_work_order",
            permission="equipment:operate",
            approval="required",
            permissions=tuple(user.permissions),
        )
    )
    if outcome.status == "EXECUTED":
        payload = json.loads(outcome.result)
        work_order_id = payload.get("work_order_id") or payload.get("id")
        conn = dbx.connect()
        try:
            conn.execute(
                "UPDATE crm.service_tickets SET work_order_id = ?, status = 'in_progress', updated_at = ? WHERE id = ?",
                (work_order_id, datetime.now(UTC), ticket_id),
            )
            conn.commit()
        finally:
            conn.close()
        ticket["work_order_id"] = work_order_id
    audit.record(
        user.id, "ops.ticket.work_order", "ticket", ticket_id, outcome.status, outcome.reason
    )
    return {
        "ticket": ticket,
        "outcome": {
            "status": outcome.status,
            "reason": outcome.reason,
            "needs_approval": outcome.needs_approval,
            "action_id": outcome.action_id,
        },
    }
