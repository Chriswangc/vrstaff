"""M13：通用业务审批接口。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.modules.approvals import service
from app.modules.common.deps import UserContext, get_current_user

router = APIRouter(prefix="/api/approvals/business", tags=["approvals"])


class Decision(BaseModel):
    approve: bool
    note: str = ""


@router.get("")
def list_business(
    kind: Literal["inbox", "initiated", "processed"] = "inbox",
    user: UserContext = Depends(get_current_user),
) -> dict:
    permission = f"approval:{kind}:read"
    if permission not in user.permissions and kind != "initiated":
        from app.modules.common.errors import ApiError

        raise ApiError(403, "approvals.list.forbidden", "缺少审批列表查看权限")
    return service.list_business(user, kind)


@router.get("/{approval_id}")
def detail(approval_id: str, user: UserContext = Depends(get_current_user)) -> dict:
    return service.detail(user, approval_id)


@router.post("/{approval_id}/decide")
def decide(approval_id: str, body: Decision, user: UserContext = Depends(get_current_user)) -> dict:
    return service.decide(user, approval_id, approve=body.approve, note=body.note)


@router.post("/{approval_id}/withdraw")
def withdraw(approval_id: str, user: UserContext = Depends(get_current_user)) -> dict:
    return service.withdraw(user, approval_id)
