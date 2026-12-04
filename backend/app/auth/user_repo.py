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


def get_role_labels(role_refs: list[str]) -> dict[str, str]:
    """角色引用 → 显示名 (2026-10-30 批次 8-O)。

    ⭐ **为什么需要它**: 一个用户的角色在 ``roles`` 数组里是**两种形态混在一起**的 ——
      系统角色被翻译成短名 (``admin`` / ``editor`` / ``viewer``),
      自定义角色原样保留 role id (形如 ``role_<hex12>``)。
      前端若直接把数组渲染成徽标, 自定义角色就会显示成一串**内部标识**
      —— 与 8-N 修掉的「审批发起人显示裸 id」同族缺陷。

    ⚠️ **键与前端拿到的 roles 数组逐字一致**: 系统角色用短名, 自定义角色用 id。
      前端可以拿同一个字符串去 roles 与 role_labels 里各查一次。

    ⚠️ ``roles`` 表的 DDL 与种子在 ``app/api/admin.py::_ensure_tables()`` 里
      (历史上分家了), 所以这里的查询必须扛得住"表还不存在" ——
      查不到就**回落到引用本身**(难看但为真), 绝不给一个编出来的名字。
    """
    refs = [r for r in (role_refs or []) if r]
    if not refs:
        return {}
    # 兜底: 认不出来就不改写(同 8-N「解析不出来不进映射」的规矩)
    out: dict[str, str] = {r: r for r in refs}
    try:
        conn = sqlite3.connect(config.settings.SQLITE_PATH)
    except sqlite3.Error:
        return out
    try:
        # ⭐ id 与 name 都查: 系统角色的引用是**短名**(在 name 列),
        #   自定义角色的引用是**id**(在 id 列) —— 只查一列会漏掉一半。
        placeholders = ",".join("?" * len(refs))
        rows = conn.execute(
            f"SELECT id, name FROM roles WHERE id IN ({placeholders}) "
            f"OR name IN ({placeholders})",
            refs + refs,
        ).fetchall()
    except sqlite3.Error:
        return out
    finally:
        conn.close()
    by_key: dict[str, str] = {}
    for rid, name in rows:
        by_key[rid] = name
        by_key[name] = name
    for ref in refs:
        if ref in by_key:
            out[ref] = by_key[ref]
    return out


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


def resolve_user_display_names(refs: list[str]) -> dict[str, str]:
    """一批用户引用 → {引用: 用户名}。

    ⚠⭐ 引用有**两套口径**, 解析必须两种都试:
      存量数据存 username(如 'admin'), 新数据存 user_id(如 'user_admin_seed')
      —— 这不是猜测, app/tasks/approval.py::self_approval_denied 的注释
      记录了这个历史(2026-10-27 浏览器走查实测: 库里两种都落过)。
      只认其中一种 ⇒ 另一半永远显示成裸 id, 而那正是本模块要消灭的东西。

    ⚠ 认不出来的引用**不进映射**(不是占位符、不是空串):
      调用方据此回落到原始值, 而不是显示一个编出来的名字。
      "猜一个名字"比"显示原始值"更糟 —— 后者至少是真的。

    ⚠ 参数上限: SQLite 单条 SQL 的占位符上限是 999 ⇒ 按批查
      (每批 400 个引用 = 800 个占位符, 留出余量)。
    """
    wanted = list(dict.fromkeys(r for r in refs if r))
    if not wanted:
        return {}
    _ensure_users_table()
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        by_id: dict[str, str] = {}
        by_name: dict[str, str] = {}
        for start in range(0, len(wanted), 400):
            batch = wanted[start : start + 400]
            ph = ",".join("?" * len(batch))
            rows = conn.execute(
                f"SELECT id, username FROM users "  # noqa: S608 - 占位符数量由代码生成
                f"WHERE id IN ({ph}) OR username IN ({ph})",
                (*batch, *batch),
            ).fetchall()
            for uid, uname in rows:
                by_id[uid] = uname
                by_name[uname] = uname
    finally:
        conn.close()

    out: dict[str, str] = {}
    for ref in wanted:
        # id 口径优先: id 是系统生成的(user_<...>), 与人写的 username
        # 撞车的概率可忽略; 真撞上了以 id 为准 —— 它是"这条引用明确指向
        # 的这个人", 而 username 只是别名。
        name = by_id.get(ref) or by_name.get(ref)
        if name:
            out[ref] = name
    return out
