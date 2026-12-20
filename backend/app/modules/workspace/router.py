"""
模块名: modules.workspace.router
作用: `GET /api/workspace` 工作台聚合接口。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · M09
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from app.modules.common.deps import UserContext, get_current_user
from app.modules.workspace.service import build_workspace

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


@router.get("")
def get_workspace(
    perspective: Literal["all", "team", "self"] = Query(default="all"),
    user: UserContext = Depends(get_current_user),
) -> dict:
    return build_workspace(user, perspective)
