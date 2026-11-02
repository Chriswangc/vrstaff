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

from typing import Any

from app.rbac import resolve_user_permissions

# documents 表 doc_status 列的合法取值。**白名单**: 认不出的状态一律无权。
# 见 check_document_permission 第 3 级 —— 未知状态曾被当成 published 放行。
_KNOWN_STATUSES = frozenset({"draft", "published", "archived"})


def check_document_permission(
    doc: dict[str, Any],
    user: dict[str, Any],
    permissions: set[str] | None = None,
) -> tuple[bool, str]:
    """4 级权限校验链. 返回 (allowed, reason).

    优先级:
      1. 黑名单 (read_deny_user 包含 user.id) → REJECT
      2. 密级 (用户角色缺 doc:read:<level>)     → REJECT
      3. 状态 (draft 仅作者+admin; archived 仅 admin) → REJECT 或 PASS
      4. 可见性 (is_public / team / author / admin) → PASS / REJECT

    ⚠️ `permissions` 是**已解析好的权限码集合** (由 rbac.resolve_user_permissions
      在请求入口算一次传进来)。省略时按 user["permissions"] 取; 两者都缺才
      自己解析一次 —— 兜底路径存在是为了让"调用方忘了传"表现为**多查一次库**,
      而不是静默降级成"没有任何权限"(那会让自定义角色用户悄悄看不到任何文档)。

    ⭐ 判据是**键在不在**, 不是"空不空":
      键在 (哪怕是空集) ⇒ 那是调用方的最终答案 (确实没有权限);
      键不在 ⇒ 按 roles 现解析。
      两种都当"空"处理的话, 直接 new 出来的 UserContext (permissions 默认空集)
      会被当成"零权限用户" ⇒ 连 public 文档都看不到。
    """
    user_id = user.get("id")
    user_roles = user.get("roles", [])
    user_team = user.get("team_id")
    if permissions is None:
        permissions = user.get("permissions")
    if permissions is None:
        permissions = resolve_user_permissions(user_roles)
    perms = set(permissions)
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
    # ⚠️ 状态**未知**即无权。这里曾经是 `doc.get("status", "published")` ——
    #   缺省站在**宽松**那一侧, 与 ADR-0001 删掉的 `permitted_doc_ids=None`
    #   是同一类味道: 漏传/写错字段时静默放宽。
    #
    #   注意不能只判"键是否存在": row_adapter 在 doc_status 缺失时会写入
    #   status=None, 键**在**、值是未知 —— 只查键会漏过去, 而下面两个 elif
    #   都不匹配, 于是直接落到可见性检查并被当成 published 放行。
    #   实测正是如此(管理员也一样)。所以这里用**白名单**: 认得的值才继续。
    #   isinstance 守卫不可省: `[] not in frozenset(...)` 抛 TypeError
    #   (unhashable), 即一个类型错误的字段能让权限判定整个崩掉。
    status = doc.get("status")
    if not isinstance(status, str) or status not in _KNOWN_STATUSES:
        return False, "status"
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
