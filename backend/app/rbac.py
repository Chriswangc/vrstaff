"""
================================================================
RBAC 角色 → 权限聚合
对应规约: specs/auth-permissions-spec.md 第 1.3 节
================================================================
设计思路:
1. 系统角色 (admin/editor/viewer) 的权限码直接硬编码在 _SYSTEM_ROLE_PERMS，
   不查 DB——保证最小可用路径与单元测试无外部依赖。
2. 多角色取并集 (set union), 自动去重。
3. 未来自定义角色权限查询可走 user_roles → role_permissions，
   留接口 _db_role_permissions(role_id), 当前实现未使用 (保持纯函数可测)。
================================================================
"""

from typing import List, Set


# 系统角色权限矩阵 (SPEC 1.3 节种子数据)
_SYSTEM_ROLE_PERMS: dict = {
    "admin": {
        # 文档密级权限全部
        "doc:read:public",
        "doc:read:internal",
        "doc:read:confidential",
        # 文档操作权限全部
        "doc:write",
        "doc:delete:own",
        "doc:delete:any",
        "doc:permission:manage",
        "doc:publish",
        # 用户/角色/团队/审计
        "user:manage",
        "user:read:any",
        "role:manage",
        "team:manage",
        "audit:read",
    },
    "editor": {
        "doc:read:public",
        "doc:read:internal",
        "doc:write",
        "doc:delete:own",
        "doc:publish",
    },
    "viewer": {
        "doc:read:public",
    },
}


def get_user_permissions(user_roles: List[str]) -> Set[str]:
    """聚合用户所有角色的权限码, 返回 set (并集)."""
    perms: Set[str] = set()
    for role in user_roles or []:
        perms.update(_SYSTEM_ROLE_PERMS.get(role, set()))
    return perms


def has_permission(user_roles: List[str], code: str) -> bool:
    """检查用户角色是否包含指定权限码."""
    return code in get_user_permissions(user_roles)
