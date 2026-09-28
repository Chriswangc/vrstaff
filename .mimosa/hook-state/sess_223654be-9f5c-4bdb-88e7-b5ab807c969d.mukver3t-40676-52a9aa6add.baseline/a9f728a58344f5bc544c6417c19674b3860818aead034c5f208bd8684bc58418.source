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

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.jwt_handler import (
    issue_access_token,
    issue_refresh_token,
    decode_token,
)
from app.auth.providers import LocalAuthProvider
from app.auth.password import (
    hash_password,
    verify_password,
    validate_password_strength,
)
from app.auth.user_repo import (
    get_user_by_username,
    update_password_hash,
)
from app.api.deps import get_current_user, UserContext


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
    team_id: Optional[str] = None
    roles: list[str] = []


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
        ),
        must_change_password=user["must_change_password"],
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
        )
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
    roles = user.get("roles", []) or []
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
        )
    update_password_hash(db_user["id"], hash_password(req.new_password))
    return {"ok": True}


@router.post("/logout")
def logout(user: UserContext = Depends(get_current_user)):
    """登出: 仅审计, 前端清 localStorage tokens. 无服务端强制失效."""
    # 真实生产可写 audit_log + (可选) 服务端黑名单
    return {"ok": True}
