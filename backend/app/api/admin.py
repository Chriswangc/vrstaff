"""
================================================================
管理员 API (用户 / 角色 / 团队 CRUD)
对应规约: specs/auth-permissions-spec.md 第 4.2 / 4.3 / 4.4 节
================================================================
设计思路:
1. 所有端点用 Depends(require_permission("user:manage")) 守卫
2. 创建用户返回一次性 initial_password (系统生成 16 位随机)
3. 重置密码同样返回一次性 temp_password
4. 软删除用户: status='disabled' (非物理删除, 保留审计追溯)
5. 系统角色 (admin/editor/viewer) 不可改名/删除, 但可改权限分配
================================================================
"""

import secrets
import string
import sqlite3
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.deps import require_permission, UserContext
from app import config


router = APIRouter(prefix="/api/admin", tags=["admin"])


# ============================================================
# Helpers
# ============================================================

def _gen_password(length: int = 16) -> str:
    """生成 16 位随机初始密码 (字母+数字)."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _conn():
    return sqlite3.connect(config.settings.SQLITE_PATH)


def _ensure_tables():
    """幂等建表 + seed 系统角色/权限/团队 (幂等 INSERT OR IGNORE)."""
    from app.auth.user_repo import _ensure_users_table
    _ensure_users_table()
    c = _conn()
    try:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS teams (
            id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
            description TEXT DEFAULT '', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS roles (
            id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
            description TEXT DEFAULT '', is_system INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS permissions (
            id TEXT PRIMARY KEY, code TEXT UNIQUE NOT NULL,
            description TEXT DEFAULT '', category TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS role_permissions (
            role_id TEXT NOT NULL, permission_id TEXT NOT NULL,
            PRIMARY KEY (role_id, permission_id)
        );
        CREATE TABLE IF NOT EXISTS user_roles (
            user_id TEXT NOT NULL, role_id TEXT NOT NULL,
            PRIMARY KEY (user_id, role_id)
        );
        """)
        # Seed 默认团队
        c.execute(
            "INSERT OR IGNORE INTO teams (id, name, description, created_at) VALUES (?, ?, ?, ?)",
            ("team_default", "默认团队", "默认全员团队", _now()),
        )
        # Seed 默认权限码 (SPEC 1.3)
        perms = [
            ("perm_doc_read_public", "doc:read:public", "读取公开密级", "document"),
            ("perm_doc_read_internal", "doc:read:internal", "读取内部密级", "document"),
            ("perm_doc_read_confidential", "doc:read:confidential", "读取机密密级", "document"),
            ("perm_doc_write", "doc:write", "上传文档", "document"),
            ("perm_doc_delete_own", "doc:delete:own", "删自己文档", "document"),
            ("perm_doc_delete_any", "doc:delete:any", "删任意文档", "document"),
            ("perm_doc_perm_manage", "doc:permission:manage", "改文档权限", "document"),
            ("perm_doc_publish", "doc:publish", "发布/归档", "document"),
            ("perm_user_manage", "user:manage", "用户管理", "user"),
            ("perm_user_read_any", "user:read:any", "查所有用户对话", "user"),
            ("perm_role_manage", "role:manage", "角色管理", "role"),
            ("perm_team_manage", "team:manage", "团队管理", "team"),
            ("perm_audit_read", "audit:read", "审计日志", "audit"),
        ]
        for pid, code, desc, cat in perms:
            c.execute(
                "INSERT OR IGNORE INTO permissions (id, code, description, category) VALUES (?, ?, ?, ?)",
                (pid, code, desc, cat),
            )
        # Seed 系统角色
        roles = [
            ("role_admin", "admin", "系统管理员", 1),
            ("role_editor", "editor", "知识库编辑", 1),
            ("role_viewer", "viewer", "普通查阅者", 1),
        ]
        for rid, name, desc, is_sys in roles:
            c.execute(
                "INSERT OR IGNORE INTO roles (id, name, description, is_system, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (rid, name, desc, is_sys, _now()),
            )
        # Seed 角色-权限关联
        admin_perms = [p[0] for p in perms]
        editor_perms = ["perm_doc_read_public", "perm_doc_read_internal",
                        "perm_doc_write", "perm_doc_delete_own", "perm_doc_publish"]
        viewer_perms = ["perm_doc_read_public"]
        for pid in admin_perms:
            c.execute(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                ("role_admin", pid),
            )
        for pid in editor_perms:
            c.execute(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                ("role_editor", pid),
            )
        for pid in viewer_perms:
            c.execute(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                ("role_viewer", pid),
            )
        c.commit()
    finally:
        c.close()


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# Schemas
# ============================================================

