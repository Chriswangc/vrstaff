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
import sqlite3
import string
from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import config
from app.api.deps import UserContext, require_permission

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


def _user_exists(c: sqlite3.Connection, user_id: str) -> bool:
    """用户是否存在.

    用于"操作一个不存在的用户时不要谎报成功": 原本三个端点
    (改/禁用/重置密码) 对不存在的 user_id 一律回 ok, 界面就会弹
    「已更新」/「已禁用」/「密码已重置」—— 而库里根本没这条记录。
    """
    row = c.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone()
    return row is not None


def _team_exists(c: sqlite3.Connection, team_id: str) -> bool:
    """团队是否存在.

    ⭐ `users.team_id` 是个**外键语义**的字段, 但库里没有真的建外键约束
      (SQLite 建了也没人开 PRAGMA foreign_keys)。没有约束 + 没有校验,
      就能写进一个不存在的 team_id —— 于是**悬空引用**成立:
      用户编辑弹窗的团队选择器会显示一个裸 id, 保存时还把它原样写回。

    所以凡是**写** team_id 的地方, 都要先用它确认目标存在。
    """
    row = c.execute("SELECT 1 FROM teams WHERE id = ?", (team_id,)).fetchone()
    return row is not None


def _ensure_tables():
    """幂等建表 + seed 系统角色/权限/团队 (幂等 INSERT OR IGNORE)."""
    from app.auth.user_repo import _ensure_user_roles_table, _ensure_users_table
    _ensure_users_table()
    c = _conn()
    try:
        # ⚠️ user_roles **不在**这个 script 里: 它的唯一定义在
        #   auth/user_repo.py::_USER_ROLES_SCHEMA。这里曾有第三份副本,
        #   而 CREATE TABLE IF NOT EXISTS 是静默 no-op —— 三份定义并存时,
        #   全新库的列约束由"哪段先跑"决定, 而不是由意图决定。
        #   细节见 _ensure_user_roles_table 的 docstring。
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
        """)
        # 建 RBAC 表用的是同一个连接 c —— 复用连接, 不切断事务边界
        _ensure_user_roles_table(c)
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
    from datetime import datetime
    return datetime.now(UTC).isoformat()


# ============================================================
# Schemas
# ============================================================

class CreateUserRequest(BaseModel):
    username: str
    role_ids: list[str] = []
    team_id: str | None = None
    must_change_password: bool = True


class UpdateUserRequest(BaseModel):
    role_ids: list[str] | None = None
    team_id: str | None = None
    status: str | None = None

    # ⚠️ 字段语义 (2026-10-20 修, 见 update_user 的 docstring):
    #   "缺席" 与 "显式 null" 必须可区分, 否则清空操作会被静默吞掉。
    #   Pydantic v2 的 model_fields_set 只含**客户端实际发来**的字段名,
    #   显式 null 的字段也在里面 → 用它区分"没传"与"传了 null"。
    #   (FastAPI 构造 body model 时保留该语义, 已实测验证)


class UserOut(BaseModel):
    id: str
    username: str
    team_id: str | None = None
    roles: list[str] = []
    status: str
    must_change_password: bool


class CreateRoleRequest(BaseModel):
    name: str
    description: str = ""
    permission_ids: list[str] = []


class UpdateRoleRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    permission_ids: list[str] | None = None


class RoleOut(BaseModel):
    id: str
    name: str
    description: str
    is_system: bool
    permissions: list[str] = []


class CreateTeamRequest(BaseModel):
    name: str
    description: str = ""


class UpdateTeamRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class TeamOut(BaseModel):
    id: str
    name: str
    description: str


# ============================================================
# User management (需要 user:manage)
# ============================================================


def seed_initial_admin() -> str | None:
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
        # ⚠️ 写 team_id 前必须确认目标团队存在 (悬空引用防线)。
        #   与 update_user 同一道校验 —— 只堵更新不堵创建, 悬空引用照样能建出来。
        if req.team_id is not None and not _team_exists(c, req.team_id):
            raise HTTPException(status_code=400, detail="Team not found")
        try:
            c.execute(
                "INSERT INTO users (id, username, password_hash, must_change_password, "
                "team_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, req.username, _hp(initial_pwd),
                 1 if req.must_change_password else 0,
                 req.team_id, "active", _now(), _now()),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Username already exists") from None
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
    """改用户的角色 / 团队 / 状态.

    ⭐ 字段语义 —— "缺席" vs "显式 null" 必须可区分 (2026-10-20 修):
        body 里 **不出现** team_id  → 客户端没打算改团队 → 团队保持原样
        body 里 **出现** team_id:null → 客户端明确要清空 → 团队被清掉

        原实现是 ``if req.team_id is not None:``, 而 Python 的 None 同时代表
        "没传"和"传了null" → **清空团队被静默吞掉**: 界面弹「已更新」,
        团队纹丝不动。改用 Pydantic 的 ``model_fields_set``(只含客户端实际
        发来的字段名)把两者分开。

        role_ids 不受影响: 它一直用 ``[]`` 表示清空(``[] is not None`` 成立),
        语义仍然保留 —— 缺席/显式null 都按"不改"处理。
    """
    _ensure_tables()
    c = _conn()
    try:
        if not _user_exists(c, user_id):
            raise HTTPException(status_code=404, detail="User not found")
        sent = req.model_fields_set
        if "status" in sent and req.status is not None:
            c.execute(
                "UPDATE users SET status = ?, updated_at = ? WHERE id = ?",
                (req.status, _now(), user_id),
            )
        # ⭐ 判据是"客户端发了这个字段", 不是"这个字段不是 None"
        if "team_id" in sent:
            # ⚠️ 写 team_id 前必须确认目标团队存在 (悬空引用防线)。
            #   没有真外键约束, 不校验就能写进一个不存在的 team_id →
            #   编辑弹窗的团队选择器显示裸 id, 保存时还把它原样写回。
            #   显式 null (清空) 不校验 —— 它是"解除引用", 不指向任何团队。
            if req.team_id is not None and not _team_exists(c, req.team_id):
                # 400 而不是 404: 被操作的用户**存在**(路由资源没问题),
                # 有问题的是**请求体里引用的那个团队**不存在。
                raise HTTPException(status_code=400, detail="Team not found")
            c.execute(
                "UPDATE users SET team_id = ?, updated_at = ? WHERE id = ?",
                (req.team_id, _now(), user_id),
            )
        if "role_ids" in sent and req.role_ids is not None:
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
        # ⚠️ 对不存在的用户不能回 ok —— 调用方会以为禁用成功了,
        #   而库里根本没这条记录 (界面就会弹「已禁用」)。
        if not _user_exists(c, user_id):
            raise HTTPException(status_code=404, detail="User not found")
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
    _ensure_tables()
    from app.auth.password import hash_password as _hp
    c = _conn()
    try:
        # ⚠️ 对不存在的用户不能还给他一个初始密码 —— 那是给幽灵发凭证:
        #   界面上会弹一个「密码已重置」, 但没有任何账号能对应上这个密码。
        if not _user_exists(c, user_id):
            raise HTTPException(status_code=404, detail="User not found")
        new_pwd = _gen_password()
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
            raise HTTPException(status_code=409, detail="Role name already exists") from None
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
            raise HTTPException(status_code=409, detail="Team name already exists") from None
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
    """删团队.

    ⭐ 两条语义 (2026-10-20 补):
      1. **active 成员挡住删除** —— 团队是活的组织单元, 有人就删不得。
      2. ⭐ **非 active 成员(已禁用)的 team_id 必须先置空** —— 原实现只挡
         active 成员, 于是已禁用成员的 team_id 会指向一个**即将被删掉的团队**,
         变成**悬空引用**: 编辑弹窗的团队选择器显示一个裸 id, 用户保存时还把
         这个悬空 id 原样写回。于是"团队被删了, 人还挂在不存在的团队上"。
         删之前先解除引用, 悬空状态就不会产生。
    """
    _ensure_tables()
    c = _conn()
    try:
        # ⚠️ 团队不存在也要回 404 —— 否则"删了一个不存在的团队"与"删成功了"
        #   在响应上完全一样, 调用方无从分辨。
        #   (顺序在成员检查之前: "团队不存在" 比 "团队里还有人" 更根本)
        if not _team_exists(c, team_id):
            raise HTTPException(status_code=404, detail="Team not found")
        # 团队下有 active 用户则拒绝
        members = c.execute(
            "SELECT COUNT(*) FROM users WHERE team_id = ? AND status = 'active'",
            (team_id,),
        ).fetchone()[0]
        if members > 0:
            raise HTTPException(
                status_code=409,
                detail=f"Team has {members} active members, cannot delete",
            )
        # 先解除已禁用成员的引用, 再删团队 (同一事务, 不会留中间态)
        detached = c.execute(
            "UPDATE users SET team_id = NULL, updated_at = ? "
            "WHERE team_id = ? AND status != 'active'",
            (_now(), team_id),
        ).rowcount
        c.execute("DELETE FROM teams WHERE id = ?", (team_id,))
        c.commit()
    finally:
        c.close()
    return {"ok": True, "detached_users": detached}
