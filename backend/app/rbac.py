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
        # 数字员工任务域 (Slice 6)
        "task:read",
        "task:create",
        "action:approve",
        # 动作执行权: 驱动任务运行器 / 巡检排空队列。与 action:approve
        # 分离 —— 计划 §3 的第四个权限位, 补齐于实施验证(此前只定义了三个)。
        "action:execute",
    },
    "editor": {
        "doc:read:public",
        "doc:read:internal",
        "doc:write",
        "doc:delete:own",
        "doc:publish",
        # ⚠️ 刻意**不给** action:approve: 审批权与执行权分离是数字员工的
        #   核心安全属性。editor 能发起任务、能执行低风险动作, 但不能批。
        #   只有 admin 能批 —— 即使演示场景只有一个人用, 也要让它在权限层
        #   就**不可能**自批, 而不是靠前端藏按钮。
        "task:read",
        "task:create",
        "action:execute",
    },
    "viewer": {
        "doc:read:public",
        "task:read",
    },
}


def get_user_permissions(user_roles: list[str]) -> set[str]:
    """聚合用户所有角色的权限码, 返回 set (并集)."""
    perms: set[str] = set()
    for role in user_roles or []:
        perms.update(_SYSTEM_ROLE_PERMS.get(role, set()))
    return perms


def has_permission(user_roles: list[str], code: str) -> bool:
    """检查用户角色是否包含指定权限码."""
    return code in get_user_permissions(user_roles)