class CreateUserRequest(BaseModel):
    username: str
    role_ids: List[str] = []
    team_id: Optional[str] = None
    must_change_password: bool = True


class UpdateUserRequest(BaseModel):
    role_ids: Optional[List[str]] = None
    team_id: Optional[str] = None
    status: Optional[str] = None


class UserOut(BaseModel):
    id: str
    username: str
    team_id: Optional[str] = None
    roles: List[str] = []
    status: str
    must_change_password: bool


class CreateRoleRequest(BaseModel):
    name: str
    description: str = ""
    permission_ids: List[str] = []


class UpdateRoleRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    permission_ids: Optional[List[str]] = None


class RoleOut(BaseModel):
    id: str
    name: str
    description: str
    is_system: bool
    permissions: List[str] = []


class CreateTeamRequest(BaseModel):
    name: str
    description: str = ""


class UpdateTeamRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class TeamOut(BaseModel):
    id: str
    name: str
    description: str


# ============================================================
# User management (需要 user:manage)
# ============================================================


def seed_initial_admin() -> Optional[str]:
    """首次启动时创建默认 admin 账号 (如不存在). 返回初始密码或 None.

    设计: 此函数绕过权限检查 (无 token 也可调用),
    仅在 users 表为空时生效, 用于系统初始化.
    生产环境应在 start.sh / lifespan 中调用一次.
    """
    from app.auth.password import hash_password as _hp
    _ensure_tables()
    c = _conn()
    try:
        count = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if count > 0:
            return None
        # 确保 admin 角色 + team_default 团队存在
        c.execute(
            "INSERT OR IGNORE INTO teams (id, name, description, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("team_default", "默认团队", "默认全员团队", _now()),
        )
        c.execute(
            "INSERT OR IGNORE INTO roles (id, name, description, is_system, created_at) "
            "VALUES (?, ?, ?, 1, ?)",
            ("role_admin", "admin", "系统管理员", _now()),
        )
        admin_id = "user_admin_seed"
        # 固定密码 (本地开发) 或随机密码 (生产默认) — 见 config.ADMIN_SEED_PASSWORD
        initial_pwd = config.settings.ADMIN_SEED_PASSWORD or ("admin" + _gen_password(12))
        c.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "team_id, status, created_at, updated_at) VALUES (?, ?, ?, 0, ?, 'active', ?, ?)",
            (admin_id, "admin", _hp(initial_pwd), "team_default", _now(), _now()),
        )
        c.execute(
            "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
            (admin_id, "role_admin"),
        )
        c.commit()
        return initial_pwd
    finally:
        c.close()


@router.get("/users", response_model=dict)
def list_users(_: UserContext = Depends(require_permission("user:manage"))):
    _ensure_tables()
    c = _conn()
    try:
        rows = c.execute(
            "SELECT id, username, team_id, status, must_change_password "
            "FROM users ORDER BY created_at"
        ).fetchall()
        users = []
        for r in rows:
            roles = c.execute(
                "SELECT role_id FROM user_roles WHERE user_id = ?", (r[0],)
            ).fetchall()
            users.append({
                "id": r[0], "username": r[1], "team_id": r[2],
                "status": r[3], "must_change_password": bool(r[4]),
                "roles": [x[0] for x in roles],
            })
        return {"users": users}
    finally:
        c.close()


