"""
模块名: modules.rbac.data_scope
作用: 三档记录范围（ALL/TEAM/SELF）解析、SQL 过滤与单条访问断言。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · 决策 27/28 · M06
"""

from __future__ import annotations

from typing import Any

from app.modules.common.errors import ApiError
from app.rbac import SYSTEM_ROLE_ID_TO_NAME
from app.storage import dbx

SCOPES = frozenset({"ALL", "TEAM", "SELF"})

# ⭐ 2026-12-21 评审修复: user.roles 里系统角色是**短名** (admin/editor/viewer),
#   而 role_data_scopes.role_id 存的是 roles 表的 **id** (role_admin/…)
#   ⇒ 之前按短名查永远查不到, 给系统角色配的数据范围全部不生效。
_SYSTEM_ROLE_NAME_TO_ID = {name: role_id for role_id, name in SYSTEM_ROLE_ID_TO_NAME.items()}


def resolve_scopes(user: Any, resource: str, action: str) -> set[str]:
    """解析用户对该资源的生效范围。admin 恒 ALL；多角色并集。"""
    if "admin" in (user.roles or []):
        return {"ALL"}
    conn = dbx.connect()
    try:
        roles = list(user.roles or [])
        if not roles:
            return {"SELF"}
        role_ids = [_SYSTEM_ROLE_NAME_TO_ID.get(role, role) for role in roles]
        placeholders = ",".join("?" for _ in role_ids)
        rows = conn.execute(
            f"SELECT scope_type FROM role_data_scopes WHERE role_id IN ({placeholders}) "  # noqa: S608
            "AND resource = ? AND action = ?",
            (*role_ids, resource, action),
        ).fetchall()
        scopes = {str(row[0]).upper() for row in rows if str(row[0]).upper() in SCOPES}
        if scopes:
            return scopes
        return {"TEAM"} if "editor" in roles else {"SELF"}
    finally:
        conn.close()


def apply_scope(alias: str, scopes: set[str], user: Any) -> tuple[str, list[Any]]:
    """把范围集合变成 SQL 片段（不含 WHERE 关键字）。"""
    if "ALL" in scopes:
        return "TRUE", []
    clauses: list[str] = []
    params: list[Any] = []
    if "SELF" in scopes:
        clauses.append(f"{alias}.owner_user_id = ?")
        params.append(user.id)
    if "TEAM" in scopes and user.team_id:
        clauses.append(f"{alias}.team_id = ?")
        params.append(user.team_id)
    return (" OR ".join(clauses) if clauses else "FALSE", params)


def is_public_pool(row: dict[str, Any]) -> bool:
    return row.get("owner_user_id") in (None, "") and bool(row.get("is_public_pool"))


def assert_can_access(
    user: Any,
    resource: str,
    action: str,
    row: dict[str, Any],
) -> None:
    """单条写/读前的确定性范围检查；越权统一 403 新错误形状。"""
    scopes = resolve_scopes(user, resource, action)
    if "ALL" in scopes:
        return
    if action == "read" and is_public_pool(row):
        return
    if "SELF" in scopes and row.get("owner_user_id") == user.id:
        return
    if "TEAM" in scopes and user.team_id and row.get("team_id") == user.team_id:
        return
    raise ApiError(403, "crm.scope.forbidden", "无权访问这条记录", "记录不在你的数据范围内")
