"""
================================================================
测试: API 层实际连的是哪个库 — 测试隔离的第二道防线
================================================================

⭐ 2026-10-21 实测挖出来的洞: 整个测试套件的 DB 隔离**曾经完全失效**,
测试实际连的是**生产库** C:/vrstaff-data/sqlite/conversations.db。

证据链 (不是推测, 是探针打印出来的):
  ① conftest._isolate_sqlite 把 settings.SQLITE_PATH 指向 tmp_path ✓
  ② 但 .env 里有 `VRSTAFF_DATA_DIR=C:/vrstaff-data` → 根被显式设置 →
     config._derive_runtime_paths 按"根是整棵树的权威"把 SQLITE_PATH
     **重算**回生产路径 (AGENTS.md 记着这条, 有守卫测试)
  ③ conftest._reset_app_modules 随后把 sys.modules 里的 app.* **整个清掉**,
     下一个 import 造出的新 app.config 又按 .env 重算一次
  → 于是 API 层(它自己 `sqlite3.connect(config.settings.SQLITE_PATH)`)
     连的是生产库。

症状极具误导性:
  · seed_initial_admin 返回 None(生产库 users 表已有 4 行) → 12 条用例报错
  · 名册接口读到生产的 19 条任务 → "空库应返回空统计" 断言失败
  · 每一层自检都是绿的 —— 没有一个报错说"你在写生产库"

本文件守的是**第二道防线**: 不看 settings 说什么, 直接问**连接本身**
"你打开的是哪个文件"。这样即使 settings 层再出一次同样的错, 这里也会红。

⚠️ 与 tests/test_isolation_guard.py 的分工:
  · 那边守的是 "settings 层的隔离" (路径、env、连接管理器记忆)
  · 这边守的是 "**实际发生的连接**" (API 层 / 用户仓库层 / 任务层)
  两边都绿才叫隔离成立 —— 单看一边都可能假绿。
================================================================
"""

import sqlite3
from pathlib import Path


def _connected_file(conn: sqlite3.Connection) -> str:
    """这个连接实际打开的文件路径。

    ⚠️ 用 PRAGMA database_list 而不是看 settings: settings 是"声称",
    连接是"事实"。PRAGMA 对 :memory: 返回空串, 对文件库返回真实路径。
    """
    rows = conn.execute("PRAGMA database_list").fetchall()
    for _seq, name, file in rows:
        if name == "main":
            return str(file or "")
    return ""


def _assert_points_into(tmp_root: str, actual: str, what: str) -> None:
    assert actual, (
        f"{what} 没有连到文件库 (实际: {actual!r}) —— "
        "测试期应当连临时库; 连到 :memory: 同样不可接受(它绕过磁盘断言)"
    )
    assert str(Path(actual).resolve()).startswith(str(Path(tmp_root).resolve())), (
        f"{what} 连的不是临时库!\n"
        f"  实际: {actual}\n"
        f"  期望在: {tmp_root}\n"
        "测试会读写生产库 —— 这正是 2026-09-28 那次数据污染事故的形态。"
    )


def test_admin_api_connects_to_temp_db(tmp_path):
    """app/api/admin.py 的连接必须落在 tmp_path 里。

    ⚠️ admin 层走的是**自己的** _conn() (不走 conversation 的连接管理器),
    所以它的路径记忆是独立的一份 —— 上面那套守卫覆盖不到它。
    """
    from app.api import admin as admin_api

    admin_api._ensure_tables()
    conn = admin_api._conn()
    try:
        actual = _connected_file(conn)
    finally:
        conn.close()
    _assert_points_into(str(tmp_path), actual, "app.api.admin._conn()")


def test_users_table_write_lands_in_temp_db(tmp_path):
    """写一条用户, 必须落在临时库 (不是"读起来像"而是"写进去就是")。"""
    from app.api import admin as admin_api

    admin_api._ensure_tables()
    conn = admin_api._conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO users (id, username, password_hash, created_at)"
            " VALUES (?,?,?,?)",
            ("db_target_probe", "db_target_probe", "x", "2026-01-01"),
        )
        conn.commit()
        actual = _connected_file(conn)
    finally:
        conn.close()
    _assert_points_into(str(tmp_path), actual, "app.api.admin._conn() (写入后)")


def test_conversation_api_connects_to_temp_db(tmp_path):
    """对话层(会话/消息)也必须在临时库。

    ⚠️ 走的是**连接管理器** (_conn_mgr), 它自己记着"已在哪个路径建过库" ——
    那是另一份路径记忆, 与 settings 上的路径是两回事, 所以这里直接问连接。
    """
    from app.api import conversation as conv_api

    conv_api.ensure_db()
    conn = conv_api.get_db()
    try:
        actual = _connected_file(conn)
    finally:
        conn.close()
    _assert_points_into(str(tmp_path), actual, "app.api.conversation.get_db()")


def test_task_repo_connects_to_temp_db(tmp_path):
    """任务域(数字员工的动作账本)也必须在临时库。

    ⚠️ 任务表是动作总线/审批的落脚点, 写错库 = 审批记录进生产库。
    """
    from app.tasks import repo as task_repo

    conn = task_repo._conn()
    try:
        actual = _connected_file(conn)
    finally:
        conn.close()
    _assert_points_into(str(tmp_path), actual, "app.tasks.repo._conn()")


def test_probe_itself_does_not_touch_production():
    """兜底: 本文件引用的"生产库"必须能**不触碰**地算出来。

    ⚠️ 2026-10-21 修正: 原来生产库真值是直接读 .env 的 `SQLITE_PATH=`,
    那是**死配置** (根派生会把它重算掉) —— 于是:
      ① 断言拿死配置比 → 假绿 (测试其实在用 C: 生产库)
      ② _count_rows 会对 D: 盘做 exists() 探测 —— D: 是会复位的外接盘,
         读操作可能**永久挂起**, 把整个测试进程拖死。
    这里只做纯计算(不 stat、不 connect), 保证探针本身零副作用。
    """
    from tests.test_isolation_guard import _prod_db_path

    prod = _prod_db_path()
    assert str(prod), "算不出生产库路径 —— 隔离断言会退化成假绿"
    # ⭐ 必须是 C: 上的真实生产库, 而不是 .env 里的 D: 死配置
    assert "D:" not in str(prod), (
        f"生产库路径算成了 D: ({prod}) —— 那是 .env 里的死配置, "
        "会被 VRSTAFF_DATA_DIR 派生规则重算掉; 拿它做断言等于假绿, "
        "而且会对会复位的外接盘做读探测"
    )
