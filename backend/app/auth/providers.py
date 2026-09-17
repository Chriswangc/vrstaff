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
from typing import Any, Dict, Optional

from app.auth.user_repo import get_user_by_username, get_user_roles
from app.auth.password import verify_password


class IdentityProvider(ABC):
    """抽象认证 Provider. OAuth2/SSO 未来继承此类."""

    @abstractmethod
    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        """认证成功返回 user dict, 失败返回 None. 不抛异常防 timing attack."""
        pass


class LocalAuthProvider(IdentityProvider):
    """本地账号 + bcrypt 密码认证."""

    # DB role_id (role_admin) → RBAC 短名 (admin) 的映射.
    # RBAC 矩阵用短名; DB 用带前缀 ID. 实际生产可加 role 别名表,
    # 当前映射硬编码三个系统角色.
    _ROLE_ID_TO_SHORT = {
        "role_admin": "admin",
        "role_editor": "editor",
        "role_viewer": "viewer",
    }

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        user = get_user_by_username(username)
        if user is None:
            # 仍然跑一次 verify 防 timing attack（用任意 hash 对照）
            verify_password(password, "$2b$12$" + "x" * 53)
            return None
        if user["status"] != "active":
            return None
        if not verify_password(password, user["password_hash"]):
            return None
        role_ids = get_user_roles(user["id"])
        # 翻译为 RBAC 短名
        short_roles = [self._ROLE_ID_TO_SHORT.get(r, r) for r in role_ids]
        return {
            "id": user["id"],
            "username": user["username"],
            "team_id": user["team_id"],
            "roles": short_roles,
            "must_change_password": bool(user["must_change_password"]),
        }
