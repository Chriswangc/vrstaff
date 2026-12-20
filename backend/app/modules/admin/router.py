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
from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import config
from app.api.deps import UserContext, require_permission
from app.rbac import system_role_permissions
from app.storage import dbx
from app.utils.logging_config import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ============================================================
# Helpers
# ============================================================


def _gen_password(length: int = 16) -> str:
    """生成 16 位随机初始密码 (字母+数字)."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _conn():
    """一条 PostgreSQL 连接（走 app.storage.dbx 适配层）。

    ⭐ 切片 5.5：SQLite 时代这里是 `sqlite3.connect(settings.SQLITE_PATH)`
       —— 现在"库文件路径"这个概念不存在了，连接串在 `settings.PG_DSN`，
       且由适配层统一收口（占位符 / 异常分类 / 行取法）。
    """
    return dbx.connect()


def _audit_admin(
    user: UserContext, action: str, resource_type: str, resource_id: str, summary: str = ""
) -> None:
    """管理端写操作留痕；审计故障不吞掉已提交的原业务结果。"""
    try:
        from app.modules.logging.audit import audit

        audit.record(user.id, action, resource_type, resource_id, "SUCCESS", summary)
    except Exception:  # noqa: BLE001 - 审计属于旁路，不能把成功写入报成失败
        logger.warning("[admin] 写入操作审计失败: %s %s", action, resource_id)


def _user_exists(c: dbx.Connection, user_id: str) -> bool:
    """用户是否存在.

    用于"操作一个不存在的用户时不要谎报成功": 原本三个端点
    (改/禁用/重置密码) 对不存在的 user_id 一律回 ok, 界面就会弹
    「已更新」/「已禁用」/「密码已重置」—— 而库里根本没这条记录。
    """
    row = c.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone()
    return row is not None


def _team_exists(c: dbx.Connection, team_id: str) -> bool:
    """团队是否存在.

    ⭐ `users.team_id` 是个**外键语义**的字段, 但库里没有真的建外键约束
      (SQLite 建了也没人开 PRAGMA foreign_keys)。没有约束 + 没有校验,
      就能写进一个不存在的 team_id —— 于是**悬空引用**成立:
      用户编辑弹窗的团队选择器会显示一个裸 id, 保存时还把它原样写回。

    所以凡是**写** team_id 的地方, 都要先用它确认目标存在。
    """
    row = c.execute("SELECT 1 FROM teams WHERE id = ?", (team_id,)).fetchone()
    return row is not None


def _role_exists(c: dbx.Connection, role_id: str) -> bool:
    """角色是否存在.

    ⭐ 与 `_team_exists` 同一个道理: user_roles.role_id 没有外键约束,
      写进一个不存在的 role_id 就是**悬空引用** —— 用户界面上"有角色",
      鉴权时那个角色却解析不出任何权限 (= 没配)。所以凡是**写** role_id
      的地方都要先确认目标存在。
    """
    row = c.execute("SELECT 1 FROM roles WHERE id = ?", (role_id,)).fetchone()
    return row is not None


def _validate_role_ids(c: dbx.Connection, role_ids: list[str]) -> None:
    """校验 role_ids 全部存在于 roles 表 (否则 400)."""
    for rid in role_ids or []:
        if not _role_exists(c, rid):
            raise HTTPException(status_code=400, detail=f"Unknown role id: {rid}")


def _user_has_role(c: dbx.Connection, user_id: str, role_id: str) -> bool:
    row = c.execute(
        "SELECT 1 FROM user_roles WHERE user_id = ? AND role_id = ?", (user_id, role_id)
    ).fetchone()
    return row is not None


def _user_status(c: dbx.Connection, user_id: str) -> str:
    row = c.execute("SELECT status FROM users WHERE id = ?", (user_id,)).fetchone()
    return str(row[0] or "") if row else ""


def _active_admin_count_excluding(c: dbx.Connection, user_id: str) -> int:
    """除该用户外, 还有几个**启用中** (status='active') 的用户持有 role_admin.

    ⚠️ 只数启用中的 (2026-12-05 评审修复): 被禁用的 admin 登不进去
      (deps: status != active ⇒ 401), 把他算作「还有人能管理」等于自锁之后
      才发现没人能改回来。
    """
    row = c.execute(
        "SELECT COUNT(*) FROM user_roles ur JOIN users u ON u.id = ur.user_id "
        "WHERE ur.role_id = 'role_admin' AND ur.user_id != ? AND u.status = 'active'",
        (user_id,),
    ).fetchone()
    return int(row[0]) if row else 0


def _reject_if_last_active_admin(c: dbx.Connection, user_id: str) -> None:
    """这次改动会让系统失去最后一个启用中的 admin ⇒ 拒绝 (409)。

    ⭐ 8-M: 最后一个 admin 保护。系统角色的权限已改成"代码定义、不可编辑" ⇒
      矩阵层面不可能自锁; 但**把人降级/禁用**仍可能自锁: 最后一个 admin 被降成
      viewer 或被禁用之后, 没有任何人还持有 user:manage / role:manage ⇒ 永远没人
      能改回来 (要改回来得先有管理权限, 而管理权限已经没人有了)。

    ⭐ 2026-12-05 评审修复 (P1): 这道保护此前只挂在 update_user 的**改角色**分支上,
      同一函数里的改状态分支与 disable_user 都没有 ⇒ 「禁用最后一个管理员」
      一路畅通, 效果与降级完全一样。三处现在共用这一个判据。
    """
    if (
        _user_has_role(c, user_id, "role_admin")
        and _user_status(c, user_id) == "active"
        and _active_admin_count_excluding(c, user_id) == 0
    ):
        raise HTTPException(
            status_code=409,
            detail="不能移除最后一个启用中的管理员: 改完后将无人能管理用户与角色",
        )


def _ensure_tables():
    """幂等 **seed** 系统角色/权限/团队（幂等 INSERT OR IGNORE）。

    ⛔ 切片 5.5：本函数**不再建表** —— schema 的唯一真相源是 Alembic
       （`alembic/versions/0001_baseline.py`）。
       ⭐ 为什么必须删掉这里的 DDL:
         → 历史上这个函数与 `auth/user_repo.py` 各持一份 `user_roles` 的 DDL，
           其中一份漏了 NOT NULL；而 `CREATE TABLE IF NOT EXISTS` 遇到已存在的表
           是**静默 no-op** ⇒ 全新库的最终约束由"谁先跑"决定，而不是由意图决定。
         → DDL 归一处之后，这类分叉**从根上消失**。
       ⇒ 这里只留**业务数据**的 seed（默认团队 / 权限码 / 系统角色 / 角色-权限关联）。
    """
    from app.auth.user_repo import _ensure_user_roles_table, _ensure_users_table

    _ensure_users_table()
    c = _conn()
    try:
        # ⚠️ user_roles **不在**这里建: 它的 DDL 归 Alembic
        #   （细节见 _ensure_user_roles_table 的 docstring）。
        _ensure_user_roles_table(c)
        # Seed 默认团队
        c.execute(
            "INSERT OR IGNORE INTO teams (id, name, description, created_at) VALUES (?, ?, ?, ?)",
            ("team_default", "默认团队", "默认全员团队", _now()),
        )
        # Seed 默认权限码 (SPEC 1.3 + Slice 6 数字员工权限位)
        #
        # ⭐ 8-M: 补齐 task:read / task:create / action:approve / action:execute ——
        #   这 4 个码 Slice 6 只加进了 rbac.py 的硬编码字典, **没进 permissions 表**,
        #   于是权限矩阵 UI 的勾选列表里根本没有它们(列表来自这张表),
        #   自定义角色即使配了也拿不到任务/审批权 —— 目录缺码 = 分配了也没用。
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
            ("perm_task_read", "task:read", "查看任务与审批", "task"),
            ("perm_task_create", "task:create", "创建任务", "task"),
            ("perm_action_approve", "action:approve", "审批动作", "action"),
            ("perm_action_execute", "action:execute", "执行动作", "action"),
            # ⭐ 设备运维域权限码（与 rbac.py 常量同源 —— 两处都要有,
            #   否则权限矩阵 UI 里勾了也不生效）。
            ("perm_equipment_read", "equipment:read", "查看设备与工单数据", "equipment"),
            ("perm_equipment_operate", "equipment:operate", "提交设备操作与工单", "equipment"),
            # ⭐ 本体（旁路部署的 Auto Ontology）的读/写两档 —— 与 rbac.py 的常量同源。
            #   ⚠️ 目录缺码 = 自定义角色配了也拿不到（矩阵 UI 的勾选列表来自这张表）。
            ("perm_ontology_read", "ontology:read", "查看本体语义层", "ontology"),
            ("perm_ontology_manage", "ontology:manage", "编辑本体语义层", "ontology"),
        ]
        # DocCRM 新权限码：目录必须与 rbac 常量同源（test_permission_catalog_parity）。
        for _code in (
            *(
                f"crm:{resource}:{action}"
                for resource in (
                    "lead",
                    "customer",
                    "contact",
                    "activity",
                    "opportunity",
                    "task",
                    "quote",
                    "contract",
                    "payment",
                )
                for action in ("read", "create", "update", "delete")
            ),
            "crm:customer:pool:read",
            "crm:lead:pool:read",
            "crm:intelligence:use",
            *(f"approval:{name}:read" for name in ("inbox", "initiated", "processed")),
            "approval:quote:decide",
            "approval:contract:decide",
            "graph:read",
            "graph:manage",
            "bi:overview:read",
            *(
                f"ops:{resource}:{action}"
                for resource in ("ticket", "delivery", "success")
                for action in ("read", "create")
            ),
            "system:audit:read",
        ):
            perms.append((f"perm_{_code.replace(':', '_')}", _code, _code, _code.split(":", 1)[0]))
        perm_id_by_code: dict[str, str] = {}
        for pid, code, desc, cat in perms:
            perm_id_by_code[code] = pid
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
                # ⚠️ PG 的 roles.is_system 是 **boolean** —— 必须写 True/False,
                #   写 1/0 会被 PG 拒（integer 塞不进 boolean 列）。
                (rid, name, desc, bool(is_sys), _now()),
            )
        # Seed 角色-权限关联
        # ⭐ 8-M: 系统角色的关联行**从 rbac 常量派生** —— 之前这里手抄了三份
        #   名单(admin 13 / editor 5 / viewer 1), 漏掉了 Slice 6 的 4 个码,
        #   于是"表里存的"与"实际生效的"(17/8/2)长期对不上。
        #   只增不删(INSERT OR IGNORE): 不会抹掉管理员在旧界面上做过的调整,
        #   而生效权限本来就以常量为准, 这里的行只服务于展示与将来可能的迁移。
        for role_name, role_id in (
            ("admin", "role_admin"),
            ("editor", "role_editor"),
            ("viewer", "role_viewer"),
        ):
            for code in sorted(system_role_permissions(role_name)):
                role_pid = perm_id_by_code.get(code)
                # ⭐⭐ 2026-12-11 修：这里原先判的是 `pid is None` —— `pid` 是**上面
                #   权限目录那个 for 的残留变量**（永远是最后一个权限的 id, 非 None）
                #   ⇒ 这道「目录缺码就吭声」的闸**从来没生效过** ⇒ 缺码时
                #   `role_pid` 是 None, 却照样 INSERT ⇒ PG 直接拒
                #   （`null value in column "permission_id"`）⇒ **整个 _ensure_tables 抛**。
                #   本体模块新增 `ontology:read` / `ontology:manage` 时第一次撞上它。
                #   ⚠️ 判据必须落在 `role_pid` 上 —— 判错变量 = 守卫是装饰。
                if role_pid is None:
                    # ⚠️ 常量里有码、目录表里没有 ⇒ 权限目录与代码常量漂了。
                    #   绝不能静默跳过(少一个权限却什么都不说) —— 吭声。
                    logger.error(
                        "[admin] 权限目录缺少权限码 %s (角色 %s), 该码未授予任何角色",
                        code,
                        role_name,
                    )
                    continue
                c.execute(
                    "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                    (role_id, role_pid),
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


class CreateRoleRequest(BaseModel):
    name: str
    description: str = ""
    permission_ids: list[str] = []


class UpdateRoleRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    permission_ids: list[str] | None = None


class CreateTeamRequest(BaseModel):
    name: str
    description: str = ""


class UpdateTeamRequest(BaseModel):
    name: str | None = None
    description: str | None = None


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
            "INSERT OR IGNORE INTO teams (id, name, description, created_at) VALUES (?, ?, ?, ?)",
            ("team_default", "默认团队", "默认全员团队", _now()),
        )
        c.execute(
            "INSERT OR IGNORE INTO roles (id, name, description, is_system, created_at) "
            "VALUES (?, ?, ?, TRUE, ?)",
            ("role_admin", "admin", "系统管理员", _now()),
        )
        admin_id = "user_admin_seed"
        # 固定密码 (本地开发) 或随机密码 (生产默认) — 见 config.ADMIN_SEED_PASSWORD
        initial_pwd = config.settings.ADMIN_SEED_PASSWORD or ("admin" + _gen_password(12))
        c.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "team_id, status, created_at, updated_at) VALUES (?, ?, ?, FALSE, ?, 'active', ?, ?)",
            # ⚠️ PG 的 must_change_password 是 boolean —— 旧代码写 0，
            #   现在必须写 FALSE（写 0 会被 PG 拒: integer 塞不进 boolean 列）。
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
            users.append(
                {
                    "id": r[0],
                    "username": r[1],
                    "team_id": r[2],
                    "status": r[3],
                    "must_change_password": bool(r[4]),
                    "roles": [x[0] for x in roles],
                }
            )
        return {"users": users}
    finally:
        c.close()


@router.post("/users", status_code=201)
def create_user(
    req: CreateUserRequest,
    user: UserContext = Depends(require_permission("user:manage")),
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
                (
                    user_id,
                    req.username,
                    _hp(initial_pwd),
                    # ⚠️ PG 的 must_change_password 是 boolean —— 必须写 True/False,
                    #   写 1/0 会被 PG 拒（integer 塞不进 boolean 列）。
                    bool(req.must_change_password),
                    req.team_id,
                    "active",
                    _now(),
                    _now(),
                ),
            )
        except dbx.IntegrityError:
            raise HTTPException(status_code=409, detail="Username already exists") from None
        _validate_role_ids(c, req.role_ids)
        for rid in req.role_ids:
            c.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (user_id, rid),
            )
        c.commit()
    finally:
        c.close()
    _audit_admin(user, "admin.user.create", "user", user_id, req.username)
    return {"user_id": user_id, "initial_password": initial_pwd}


@router.put("/users/{user_id}")
def update_user(
    user_id: str,
    req: UpdateUserRequest,
    user: UserContext = Depends(require_permission("user:manage")),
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
            # ⭐ 改成非启用状态 = 实质禁用, 与 disable_user 同一道保护
            if req.status != "active":
                _reject_if_last_active_admin(c, user_id)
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
            _validate_role_ids(c, req.role_ids)
            # ⭐ 8-M: 最后一个 admin 保护 (判据与说明见 _reject_if_last_active_admin)。
            if "role_admin" not in req.role_ids:
                _reject_if_last_active_admin(c, user_id)
            c.execute("DELETE FROM user_roles WHERE user_id = ?", (user_id,))
            for rid in req.role_ids:
                c.execute(
                    "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)",
                    (user_id, rid),
                )
        c.commit()
    finally:
        c.close()
    _audit_admin(user, "admin.user.update", "user", user_id, ",".join(sorted(sent)))
    return {"ok": True}


@router.delete("/users/{user_id}")
def disable_user(
    user_id: str,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """软删除: status=disabled.

    ⭐ 禁用最后一个启用中的 admin 会被拒绝 (409): 效果与把他降级完全一样,
      此前这道保护只挂在改角色的分支上, 这里没有 (2026-12-05 评审修复, P1)。
    """
    _ensure_tables()
    c = _conn()
    try:
        # ⚠️ 对不存在的用户不能回 ok —— 调用方会以为禁用成功了,
        #   而库里根本没这条记录 (界面就会弹「已禁用」)。
        if not _user_exists(c, user_id):
            raise HTTPException(status_code=404, detail="User not found")
        _reject_if_last_active_admin(c, user_id)
        c.execute(
            "UPDATE users SET status = 'disabled', updated_at = ? WHERE id = ?",
            (_now(), user_id),
        )
        c.commit()
    finally:
        c.close()
    _audit_admin(user, "admin.user.disable", "user", user_id)
    return {"ok": True}


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: str,
    user: UserContext = Depends(require_permission("user:manage")),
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
            "UPDATE users SET password_hash = ?, must_change_password = TRUE, "
            "updated_at = ? WHERE id = ?",
            (_hp(new_pwd), _now(), user_id),
        )
        c.commit()
    finally:
        c.close()
    _audit_admin(user, "admin.user.reset_password", "user", user_id)
    return {"initial_password": new_pwd}


# ============================================================
# Role / Permission management (需要 role:manage)
# ============================================================


def _validate_permission_ids(c: dbx.Connection, permission_ids: list[str]) -> None:
    """校验 permission_id 都真实存在于 permissions 表.

    ⭐ 为什么必须校验: role_permissions 存的是 permission_id, 权限码在
      permissions 表。写进一个不存在的 id ⇒ 鉴权时 JOIN 查不到那个码 ⇒
      界面显示"配了"、实际"没有" —— 正是本批要修的那类"写了不生效"的
      另一种形态 (悬空引用)。
    """
    for pid in permission_ids or []:
        row = c.execute("SELECT 1 FROM permissions WHERE id = ?", (pid,)).fetchone()
        if row is None:
            raise HTTPException(status_code=400, detail=f"Unknown permission id: {pid}")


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
            if r[3]:
                # ⭐ 8-M: 系统角色的生效权限就是 rbac 里的代码常量 ——
                #   界面显示的必须等于实际生效的那份, 否则又是一次"界面说一套"。
                #   (自定义角色才读 role_permissions 表 —— 那张表才是它的真相源。)
                codes = sorted(system_role_permissions(r[1]))
            else:
                perms = c.execute(
                    "SELECT p.code FROM role_permissions rp "
                    "JOIN permissions p ON p.id = rp.permission_id "
                    "WHERE rp.role_id = ?",
                    (r[0],),
                ).fetchall()
                codes = [p[0] for p in perms]
            result.append(
                {
                    "id": r[0],
                    "name": r[1],
                    "description": r[2],
                    "is_system": bool(r[3]),
                    "permissions": codes,
                }
            )
        return {"roles": result}
    finally:
        c.close()


@router.post("/roles", status_code=201)
def create_role(
    req: CreateRoleRequest,
    user: UserContext = Depends(require_permission("role:manage")),
):
    _ensure_tables()
    import uuid

    role_id = f"role_{uuid.uuid4().hex[:12]}"
    c = _conn()
    try:
        try:
            c.execute(
                "INSERT INTO roles (id, name, description, is_system, created_at) "
                "VALUES (?, ?, ?, FALSE, ?)",
                (role_id, req.name, req.description, _now()),
            )
        except dbx.IntegrityError:
            raise HTTPException(status_code=409, detail="Role name already exists") from None
        _validate_permission_ids(c, req.permission_ids)
        for pid in req.permission_ids:
            c.execute(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                (role_id, pid),
            )
        c.commit()
    finally:
        c.close()
    _audit_admin(user, "admin.role.create", "role", role_id, req.name)
    return {"role_id": role_id}


@router.put("/roles/{role_id}")
def update_role(
    role_id: str,
    req: UpdateRoleRequest,
    user: UserContext = Depends(require_permission("role:manage")),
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
                "UPDATE roles SET name = ? WHERE id = ?",
                (req.name, role_id),
            )
        if req.description is not None:
            c.execute(
                "UPDATE roles SET description = ? WHERE id = ?",
                (req.description, role_id),
            )
        if req.permission_ids is not None:
            # ⭐ 8-M: 系统角色的权限**由代码定义**(app/rbac.py), 界面上不可改。
            #   为什么要在后端拦: 前端把勾选框禁用只是"藏按钮" ——
            #   直调这个端点照样能改, 而改了又不会生效 (生效走常量),
            #   结果是"存了、显示变了、鉴权不认"。这正是本批要消灭的那类谎报。
            #   也顺带保证 admin 不可能把自己锁在门外 (系统矩阵不可编辑)。
            if is_system:
                raise HTTPException(
                    status_code=409,
                    detail="系统角色的权限由代码定义 (app/rbac.py), 不可修改",
                )
            _validate_permission_ids(c, req.permission_ids)
            c.execute("DELETE FROM role_permissions WHERE role_id = ?", (role_id,))
            for pid in req.permission_ids:
                c.execute(
                    "INSERT INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                    (role_id, pid),
                )
        c.commit()
    finally:
        c.close()
    _audit_admin(user, "admin.role.update", "role", role_id)
    return {"ok": True}


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: str,
    user: UserContext = Depends(require_permission("role:manage")),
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
    _audit_admin(user, "admin.role.delete", "role", role_id)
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
                {"id": r[0], "code": r[1], "description": r[2], "category": r[3]} for r in rows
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
    user: UserContext = Depends(require_permission("team:manage")),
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
        except dbx.IntegrityError:
            raise HTTPException(status_code=409, detail="Team name already exists") from None
        c.commit()
    finally:
        c.close()
    _audit_admin(user, "admin.team.create", "team", team_id, req.name)
    return {"team_id": team_id}


@router.put("/teams/{team_id}")
def update_team(
    team_id: str,
    req: UpdateTeamRequest,
    user: UserContext = Depends(require_permission("team:manage")),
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
    _audit_admin(user, "admin.team.update", "team", team_id)
    return {"ok": True}


@router.delete("/teams/{team_id}")
def delete_team(
    team_id: str,
    user: UserContext = Depends(require_permission("team:manage")),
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
    _audit_admin(user, "admin.team.delete", "team", team_id)
    return {"ok": True, "detached_users": detached}
