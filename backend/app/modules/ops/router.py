"""M08：报警 / 检修工单 REST；写操作走 ActionBus。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.data import db
from app.modules.common.deps import UserContext, require_permission
from app.modules.ops import service

router = APIRouter(prefix="/api", tags=["ops-equipment"])


class CreateWorkOrder(BaseModel):
    asset_no: str
    type: str
    priority: str = "P2"
    description: str = ""


def _jsonable(row: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()}


@router.get("/alarms")
def list_alarms(
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _user: UserContext = Depends(require_permission("equipment:read")),
) -> dict:
    rows = db.list_alarms(status=status or None, limit=limit)
    return {"alarms": [_jsonable(row) for row in rows], "total": len(rows)}


@router.post("/alarms/{alarm_id}/ack")
def acknowledge_alarm(
    alarm_id: int, user: UserContext = Depends(require_permission("equipment:operate"))
) -> dict:
    return service.invoke_tool(
        user,
        tool_name="acknowledge_alarm",
        action_id="acknowledge_alarm",
        args={"alarm_id": alarm_id},
        risk="WRITE",
    )


@router.get("/work-orders")
def list_work_orders(
    status: str | None = None,
    asset_no: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _user: UserContext = Depends(require_permission("equipment:read")),
) -> dict:
    rows = db.list_work_orders(status=status or None, asset_no=asset_no or None, limit=limit)
    return {"work_orders": [_jsonable(row) for row in rows], "total": len(rows)}


@router.get("/work-orders/{work_order_id}")
def get_work_order(
    work_order_id: int, _user: UserContext = Depends(require_permission("equipment:read"))
) -> dict:
    row = db.get_work_order(work_order_id)
    if row is None:
        from app.modules.common.errors import ApiError

        raise ApiError(404, "ops.work_order.not_found", "工单不存在")
    return _jsonable(row)


@router.post("/work-orders")
def create_work_order(
    body: CreateWorkOrder, user: UserContext = Depends(require_permission("equipment:operate"))
) -> dict:
    return service.invoke_tool(
        user,
        tool_name="create_work_order",
        action_id="create_work_order",
        args=body.model_dump(),
        risk="EXTERNAL",
    )


@router.post("/work-orders/{work_order_id}/close")
def close_work_order(
    work_order_id: int, user: UserContext = Depends(require_permission("equipment:operate"))
) -> dict:
    return service.invoke_tool(
        user,
        tool_name="close_work_order",
        action_id="close_work_order",
        args={"work_order_id": work_order_id},
        risk="WRITE",
    )
