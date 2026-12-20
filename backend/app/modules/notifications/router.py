"""M12：本人站内消息接口（不提供跨用户读取）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.modules.common.deps import UserContext, get_current_user
from app.modules.notifications import service

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
def list_notifications(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    user: UserContext = Depends(get_current_user),
) -> dict:
    items = service.list_messages(user.id, unread_only=unread_only, limit=limit)
    return {"items": items, "total": len(items)}


@router.get("/unread-count")
def get_unread(user: UserContext = Depends(get_current_user)) -> dict:
    return {"unread": service.unread_count(user.id)}


@router.post("/{notification_id}/read")
def read_one(notification_id: str, user: UserContext = Depends(get_current_user)) -> dict:
    return service.mark_read(user.id, notification_id)


@router.post("/read-all")
def read_all(user: UserContext = Depends(get_current_user)) -> dict:
    return service.mark_all_read(user.id)
