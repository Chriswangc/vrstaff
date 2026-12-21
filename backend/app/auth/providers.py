"""
================================================================
IdentityProvider 抽象 + LocalAuthProvider 实现
对应规约: specs/auth-permissions-spec.md 第 1.1 节 (SSO 可扩展架构)
================================================================
设计思路:
1. IdentityProvider 是抽象基类, 定义 authenticate 接口,
   未来 OAuth2Provider 继承即可, 业务代码不需改。
2. LocalAuthProvider 用 user_repo + password 校验本地账号。
3. disabled 用户即使密码正确也拒绝（防止离职员工登录）。
================================================================
"""

from abc import ABC, abstractmethod
from typing import Any

from app.auth.password import hash_password, is_legacy_hash, verify_password
from app.auth.user_repo import (
    get_role_labels,
    get_user_by_username,
    get_user_roles,
    update_password_hash,
)
from app.rbac import SYSTEM_ROLE_ID_TO_NAME, resolve_user_permissions


class IdentityProvider(ABC):
    """抽象认证 Provider. OAuth2/SSO 未来继承此类."""

    @abstractmethod
    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        """认证成功返回 user dict, 失败返回 None. 不抛异常防 timing attack."""
        pass


class LocalAuthProvider(IdentityProvider):
    """本地账号 + bcrypt 密码认证."""

    # DB role_id (role_admin) → RBAC 短名 (admin) 的映射.
    # ⭐ 全仓唯一一份在 app/rbac.py::SYSTEM_ROLE_ID_TO_NAME ——
    #   这里曾经**自己抄了一份**, 与 deps.py 那份各改各的, 角色种子改名时
    #   会静默分叉 (登录看到的角色与鉴权认的角色不是一回事)。
    _ROLE_ID_TO_SHORT = SYSTEM_ROLE_ID_TO_NAME

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        user = get_user_by_username(username)
        if user is None:
            # 仍然跑一次 verify 防 timing attack（用任意 hash 对照）
            verify_password(password, "$2b$12$" + "x" * 53)
            return None
        if user["status"] != "active":
            return None
        if not verify_password(password, user["password_hash"]):
            return None
        if is_legacy_hash(user["password_hash"]):
            # ⭐ 2026-12-21 评审修复: 透明重哈希只升级哈希格式, 不清 must_change_password。
            update_password_hash(user["id"], hash_password(password), clear_must_change=False)
        role_ids = get_user_roles(user["id"])
        # 翻译为 RBAC 短名
        short_roles = [self._ROLE_ID_TO_SHORT.get(r, r) for r in role_ids]
        return {
            "id": user["id"],
            "username": user["username"],
            "team_id": user["team_id"],
            "roles": short_roles,
            # ⭐ 权限码与角色显示名一起下发 (2026-10-30 批次 8-O):
            #   · permissions —— 前端的能力判断必须按**权限码**, 不能按角色名
            #     (自定义角色的 roles 里是 role_<hex12>, 按角色名判一个能力都判不出来,
            #      而后端是放行的 ⇒ 界面与实际生效的权限脱节)。
            #   · role_labels —— 自定义角色的显示名(来自 roles.name),
            #     免得界面上摆一串内部标识。
            "permissions": sorted(resolve_user_permissions(role_ids)),
            "role_labels": get_role_labels(short_roles),
            "must_change_password": bool(user["must_change_password"]),
        }
