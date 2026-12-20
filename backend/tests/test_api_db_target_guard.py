"""
================================================================
测试: API 层实际连的是哪个库 — 测试隔离的第二道防线
================================================================

⭐ 2026-10-21 实测挖出来的洞: 整个测试套件的 DB 隔离**曾经完全失效**,
测试实际连的是**生产库**。

证据链 (不是推测, 是探针打印出来的):
  ① conftest 的隔离守卫把 settings 的路径指向 tmp_path ✓
  ② 但 .env 里有 `VRSTAFF_DATA_DIR=C:/vrstaff-data` → 根被显式设置 →
     config._derive_runtime_paths 按"根是整棵树的权威"把那些路径
     **重算**回生产位置 (AGENTS.md 记着这条, 有守卫测试)
  ③ conftest._reset_app_modules 随后把 sys.modules 里的 app.* **整个清掉**,
     下一个 import 造出的新 app.config 又按 .env 重算一次
  → 于是 API 层连的是生产库。

症状极具误导性:
  · seed_initial_admin 返回 None(生产库 users 表已有 4 行) → 12 条用例报错
  · 名册接口读到生产的 19 条任务 → "空库应返回空统计" 断言失败
  · 每一层自检都是绿的 —— 没有一个报错说"你在写生产库"

⭐ 切片 5.5：数据库底座从 SQLite 换成 PostgreSQL ⇒ 这道防线的**等价物**
   从"打开的是哪个**文件**"变成"连的是哪个**库**"：
   隔离不再是"换路径"，而是"**换库**"（`PG_DSN` → `<生产库名>_test`）。

本文件守的**性质不变**: 不看 settings 说什么, 直接问**连接本身**
"你连的是哪个库"。这样即使隔离层再出一次同样的错, 这里也会红。

⚠️ 与 tests/test_isolation_guard.py 的分工:
  · 那边守的是 "settings 层的隔离"（路径、env、连接管理器记忆）
  · 这边守的是 "**实际发生的连接**"（API 层 / 用户仓库层 / 任务层）
  两边都绿才叫隔离成立 —— 单看一边都可能假绿。
================================================================
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 生产库 DSN 的兜底（与 backend/.env 的 PG_DSN 同口径）
DEFAULT_PG_DSN = "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"


def _production_pg_dsn() -> str:
    """生产库的 DSN（从 backend/.env 读; 读不到用兜底字面量）。

    ⚠️ 不能读 `os.environ["PG_DSN"]`: 测试进程里它已经被 conftest 指到
       **测试库**了 ⇒ 拿它当"生产"就是自证（永远相等 ⇒ 永远绿）。
    """
    from dotenv import dotenv_values

    env_path = BACKEND_ROOT / ".env"
    raw = ""
    if env_path.exists():
        raw = (dotenv_values(env_path).get("PG_DSN") or "").strip()
    return raw or DEFAULT_PG_DSN


def _production_db_name() -> str:
    """生产库的**库名**（凭据不回显）。"""
    return urlsplit(_production_pg_dsn()).path.lstrip("/")


def _connected_db_name(conn) -> str:
    """这个连接**实际**连着的库名。

    ⚠️ 用 `SELECT current_database()` 而不是看 settings: settings 是"声称",
    连接是"事实" —— 这正是本文件存在的理由。
    """
    row = conn.execute("SELECT current_database()").fetchone()
    if row is None:
        return ""
    return str(row[0])


def _assert_points_away_from_production(conn, what: str) -> str:
    """断言这条连接连的是**测试库**，并把库名回传（便于进一步断言）。"""
    prod = _production_db_name()
    actual = _connected_db_name(conn)
    assert actual, (
        f"{what} 没有连上任何库 (current_database() 返回空) —— "
        "断言会退化成假绿"
    )
    assert actual != prod, (
        f"{what} 连的是**生产库** ({actual})!\n"
        "测试会读写生产数据 —— 这正是 2026-09-28 那次数据污染事故的形态。\n"
        "隔离靠**换库**（PG_DSN 指向 <生产库名>_test），不是换路径。"
    )
    is_test_db = actual.endswith("_test") or "_test_" in actual
    assert is_test_db, (
        f"{what} 连的库 {actual!r} 不是测试库（应以 '_test' 结尾或含 '_test_' 段，"
        "与 test_isolation_guard._is_test_db_name 同口径）—— "
        "隔离库的名字必须一眼可辨，否则写错库时没人会发现"
    )
    return actual


def test_api_layer_connection_points_at_the_test_database():
    """存储适配层（app.storage.dbx）取的连接必须落在**测试库**里。"""
    from app.storage import dbx

    conn = dbx.connect()
    try:
        _assert_points_away_from_production(conn, "app.storage.dbx.connect()")
    finally:
        conn.close()


def test_conversation_api_connects_to_the_test_database():
    """对话层(会话/消息)也必须在测试库。

    ⚠️ 走的是**连接管理器** (_conn_mgr) —— 它自己持有连接池，
    与 settings 上的字段是两回事, 所以这里直接问连接。
    """
    from app.modules.conversation import router as conv_api

    conv_api.ensure_db()
    conn = conv_api.get_db()
    try:
        _assert_points_away_from_production(conn, "app.modules.conversation.router.get_db()")
    finally:
        conn.close()


def test_task_repo_connects_to_the_test_database():
    """任务域(数字员工的动作账本)也必须在测试库。

    ⚠️ 任务表是动作总线/审批的落脚点, 写错库 = 审批记录进生产库。
    """
    from app.agent.tasks import repo as task_repo

    conn = task_repo._conn()
    try:
        _assert_points_away_from_production(conn, "app.agent.tasks.repo._conn()")
    finally:
        conn.close()


def test_write_lands_in_the_test_database():
    """写进去的行必须落在**测试库**（"写进去就是"而不是"读起来像"）。

    ⚠️ 绝不为了"证明没写生产库"去**查生产库** —— 那是拿生产数据做实验。
       这里的口径是: 连接指向测试库 ⇒ 写进去的就是测试库的。
    """
    from app.storage import dbx

    probe_id = "db_target_probe_conv"
    conn = dbx.connect()
    try:
        _assert_points_away_from_production(conn, "app.storage.dbx.connect() (写入前)")
        conn.execute("DELETE FROM conversations WHERE id = ?", (probe_id,))
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (probe_id, "db_target_probe", "2026-01-01T00:00:00+00:00",
             "2026-01-01T00:00:00+00:00"),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id FROM conversations WHERE id = ?", (probe_id,)
        ).fetchone()
        assert row is not None, "探针行没写进去 —— 连接其实没落到这个库"
    finally:
        try:
            conn.execute("DELETE FROM conversations WHERE id = ?", (probe_id,))
            conn.commit()
        finally:
            conn.close()


def test_probe_itself_does_not_touch_production():
    """兜底: 本文件引用的"生产库"必须能**不触碰**地算出来。

    ⚠️ 2026-10-21 修正: 原来生产库真值是直接读 .env 的 `SQLITE_PATH=`,
    那是**死配置** (根派生会把它重算掉) —— 于是:
      ① 断言拿死配置比 → 假绿 (测试其实在用 C: 生产库)
      ② 探测会对 D: 盘做 exists() 探测 —— D: 是会复位的外接盘,
         读操作可能**永久挂起**, 把整个测试进程拖死。
    这里只做纯计算(不 stat、不 connect), 保证探针本身零副作用。
    """
    prod = _production_db_name()
    assert prod, "算不出生产库名 —— 隔离断言会退化成假绿"
    # ⭐ 必须是真实生产库, 而不是 .env 里的死配置
    assert "D:" not in prod, (
        f"生产库名算成了 D: 上的 ({prod}) —— 那是 .env 里的死配置, "
        "会被 VRSTAFF_DATA_DIR 派生规则重算掉; 拿它做断言等于假绿"
    )
