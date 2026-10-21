"""
================================================================
用户 CRUD（SQLite users 表）
对应规约: specs/auth-permissions-spec.md 第 1.2 节
================================================================
设计思路:
1. 复用 backend/app/api/conversation.py 的 raw sqlite3 模式，
   不引入 ORM（保持现有架构一致性）。
2. users 表字段按 SPEC 1.2 节的 schema 创建。
3. create_user 返回 user_id, get_user_by_username 是 authenticate 的入口。
================================================================
"""

import sqlite3
import uuid
from datetime import UTC
from typing import Any

from app import config

_USERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    must_change_password INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',
    team_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_team ON users(team_id);
CREATE INDEX IF NOT EXISTS idx_users_status ON users(status);
"""


def _ensure_users_table():
    """幂等建表（迁移兼容——测试 setup 可能切换 SQLITE_PATH）"""
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        conn.executescript(_USERS_SCHEMA)
        conn.commit()
    finally:
        conn.close()


# ⚠️⭐ user_roles 的**全仓唯一定义**。api/admin.py 也建这张表, 但它必须
#   import 这个常量/函数, 不得自己再写一份 —— 见 _ensure_user_roles_table。
_USER_ROLES_SCHEMA = """
CREATE TABLE IF NOT EXISTS user_roles (
    user_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    PRIMARY KEY (user_id, role_id)
)
"""


def _ensure_user_roles_table(conn: sqlite3.Connection | None = None) -> None:
    """幂等建 user_roles 表。传入 conn 可复用调用方已打开的连接。

    ⚠️⭐ 为什么必须收敛到一处（2026-10-17 修的真实隐患）:

      这里曾有两份 `user_roles` 的 DDL, api/admin.py 里还有第三份,
      而 `get_user_roles` 那份**漏了 NOT NULL**:
          user_repo.py:88   user_id TEXT NOT NULL, role_id TEXT NOT NULL
          user_repo.py:160  user_id TEXT,         role_id TEXT      ← 弱
          admin.py:67       user_id TEXT NOT NULL, role_id TEXT NOT NULL

      麻烦不在于三份文本不同, 而在于 **`CREATE TABLE IF NOT EXISTS`
      遇到已存在的表是静默 no-op** —— 谁先跑谁定 schema。于是同一个
      "全新库", 首次请求打到登录接口还是打到管理接口, 拿到的
      user_roles 列约束**可能不同**, 而两种都能正常跑。

      这类缺陷不报错、不崩、行为差异小, 极难在测试里被发现 ——
      但它和"类型对不齐"是同一族病: 系统安静地停在某个**没人选择过**的
      状态上。

      项目在角色名 / 意图名 / 端口号上都守住了"单一真相源", DDL 之前
      漏在了同一标准之外。守卫见 tests/test_ddl_single_source_guard.py。
    """
    if conn is not None:
        conn.executescript(_USER_ROLES_SCHEMA)
        conn.commit()
        return
    own = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        own.executescript(_USER_ROLES_SCHEMA)
        own.commit()
    finally:
        own.close()


def _now() -> str:
    from datetime import datetime
    return datetime.now(UTC).isoformat()


def create_user(
    username: str,
    password_hash: str,
    role_ids: list[str] | None = None,
    team_id: str | None = None,
    must_change_password: bool = False,
    status: str = "active",
) -> str:
    """创建用户. 返回 user_id."""
    _ensure_users_table()
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    now = _now()
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        conn.execute(
            """
            INSERT INTO users (id, username, password_hash, must_change_password,
                               status, team_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                username,
                password_hash,
                1 if must_change_password else 0,
                status,
                team_id,
                now,
                now,
            ),
        )
        # 写入用户-角色关联（user_roles 表如果存在则写入，否则跳过）
        if role_ids:
            # ⚠️ DDL 收敛: 复用 _ensure_user_roles_table, 不再就地写一份。
            #   传入当前 conn, 不额外开连接（否则事务边界会被切断）。
            _ensure_user_roles_table(conn)
            for rid in role_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                    (user_id, rid),
                )
        conn.commit()
    finally:
        conn.close()
    return user_id


def get_user_by_username(username: str) -> dict[str, Any] | None:
    """按 username 查用户. 返回 dict 或 None."""
    _ensure_users_table()
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        row = conn.execute(
            "SELECT id, username, password_hash, must_change_password, status, "
            "team_id, created_at, updated_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    keys = [
        "id", "username", "password_hash", "must_change_password",
        "status", "team_id", "created_at", "updated_at",
    ]
    # strict=True: SELECT 列与 keys 一一对应, 列变更时宁可炸也不静默错位
    return dict(zip(keys, row, strict=True))


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    """按 id 查用户. 返回 dict 或 None.

    任务域的 created_by 存的是 user["id"](不是 username), 任务运行器在
    无人值守场景重建权限上下文(permitted_doc_ids)时只能按 id 反查 ——
    那时没有 JWT, 拿不到 username。
    """
    _ensure_users_table()
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        row = conn.execute(
            "SELECT id, username, password_hash, must_change_password, status, "
            "team_id, created_at, updated_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    keys = [
        "id", "username", "password_hash", "must_change_password",
        "status", "team_id", "created_at", "updated_at",
    ]
    return dict(zip(keys, row, strict=True))


def get_user_roles(user_id: str) -> list[str]:
    """查用户的角色 ID 列表."""
    _ensure_users_table()
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        # ⚠️ 这里曾就地写第三份 DDL 且**漏了 NOT NULL**。静默 no-op 之下,
        #   全新库的最终约束取决于哪段代码先跑 —— 详见
        #   _ensure_user_roles_table 的 docstring。
        _ensure_user_roles_table(conn)
        rows = conn.execute(
            "SELECT role_id FROM user_roles WHERE user_id = ?", (user_id,)
        ).fetchall()
    finally:
        conn.close()
    return [r[0] for r in rows]


def update_password_hash(user_id: str, new_hash: str) -> None:
    """更新用户密码哈希 + must_change_password=0."""
    _ensure_users_table()
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0, "
            "updated_at = ? WHERE id = ?",
            (new_hash, _now(), user_id),
        )
        conn.commit()
    finally:
        conn.close()
