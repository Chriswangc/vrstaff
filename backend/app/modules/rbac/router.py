"""M06：角色数据范围读取/编辑接口。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.modules.common.deps import UserContext, require_permission
from app.modules.common.errors import ApiError
from app.storage import dbx

router = APIRouter(prefix="/api/admin/roles", tags=["data-scope"])


class ScopeEntry(BaseModel):
    resource: str
    action: Literal["read", "write"] = "read"
    scope_type: Literal["ALL", "TEAM", "SELF"]


class ScopeUpdate(BaseModel):
    scopes: list[ScopeEntry] = Field(default_factory=list)


def _rows(conn, role_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT resource, action, scope_type FROM role_data_scopes WHERE role_id = ? "
        "ORDER BY resource, action",
        (role_id,),
    ).fetchall()
    return [{"resource": row[0], "action": row[1], "scope_type": row[2]} for row in rows]


@router.get("/{role_id}/data-scopes")
def get_data_scopes(
    role_id: str,
    _user: UserContext = Depends(require_permission("role:manage")),
) -> dict:
    conn = dbx.connect()
    try:
        exists = conn.execute("SELECT 1 FROM roles WHERE id = ?", (role_id,)).fetchone()
        if exists is None:
            raise ApiError(404, "rbac.role.not_found", "角色不存在")
        return {"role_id": role_id, "scopes": _rows(conn, role_id)}
    finally:
        conn.close()


@router.put("/{role_id}/data-scopes")
def put_data_scopes(
    role_id: str,
    body: ScopeUpdate,
    user: UserContext = Depends(require_permission("role:manage")),
) -> dict:
    conn = dbx.connect()
    try:
        exists = conn.execute("SELECT 1 FROM roles WHERE id = ?", (role_id,)).fetchone()
        if exists is None:
            raise ApiError(404, "rbac.role.not_found", "角色不存在")
        conn.execute("DELETE FROM role_data_scopes WHERE role_id = ?", (role_id,))
        for scope in body.scopes:
            conn.execute(
                "INSERT INTO role_data_scopes (role_id, resource, action, scope_type) VALUES (?, ?, ?, ?)",
                (role_id, scope.resource, scope.action, scope.scope_type),
            )
        conn.commit()
        from app.modules.logging.audit import audit

        audit.record(
            user.id, "rbac.data_scope.update", "role", role_id, "SUCCESS", "更新角色数据范围"
        )
        return {"role_id": role_id, "scopes": _rows(conn, role_id)}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