@router.post("/users", status_code=201)
def create_user(
    req: CreateUserRequest,
    _: UserContext = Depends(require_permission("user:manage")),
):
    from app.auth.password import hash_password as _hp
    _ensure_tables()
    import uuid
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    initial_pwd = _gen_password()
    c = _conn()
    try:
        try:
            c.execute(
                "INSERT INTO users (id, username, password_hash, must_change_password, "
                "team_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, req.username, _hp(initial_pwd),
                 1 if req.must_change_password else 0,
                 req.team_id, "active", _now(), _now()),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Username already exists")
        for rid in req.role_ids:
            c.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (user_id, rid),
            )
        c.commit()
    finally:
        c.close()
    return {"user_id": user_id, "initial_password": initial_pwd}


@router.put("/users/{user_id}")
def update_user(
    user_id: str,
    req: UpdateUserRequest,
    _: UserContext = Depends(require_permission("user:manage")),
):
    _ensure_tables()
    c = _conn()
    try:
        if req.status is not None:
            c.execute(
                "UPDATE users SET status = ?, updated_at = ? WHERE id = ?",
                (req.status, _now(), user_id),
            )
        if req.team_id is not None:
            c.execute(
                "UPDATE users SET team_id = ?, updated_at = ? WHERE id = ?",
                (req.team_id, _now(), user_id),
            )
        if req.role_ids is not None:
            c.execute("DELETE FROM user_roles WHERE user_id = ?", (user_id,))
            for rid in req.role_ids:
                c.execute(
                    "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                    (user_id, rid),
                )
        c.commit()
    finally:
        c.close()
    return {"ok": True}


@router.delete("/users/{user_id}")
def disable_user(
    user_id: str,
    _: UserContext = Depends(require_permission("user:manage")),
):
    """软删除: status=disabled."""
    _ensure_tables()
    c = _conn()
    try:
        c.execute(
            "UPDATE users SET status = 'disabled', updated_at = ? WHERE id = ?",
            (_now(), user_id),
        )
        c.commit()
    finally:
        c.close()
    return {"ok": True}


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: str,
    _: UserContext = Depends(require_permission("user:manage")),
):
    from app.auth.password import hash_password as _hp
    _ensure_tables()
    new_pwd = _gen_password()
    c = _conn()
    try:
        c.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 1, "
            "updated_at = ? WHERE id = ?",
            (_hp(new_pwd), _now(), user_id),
        )
        c.commit()
    finally:
        c.close()
    return {"initial_password": new_pwd}


# ============================================================
# Role / Permission management (需要 role:manage)
# ============================================================

@router.get("/roles", response_model=dict)
def list_roles(_: UserContext = Depends(require_permission("role:manage"))):
    _ensure_tables()
    c = _conn()
    try:
        rows = c.execute(
            "SELECT id, name, description, is_system FROM roles ORDER BY name"
        ).fetchall()
        result = []
        for r in rows:
            perms = c.execute(
                "SELECT p.code FROM role_permissions rp "
                "JOIN permissions p ON p.id = rp.permission_id "
                "WHERE rp.role_id = ?",
                (r[0],),
            ).fetchall()
            result.append({
                "id": r[0], "name": r[1], "description": r[2],
                "is_system": bool(r[3]),
                "permissions": [p[0] for p in perms],
            })
        return {"roles": result}
    finally:
        c.close()


