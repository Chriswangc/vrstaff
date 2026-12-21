"""
================================================================
模块名: app/auth/user_repo.py
作用: 用户 CRUD（PostgreSQL users / user_roles 表）
对应规约: specs/auth-permissions-spec.md 第 1.2 节
================================================================
设计思路:
1. ⭐ 切片 5.3: 存储底座从 stdlib sqlite3 换成 PostgreSQL, 统一走
   app.storage.dbx 适配层（连接 / 占位符 / 异常分类 / 行取法由适配层收口）。
   **业务语义逐字不变**：函数签名、返回 dict 的键与形状、幂等性都不动。
2. ⭐ schema 的唯一真相源是 Alembic（backend/alembic/versions/0001_baseline.py）
   ⇒ 本模块**不再建表**。_ensure_users_table / _ensure_user_roles_table 保留为
   **幂等空操作**的兼容入口，因为 api/deps.py 与 api/admin.py 仍在 import 它们
   （那两个模块在切片 5.5 会连同调用点一起摘掉）。
3. create_user 返回 user_id, get_user_by_username 是 authenticate 的入口。
================================================================
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.storage import dbx


def _ensure_users_table() -> None:
    """兼容入口：users 表已由 Alembic 建好 ⇒ 这里**什么都不做**。

    ⚠️ 为什么还留着: api/deps.py 与 api/admin.py 仍在 import 并调用它,
       此刻删掉会让那两个模块 ImportError ⇒ 切片 5.5 之前必须留着。
    ⚠️ 为什么不能在这里建表: schema 的真相源只能是 Alembic ——
       "谁先跑谁定 schema"的静默 no-op 隐患正是这个函数当年存在的根因。
    """
    return None


def _ensure_user_roles_table(conn: dbx.Connection | None = None) -> None:
    """兼容入口：user_roles 表已由 Alembic 建好 ⇒ 这里**什么都不做**。

    ⚠️ 历史隐患（2026-10-17 修的真实事故）: 过去全仓有三份 user_roles 的 DDL
       （user_repo 两份 + api/admin.py 一份），其中一份**漏了 NOT NULL**。
       `CREATE TABLE IF NOT EXISTS` 遇到已存在的表是**静默 no-op** ⇒
       谁先跑谁定 schema，"全新库"的最终约束由调用顺序而不是由意图决定。
       现在 DDL 归 Alembic（约束写死在那里），这类分叉**从根上消失**。
    ⚠️ `conn` 形参保留: 调用方（api/admin.py）按"复用调用方连接"的形状调用，
       切片 5.5 会连同调用点一起摘掉。
    """
    return None


def _now() -> datetime:
    """当前时刻（带时区）—— 写 PG 的 timestamptz 用。

    ⚠️ 为什么必须带时区: PG 的 timestamptz 存的是**绝对时刻**；
       不带时区的 datetime 会被按会话时区解释 ⇒ 存进去的时间会漂。
       SQLite 时代写的是 `datetime('now','localtime')`（服务器本地时间），
       迁移期口径统一到 UTC（与 alembic 基线第 3 条一致）。
    """
    return datetime.now(UTC)


def _iso(value: Any) -> Any:
    """timestamptz → ISO 文本（保持 SQLite 时代返回值的形状不变）。

    ⚠️ 为什么: 业务语义要**逐字**保持 —— 旧实现存的是
       `datetime.now(UTC).isoformat()` 文本, 调用方拿到的也是字符串；
       PG 读出来是 datetime 对象 ⇒ 这里转回 ISO 文本，
       免得下游（API 响应 / 前端）多出一处类型分支。
    """
    return value.isoformat() if isinstance(value, datetime) else value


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
    conn = dbx.connect()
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
                # ⚠️ PG 里 must_change_password 是 boolean —— 必须写 True/False,
                #   写 1/0 会被 PG 拒（integer 塞不进 boolean 列）。
                bool(must_change_password),
                status,
                team_id,
                now,
                now,
            ),
        )
        # 写入用户-角色关联（幂等：同一 (user_id, role_id) 只落一行）
        if role_ids:
            for rid in role_ids:
                # ⚠️ INSERT OR IGNORE 由适配层翻成 ON CONFLICT DO NOTHING ——
                #   这里是**业务数据**（用户-角色绑定），不是 schema，必须保留。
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
    conn = dbx.connect()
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
    data = dict(zip(keys, row, strict=True))
    data["created_at"] = _iso(data["created_at"])
    data["updated_at"] = _iso(data["updated_at"])
    return data


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    """按 id 查用户. 返回 dict 或 None.

    任务域的 created_by 存的是 user["id"](不是 username), 任务运行器在
    无人值守场景重建权限上下文(permitted_doc_ids)时只能按 id 反查 ——
    那时没有 JWT, 拿不到 username。
    """
    _ensure_users_table()
    conn = dbx.connect()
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
    data = dict(zip(keys, row, strict=True))
    data["created_at"] = _iso(data["created_at"])
    data["updated_at"] = _iso(data["updated_at"])
    return data


def get_user_roles(user_id: str) -> list[str]:
    """查用户的角色 ID 列表."""
    _ensure_users_table()
    conn = dbx.connect()
    try:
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

    ⚠️ ``roles`` 表由 Alembic 建（api/admin.py 负责 seed）—— 这里的查询必须
      扛得住"表还不存在 / 库不可用" ⇒ 查不到就**回落到引用本身**(难看但为真),
      绝不给一个编出来的名字。
    """
    refs = [r for r in (role_refs or []) if r]
    if not refs:
        return {}
    # 兜底: 认不出来就不改写(同 8-N「解析不出来不进映射」的规矩)
    out: dict[str, str] = {r: r for r in refs}
    try:
        conn = dbx.connect()
    except dbx.DBError:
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
    except dbx.DBError:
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


