"""M18：经营看板接口。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from app.modules.analytics import service
from app.modules.common.deps import UserContext, require_permission

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/business-overview")
def business_overview(
    perspective: Literal["all", "team", "self"] = Query(default="all"),
    user: UserContext = Depends(require_permission("bi:overview:read")),
) -> dict:
    return service.overview(user, perspective)
