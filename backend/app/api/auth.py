"""
================================================================
认证 API (login / refresh / change-password / logout)
对应规约: specs/auth-permissions-spec.md 第 4.1 节
================================================================
设计思路:
1. login: IdentityProvider.authenticate → 签发 access+refresh JWT,
   must_change_password=True 时强制前端跳转改密页
2. refresh: 验证 refresh token 有效 → 签发新 access token
3. change-password: 必须带 access token, 校验旧密码 + 6位策略
4. logout: 仅审计, 不强制失效 (Demo 简化, 无服务端黑名单)
================================================================
"""


from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.deps import UserContext, get_current_user
from app.auth.jwt_handler import (
    decode_token,
    issue_access_token,
    issue_refresh_token,
)
from app.auth.password import (
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.auth.providers import LocalAuthProvider
from app.auth.user_repo import (
    get_role_labels,
    get_user_by_username,
    update_password_hash,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


# ============================================================
# Request / Response schemas
# ============================================================

class LoginRequest(BaseModel):
    username: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class UserSummary(BaseModel):
    id: str
    username: str
    team_id: str | None = None
    roles: list[str] = []
    # ⭐ 权限码 (2026-10-30 批次 8-O)。
    #   前端的能力判断必须按**权限码**, 不能按角色名 ——
    #   自定义角色在 roles 里是 role_<hex12>, 按角色名判一个能力都判不出来,
    #   而后端是放行的 ⇒ 界面显示的权限与实际生效的权限脱节。
    permissions: list[str] = []
    # ⭐ 角色引用 → 显示名。键与 roles 数组**逐字一致**。
    #   自定义角色的显示名来自 roles.name, 免得界面上摆一串内部标识。
    role_labels: dict[str, str] = {}


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str
    user: UserSummary
    must_change_password: bool


class RefreshResponse(BaseModel):
    access_token: str


# ============================================================
# Endpoints
# ============================================================

@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest):
    """本地账号密码登录. 返回 access + refresh JWT."""
    provider = LocalAuthProvider()
    user = provider.authenticate(req.username, req.password)
    if user is None:
        # 审计 + 401
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )
    access_token = issue_access_token(
        user_id=user["id"],
        username=user["username"],
        roles=user["roles"],
    )
    refresh_token = issue_refresh_token(
        user_id=user["id"],
        username=user["username"],
    )
    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=UserSummary(
            id=user["id"],
            username=user["username"],
            team_id=user["team_id"],
            roles=user["roles"],
            permissions=user.get("permissions", []),
            role_labels=user.get("role_labels", {}),
        ),
        must_change_password=user["must_change_password"],
    )


@router.get("/me", response_model=UserSummary)
def me(user: UserContext = Depends(get_current_user)):
    """当前用户 (角色 / 权限 / 显示名**现查**).

    ⭐⭐ 为什么必须有这个端点 (2026-10-30 批次 8-O):
      登录时前端把 user 写进 localStorage 就**冻结**了, 而后端每个请求都现查
      user_roles ⇒ 管理员改了角色之后, **后端立刻生效、界面却要重新登录才看得到**:
        · 提权 (viewer → editor): 后端放行, 但界面里「新建任务/运行」按钮不出现
          ⇒ 用户以为权限没生效。
        · 降权 (editor → viewer): 后端 403, 但界面里按钮还在
          ⇒ 点了就报错 —— 而藏按钮的本意正是"别给注定 403 的用户摆死按钮"。
      这个端点让**刷新页面**就足以拿到最新角色, 重新登录不再是唯一途径。
    """
    return UserSummary(
        id=user.id,
        username=user.username,
        team_id=user.team_id,
        roles=user.roles,
        permissions=sorted(user.permissions),
        role_labels=get_role_labels(user.roles),
    )


@router.post("/refresh", response_model=RefreshResponse)
def refresh(req: RefreshRequest):
    """用 refresh token 换新 access token."""
    try:
        payload = decode_token(req.refresh_token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        ) from None
    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not a refresh token",
        )
    # 重新查 user 确认 status=active
    user = get_user_by_username(payload.get("username", ""))
    if not user or user["status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or disabled",
        )
    # ⭐ 2026-12-16 评审修复: `get_user_by_username` 返回的 dict **没有 roles**
    #   (登录走 LocalAuthProvider.authenticate 才查 get_user_roles 并翻译短名)
    #   ⇒ 此前 refresh 签发的 access token 的 roles claim 恒为空列表。
    #   这里按与登录**同一口径**现查: user_roles → RBAC 短名。
    from app.auth.user_repo import get_user_roles
    from app.rbac import SYSTEM_ROLE_ID_TO_NAME

    role_ids = get_user_roles(user["id"])
    roles = [SYSTEM_ROLE_ID_TO_NAME.get(r, r) for r in role_ids]
    access_token = issue_access_token(
        user_id=user["id"],
        username=user["username"],
        roles=roles,
    )
    return RefreshResponse(access_token=access_token)


@router.post("/change-password")
def change_password(
    req: ChangePasswordRequest,
    user: UserContext = Depends(get_current_user),
):
    """改密: 必须登录态, 校验旧密码 + 6位新密码策略."""
    db_user = get_user_by_username(user.username)
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")
    if not verify_password(req.old_password, db_user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Old password incorrect",
        )
    try:
        validate_password_strength(req.new_password)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        ) from e
    update_password_hash(db_user["id"], hash_password(req.new_password))
    return {"ok": True}


@router.post("/logout")
def logout(user: UserContext = Depends(get_current_user)):
    """登出: 仅审计, 前端清 localStorage tokens. 无服务端强制失效."""
    # 真实生产可写 audit_log + (可选) 服务端黑名单
    return {"ok": True}