@router.post("/roles", status_code=201)
def create_role(
    req: CreateRoleRequest,
    _: UserContext = Depends(require_permission("role:manage")),
):
    _ensure_tables()
    import uuid
    role_id = f"role_{uuid.uuid4().hex[:12]}"
    c = _conn()
    try:
        try:
            c.execute(
                "INSERT INTO roles (id, name, description, is_system, created_at) "
                "VALUES (?, ?, ?, 0, ?)",
                (role_id, req.name, req.description, _now()),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Role name already exists")
        for pid in req.permission_ids:
            c.execute(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                (role_id, pid),
            )
        c.commit()
    finally:
        c.close()
    return {"role_id": role_id}


@router.put("/roles/{role_id}")
def update_role(
    role_id: str,
    req: UpdateRoleRequest,
    _: UserContext = Depends(require_permission("role:manage")),
):
    _ensure_tables()
    c = _conn()
    try:
        row = c.execute("SELECT is_system, name FROM roles WHERE id = ?", (role_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Role not found")
        is_system = bool(row[0])
        if req.name is not None and is_system:
            raise HTTPException(status_code=409, detail="Cannot rename system role")
        if req.name is not None:
            c.execute(
                "UPDATE roles SET name = ? WHERE id = ?", (req.name, role_id),
            )
        if req.description is not None:
            c.execute(
                "UPDATE roles SET description = ? WHERE id = ?",
                (req.description, role_id),
            )
        if req.permission_ids is not None:
            c.execute("DELETE FROM role_permissions WHERE role_id = ?", (role_id,))
            for pid in req.permission_ids:
                c.execute(
                    "INSERT INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                    (role_id, pid),
                )
        c.commit()
    finally:
        c.close()
    return {"ok": True}


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: str,
    _: UserContext = Depends(require_permission("role:manage")),
):
    _ensure_tables()
    c = _conn()
    try:
        row = c.execute("SELECT is_system FROM roles WHERE id = ?", (role_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Role not found")
        if bool(row[0]):
            raise HTTPException(status_code=409, detail="Cannot delete system role")
        c.execute("DELETE FROM role_permissions WHERE role_id = ?", (role_id,))
        c.execute("DELETE FROM user_roles WHERE role_id = ?", (role_id,))
        c.execute("DELETE FROM roles WHERE id = ?", (role_id,))
        c.commit()
    finally:
        c.close()
    return {"ok": True}


@router.get("/permissions", response_model=dict)
def list_permissions(_: UserContext = Depends(require_permission("role:manage"))):
    _ensure_tables()
    c = _conn()
    try:
        rows = c.execute(
            "SELECT id, code, description, category FROM permissions ORDER BY category, code"
        ).fetchall()
        return {
            "permissions": [
                {"id": r[0], "code": r[1], "description": r[2], "category": r[3]}
                for r in rows
            ]
        }
    finally:
        c.close()


# ============================================================
# Team management (需要 team:manage)
# ============================================================

@router.get("/teams", response_model=dict)
def list_teams(_: UserContext = Depends(require_permission("team:manage"))):
    _ensure_tables()
    c = _conn()
    try:
        rows = c.execute("SELECT id, name, description FROM teams ORDER BY name").fetchall()
        return {"teams": [{"id": r[0], "name": r[1], "description": r[2]} for r in rows]}
    finally:
        c.close()


@router.post("/teams", status_code=201)
def create_team(
    req: CreateTeamRequest,
    _: UserContext = Depends(require_permission("team:manage")),
):
    _ensure_tables()
    import uuid
    team_id = f"team_{uuid.uuid4().hex[:12]}"
    c = _conn()
    try:
        try:
            c.execute(
                "INSERT INTO teams (id, name, description, created_at) VALUES (?, ?, ?, ?)",
                (team_id, req.name, req.description, _now()),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Team name already exists")
        c.commit()
    finally:
        c.close()
    return {"team_id": team_id}


@router.put("/teams/{team_id}")
def update_team(
    team_id: str,
    req: UpdateTeamRequest,
    _: UserContext = Depends(require_permission("team:manage")),
):
    _ensure_tables()
    c = _conn()
    try:
        if req.name is not None:
            c.execute("UPDATE teams SET name = ? WHERE id = ?", (req.name, team_id))
        if req.description is not None:
            c.execute(
                "UPDATE teams SET description = ? WHERE id = ?",
                (req.description, team_id),
            )
        c.commit()
    finally:
        c.close()
    return {"ok": True}


@router.delete("/teams/{team_id}")
def delete_team(
    team_id: str,
    _: UserContext = Depends(require_permission("team:manage")),
):
    _ensure_tables()
    c = _conn()
    try:
        # 团队下有用户则拒绝
        members = c.execute(
            "SELECT COUNT(*) FROM users WHERE team_id = ? AND status = 'active'",
            (team_id,),
        ).fetchone()[0]
        if members > 0:
            raise HTTPException(
                status_code=409,
                detail=f"Team has {members} active members, cannot delete",
            )
        c.execute("DELETE FROM teams WHERE id = ?", (team_id,))
        c.commit()
    finally:
        c.close()
    return {"ok": True}
