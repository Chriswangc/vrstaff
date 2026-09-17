"""
================================================================
文档权限校验链 (4 级优先级)
对应规约: specs/auth-permissions-spec.md 第 2.2 节
================================================================
设计思路:
1. 校验链顺序: 黑名单 > 密级 > 状态 > 可见性 (deny > security_level > status > visibility)
2. 返回 (allowed: bool, reason: str), reason 用于审计日志,
   取值: "denied" / "security_level" / "status" / "allowed"
3. admin 角色通过 doc:delete:any 权限位绕过可见性检查 (但仍受黑名单+密级约束)
================================================================
"""

from typing import Tuple, Dict, Any

from app.rbac import get_user_permissions


def check_document_permission(doc: Dict[str, Any], user: Dict[str, Any]) -> Tuple[bool, str]:
    """4 级权限校验链. 返回 (allowed, reason).

    优先级:
      1. 黑名单 (read_deny_user 包含 user.id) → REJECT
      2. 密级 (用户角色缺 doc:read:<level>)     → REJECT
      3. 状态 (draft 仅作者+admin; archived 仅 admin) → REJECT 或 PASS
      4. 可见性 (is_public / team / author / admin) → PASS / REJECT
    """
    user_id = user.get("id")
    user_roles = user.get("roles", [])
    user_team = user.get("team_id")
    perms = get_user_permissions(user_roles)
    is_admin = "doc:delete:any" in perms  # admin 标志

    # --- 1. 黑名单 (最高优先级, 即使 admin 也拒绝) ---
    deny_list = doc.get("read_deny_user") or []
    if user_id and user_id in deny_list:
        return False, "denied"

    # --- 2. 密级 ---
    sec_level = doc.get("security_level", "public")
    required_perm = f"doc:read:{sec_level}"
    if required_perm not in perms:
        return False, "security_level"

    # --- 3. 状态 ---
    status = doc.get("status", "published")
    if status == "draft":
        if user_id == doc.get("author_id") or is_admin:
            pass  # 通过, 进入可见性检查
        else:
            return False, "status"
    elif status == "archived":
        if not is_admin:
            return False, "status"

    # --- 4. 可见性 ---
    if doc.get("is_public"):
        return True, "allowed"
    if user_team and user_team == doc.get("team_id"):
        return True, "allowed"
    if user_id == doc.get("author_id"):
        return True, "allowed"
    if is_admin:
        return True, "allowed"

    return False, "visibility"
