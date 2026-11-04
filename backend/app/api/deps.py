"""
================================================================
FastAPI Depends: 当前用户 + 权限校验
对应规约: specs/auth-permissions-spec.md 第 4.6 节
================================================================
设计思路:
1. get_current_user 解 JWT, 查 DB 拿到 roles/team_id/status,
   disabled 用户 → 401 (即使 token 未过期)
2. require_permission(code) 工厂返回 Depends, 业务端点用
   Depends(require_permission("user:manage")) 守卫
3. UserContext 是注入到端点的对象, 暴露 id/username/roles/team_id/permissions
================================================================
"""


from fastapi import Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.auth.jwt_handler import decode_token
from app.auth.user_repo import _ensure_users_table, get_user_by_username, get_user_roles
from app.rbac import SYSTEM_ROLE_ID_TO_NAME, resolve_user_permissions


# 简单 Bearer header 提取, 不依赖 OAuth2PasswordBearer (后者走 form-encoded,
# 与 TestClient 兼容性差). 直接从 Authorization header 拿 token 更稳.
# ⚠️ 2026-11-04 (波次二 · H4): 移除 "?token=" query fallback —— 前端 SSE 走的
#   是 fetch()(client.ts fetchStream), 不是 EventSource, header 一直都能带;
#   query 里的 token 会落进 uvicorn 访问日志与中间代理日志。
#   守卫: tests/test_chat_sse_auth.py::test_deps_no_query_token_fallback
def _extract_bearer(request: Request) -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return None


# ⭐ DB role_id → RBAC 短名映射**不在这里**: 全仓唯一一份在 app/rbac.py
# (SYSTEM_ROLE_ID_TO_NAME)。deps.py / providers.py / tasks/runner.py 都从那里取 ——
# 之前这三处各抄一份, 角色种子改名时会静默分叉。


class UserContext(BaseModel):
    """注入到受保护端点的当前用户上下文."""
    id: str
    username: str
    team_id: str | None = None
    roles: list[str] = []
    permissions: set[str] = set()

    def has_permission(self, code: str) -> bool:
        return code in self.permissions


def get_current_user(request: Request) -> UserContext:
    """从 Authorization: Bearer <token> 解析当前用户. 无 token 或失效 → 401."""
    token = _extract_bearer(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_token(token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not an access token",
        )
    username = payload.get("username")
    if not username:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")
    _ensure_users_table()
    user = get_user_by_username(username)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if user["status"] != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User disabled")
    role_ids = get_user_roles(user["id"])
    short_roles = [SYSTEM_ROLE_ID_TO_NAME.get(r, r) for r in role_ids]
    return UserContext(
        id=user["id"],
        username=user["username"],
        team_id=user["team_id"],
        roles=short_roles,
        # ⭐ 权限**现算**, 不取快照: 自定义角色的权限来自 role_permissions 表,
        #   管理员改完矩阵, 被改用户的下一个请求就是新权限 (无需重登、无需清缓存)。
        permissions=resolve_user_permissions(role_ids),
    )


def require_permission(code: str):
    """依赖工厂: 要求当前用户拥有指定权限码."""
    def _checker(user: UserContext = Depends(get_current_user)) -> UserContext:
        if not user.has_permission(code):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing permission: {code}",
            )
        return user
    return _checker