def update_password_hash(user_id: str, new_hash: str, *, clear_must_change: bool = True) -> None:
    """更新用户密码哈希; clear_must_change=True 时同时清 must_change_password。

    ⭐ 2026-12-21 评审修复: bcrypt 透明重哈希只是升级存储格式, 不是用户改密,
    必须传 clear_must_change=False, 否则首次登录就绕过了强制改密。
    """
    _ensure_users_table()
    conn = dbx.connect()
    try:
        if clear_must_change:
            conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = ?, "
                "updated_at = ? WHERE id = ?",
                # ⚠️ PG 里 must_change_password 是 boolean —— 旧代码写 0,
                #   现在必须写 False（写 0 会被 PG 拒: integer 塞不进 boolean 列）。
                (new_hash, False, _now(), user_id),
            )
        else:
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (new_hash, _now(), user_id),
            )
        conn.commit()
    finally:
        conn.close()


def resolve_user_display_names(refs: list[str]) -> dict[str, str]:
    """一批用户引用 → {引用: 用户名}。

    ⚠⭐ 引用有**两套口径**, 解析必须两种都试:
      存量数据存 username(如 'admin'), 新数据存 user_id(如 'user_admin_seed')
      —— 这不是猜测, app/agent/tasks/approval.py::self_approval_denied 的注释
      记录了这个历史(2026-10-27 浏览器走查实测: 库里两种都落过)。
      只认其中一种 ⇒ 另一半永远显示成裸 id, 而那正是本模块要消灭的东西。

    ⚠ 认不出来的引用**不进映射**(不是占位符、不是空串):
      调用方据此回落到原始值, 而不是显示一个编出来的名字。
      "猜一个名字"比"显示原始值"更糟 —— 后者至少是真的。

    ⚠ 参数上限: 保持按批查（每批 400 个引用 = 800 个占位符）。
      PG 的参数上限比 SQLite 宽松得多, 但批大小沿用原值 —— 改它没有收益,
      反而会让"两套口径"的分批逻辑多一个变量。
    """
    wanted = list(dict.fromkeys(r for r in refs if r))
    if not wanted:
        return {}
    _ensure_users_table()
    conn = dbx.connect()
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
