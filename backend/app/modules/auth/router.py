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

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.api.deps import UserContext, get_current_user
from app.auth.jwt_handler import (
    issue_access_token,
)
from app.auth.password import (
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.auth.providers import LocalAuthProvider
from app.auth.rate_limit import check_login_rate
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
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


# ============================================================
# Endpoints
# ============================================================


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, request: Request):
    """本地账号密码登录；refresh 为服务端可轮换的不透明随机值。"""
    # ⭐ 2026-12-21 评审修复: 部署在 nginx 之后时 request.client.host 恒为代理 IP
    #   ⇒ 限流键退化成「用户名全集桶」, 攻击者可把任意账号锁死。优先取代理写的来源 IP。
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = (
        request.headers.get("x-real-ip")
        or forwarded
        or (request.client.host if request.client else "unknown")
    )
    if not check_login_rate(req.username, ip):
        raise HTTPException(status_code=429, detail="登录尝试过多，请稍后再试")
    provider = LocalAuthProvider()
    user = provider.authenticate(req.username, req.password)
    if user is None:
        try:
            from app.modules.logging.audit import audit

            audit.record("", "auth.login", "user", req.username, "FAILURE")
        except Exception:  # noqa: BLE001 - 审计不可用不改变认证结论
            pass
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )
    access_token = issue_access_token(
        user_id=user["id"],
        username=user["username"],
        roles=user["roles"],
    )
    from app.modules.auth import token_service

    refresh_token = token_service.issue(user["id"])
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
    """轮换 refresh token：旧值立即失效；重用旧值会吊销整个令牌族。"""
    from app.modules.auth.token_service import RefreshInvalid, RefreshReuseDetected, rotate

    try:
        rotated = rotate(req.refresh_token)
    except RefreshReuseDetected as exc:
        try:
            from app.modules.logging.audit import audit

            audit.record("", "auth.refresh.reuse_detected", "refresh_token", "", "FAILURE")
        except Exception:  # noqa: BLE001
            pass
        raise HTTPException(status_code=401, detail="Refresh token reuse detected") from exc
    except RefreshInvalid as exc:
        raise HTTPException(status_code=401, detail="Invalid refresh token") from exc
    # 重新查 user 确认 status=active
    from app.storage import dbx

    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT username FROM users WHERE id = ?", (rotated["user_id"],)
        ).fetchone()
    finally:
        conn.close()
    user = get_user_by_username(row[0]) if row else None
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
    return RefreshResponse(access_token=access_token, refresh_token=rotated["refresh_token"])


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
def logout(req: LogoutRequest | None = None, user: UserContext = Depends(get_current_user)):
    """登出并吊销当前 refresh token 族。"""
    if req and req.refresh_token:
        from app.modules.auth.token_service import revoke

        # ⭐ 2026-12-21 评审修复: 只允许吊销自己的令牌族, 不能凭泄露的他人 refresh 注销别人会话。
        revoke(req.refresh_token, user_id=user.id)
    try:
        from app.modules.logging.audit import audit

        audit.record(user.id, "auth.logout", "user", user.id, "SUCCESS")
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True}
