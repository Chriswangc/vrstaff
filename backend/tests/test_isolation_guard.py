"""
================================================================
测试: 测试隔离守卫 — 绝不写生产库（PostgreSQL 口径）
================================================================
本文件是 2026-09-29 那次数据污染事故的**回归防线**（PG 化后的形态）。

事故还原 (已实测确认, 非推测):
  生产库里堆了 478 个会话, 其中 455 个是孤儿 (user_id 不在 users 表),
  全部由某个 auth 集成测试的 Alice/Bob 测试会话累积而成。

根因链:
  1. conftest._reset_app_modules 每个测试前后删除 sys.modules 里的 app.*
  2. 测试 fixture 里 patch 的 config.settings.SQLITE_PATH 打在**旧模块实例**上
  3. 后续 import 链又造出一个读 .env (生产路径) 的新 app.config 实例
  4. → 测试数据静默写入生产库, 没有任何报错

失效的关键: 旧 fixture 只重置了 conversation_api._db_initialized,
**漏了 _conn_mgr.reset_for_tests()** —— 而 _conn_mgr._conn_path 才是
"我已在哪个路径建过库"的记忆。

⭐⭐ 2026-10-21 实测修正（第二次同形态事故）: 隔离守卫生效时
  .env 里的 `SQLITE_PATH=` 其实是**死配置** —— config 的派生规则
  ("根显式设置时根是整棵树的权威") 会用 VRSTAFF_DATA_DIR 把它重算掉。
  ⇒ 断言拿 D: 路径去比, 而测试实际用的是 C: 生产库 ⇒ **假绿**。

⭐⭐⭐ 切片 5.5：隔离的**形态**变了（性质不变）
  · SQLite 时代: 隔离 = 换**路径**（settings.SQLITE_PATH → tmp_path）
  · PG 时代:     隔离 = 换**库**（os.environ["PG_DSN"] → <生产库名>_test）
  ⇒ 原来那些"路径记忆 / 路径脱节 / 建表标志"在 PG 时代**换了对应物**:
      路径记忆        → 连接串（settings.PG_DSN）与连接管理器的关系
      建表标志        → 初始化标志（_initialized, 迁移期遗留的空操作）
      "没写进去"      → "没提交 ⇒ 行不落库"（PG 的 autocommit=False）

⭐ 与 tests/test_api_db_target_guard.py 的分工（不重复）:
  · 本文件守**声明层**: 环境变量 / settings / 连接管理器（"声称连哪儿"）
  · 那份守**连接事实**: 直接问连接 "current_database() 是哪个库"
  两边都绿才叫隔离成立 —— 单看一边都可能假绿。

⚠️ 绝不为了"证明没写生产库"去**查生产库** —— 那是拿生产数据做实验。
  口径是: 连接指向测试库 ⇒ 写进去的就是测试库的。
================================================================
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 生产库 DSN 的兜底（与 backend/.env 的 PG_DSN 同口径）
DEFAULT_PG_DSN = "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"

#: 测试库名的后缀（与 tests/_pg_isolation.py::TEST_DB_SUFFIX 同口径）
TEST_DB_SUFFIX = "_test"


def _is_test_db_name(name: str) -> bool:
    """测试库名：以 `_test` 结尾，或含 `_test_` 段（会话域的进程专属库形如 `vrstaff_test_conv_<pid>`）。"""
    return name.endswith(TEST_DB_SUFFIX) or f"{TEST_DB_SUFFIX}_" in name


# ============================================================
# 真值计算（纯计算, 不 stat / 不连生产库）
# ============================================================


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


def _live_settings():
    """取**当前 sys.modules 里的** settings 实例。

    ⚠️ 不能在模块顶层 `from app.config import settings` 缓存它:
    conftest._reset_app_modules 每个测试都会删掉 sys.modules 里的 app.*,
    顶层拿到的引用随即变成**陈旧实例**, 与 app 实际使用的实例不是同一个 ——
    于是测试断言的是"陈旧对象", 而真正建库/写库的是另一个对象,
    表现为"单独跑绿、整文件跑红"。
    """
    import app.config as _cfg

    return _cfg.settings


def _db_name_of(dsn: str) -> str:
    """DSN 里的库名（凭据不回显）。"""
    return urlsplit(dsn).path.lstrip("/")


def _assert_test_database(conn, what: str) -> str:
    """断言这条连接连的是**测试库**, 返回库名。

    ⚠️ 用 `SELECT current_database()` 而不是看 settings: settings 是"声称",
    连接是"事实" —— 隔离失效时两者会分叉, 正是要抓的那一瞬间。
    """
    row = conn.execute("SELECT current_database()").fetchone()
    actual = str(row[0]) if row else ""
    prod = _production_db_name()
    assert actual, f"{what} 没有连上任何库 (current_database() 为空) —— 断言会退化成假绿"
    assert actual != prod, (
        f"{what} 连的是**生产库** ({actual})!\n"
        "测试会读写生产数据 —— 这正是 2026-09-28 / 2026-09-29 两次污染事故的形态。"
    )
    assert _is_test_db_name(actual), (
        f"{what} 连的库 {actual!r} 不是测试库（应以 '_test' 结尾或含 '_test_' 段）—— "
        "隔离库的名字必须一眼可辨, 否则写错库时没人会发现"
    )
    return actual


# ============================================================
# 声明层: 环境变量 / settings 指向测试库
# ============================================================


def test_env_pg_dsn_is_set():
    """⚠️ 必须 setenv, 不能只改 settings 对象。

    _reset_app_modules 之后 app.config 会被**重新 import**, 新实例重新读
    环境变量; 而 pydantic-settings 的优先级是 **环境变量 > .env** ⇒
    只有环境变量能压住 .env 里的生产 DSN。
    """
    raw = os.environ.get("PG_DSN")
    assert raw, (
        "环境变量 PG_DSN 未设置 —— 重新 import 的 app.config "
        "会读到 .env 里的生产 DSN"
    )


def test_env_pg_dsn_points_at_the_test_database():
    """注入的 PG_DSN 必须落在**测试库**（库名以 _test 结尾, 且不是生产库）。"""
    name = _db_name_of(os.environ["PG_DSN"])
    prod = _production_db_name()
    assert name != prod, (
        f"PG_DSN 指向的库 {name!r} 就是生产库 —— 隔离完全失效, 测试会写生产数据"
    )
    assert _is_test_db_name(name), (
        f"PG_DSN 指向的库 {name!r} 不是测试库（应以 '_test' 结尾）"
    )


def test_settings_pg_dsn_points_at_the_test_database():
    """settings 层也必须落在测试库。

    ⚠️ 这一层单独绿没有意义（settings 只是"声称"）⇒ 事实层在
       tests/test_api_db_target_guard.py; 两边都绿才算隔离成立。
    """
    name = _db_name_of(str(_live_settings().PG_DSN))
    prod = _production_db_name()
    assert name != prod, f"settings.PG_DSN 指向生产库 ({name}) —— 隔离失效"
    assert _is_test_db_name(name), f"settings.PG_DSN 指向的不是测试库 ({name})"


def test_settings_and_env_agree_on_the_database():
    """settings 与环境变量必须指向**同一个库**。

    ⚠️ 为什么要这条: 两边分叉意味着"重新 import 一次就漂到别的库" ——
       2026-09-29 那次事故就是这个形态（patch 打在旧实例上, 新实例读 .env）。
    """
    env_name = _db_name_of(os.environ["PG_DSN"])
    set_name = _db_name_of(str(_live_settings().PG_DSN))
    assert env_name == set_name, (
        f"环境变量指向 {env_name!r} 而 settings 指向 {set_name!r} —— "
        "两者分叉 ⇒ 重新 import 的 app.config 会漂到别的库"
    )


# ============================================================
# 连接管理器: 不得再有"路径记忆", 必须走统一收口
# ============================================================


def test_connection_manager_has_no_database_memory():
    """⭐ 路径记忆随 SQLite 一起退役了 —— 不许把它带回来。

    旧形态: `_ConnMgr._conn_path` 记着"我已在哪个路径建过库"
    ⇒ 拿到临时路径也认为"建过了" ⇒ 跳过建表并继续用旧(可能是生产)路径
    ⇒ **2026-09-29 污染事故的根因**。
    ⇒ PG 时代的对应物是"连接串" ⇒ 连接管理器上不许再出现
       "钉死一个库"的属性。
    """
    from app.modules.conversation import router as conv

    for attr in ("_conn_path", "_db_path", "_sqlite_path"):
        assert not hasattr(conv._conn_mgr, attr), (
            f"连接管理器上又长出了 {attr!r} —— 路径记忆已随 SQLite 退役, "
            "把它带回来就等于把 2026-09-29 那次污染事故的根因请回来"
        )


def test_connection_manager_delegates_to_the_storage_layer(monkeypatch):
    """连接必须由 `app.storage.dbx` 统一收口 —— 不许自己开连接。

    ⚠️ 为什么: 适配层是"占位符翻译 / 异常分类 / 池归还"的唯一收口点;
       绕开它 = 绕开池 = 泄漏连接 + SQL 方言分叉。
    """
    from app.modules.conversation import router as conv
    from app.storage import dbx

    calls: list[str] = []
    original = dbx.connect

    def _spy(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("connect")
        return original(*args, **kwargs)

    monkeypatch.setattr(dbx, "connect", _spy)
    conn = conv._conn_mgr.connect()
    try:
        assert calls, "连接管理器没有走 dbx.connect() ⇒ 绕开了统一收口"
    finally:
        conn.close()


def test_connection_manager_reset_clears_the_flag():
    """reset_for_tests() 必须把初始化标志清回 False。

    ⚠️ PG 时代 schema 归 Alembic, 这个标志已是迁移期遗留 ⇒ 但它仍是
       连接管理器"状态"的唯一记忆 ⇒ 重置不干净 = 状态残留。
    """
    from app.modules.conversation import router as conv

    conv._conn_mgr._initialized = True
    conv._conn_mgr.reset_for_tests()
    assert conv._conn_mgr._initialized is False, (
        "reset_for_tests() 没把 _initialized 清回 False ⇒ 状态残留"
    )


# ============================================================
# 核心防线: 写操作只落在测试库
# ============================================================


def test_writing_conversation_lands_in_the_test_database():
    """⭐ 本文件最重要的一条: 建会话必须落在测试库, 且**真的落库**。

    ⚠️ "没写进生产库"不能靠"去查生产库"来证明 ⇒ 口径是:
       连接指向测试库 ⇒ 写进去的就是测试库的。
    """
    from app.modules.conversation.router import ensure_conversation
    from app.storage import dbx

    ensure_conversation("isolation_probe_conv", "隔离探针", user_id="probe_user")

    conn = dbx.connect()
    try:
        _assert_test_database(conn, "写入后的连接")
        row = conn.execute(
            "SELECT id FROM conversations WHERE id = ?", ("isolation_probe_conv",)
        ).fetchone()
        assert row is not None, (
            "探针行没写进去 —— '没污染生产库'可能只是因为**根本没写** ⇒ "
            "本文件会退化成'永远通过'的假绿"
        )
    finally:
        conn.close()


def test_writing_message_lands_in_the_test_database():
    """消息写入同样必须落在测试库。

    ⚠️ messages 有外键 → 先建会话; 并且要断言**两条**消息都在（提交了）。
    """
    from app.modules.conversation.router import ensure_conversation, save_message
    from app.storage import dbx

    ensure_conversation("isolation_probe_conv2", "隔离探针2", user_id="probe_user")
    save_message("isolation_probe_conv2", "m1", "user", "探针消息")
    save_message("isolation_probe_conv2", "m2", "assistant", "探针回复")

    conn = dbx.connect()
    try:
        _assert_test_database(conn, "写入消息后的连接")
        rows = conn.execute(
            "SELECT id FROM messages WHERE conversation_id = ? ORDER BY id",
            ("isolation_probe_conv2",),
        ).fetchall()
        assert len(rows) == 2, (
            f"只读到 {len(rows)} 条消息（应为 2）⇒ 有一轮没提交 ⇒ "
            "'没污染生产库'可能只是因为**根本没写进去**"
        )
    finally:
        conn.close()


def test_users_table_write_lands_in_the_test_database():
    """users 表走 admin.py 的独立连接, 必须同样落在测试库。

    ⚠️ 2026-09-29 的事故就是 users 表被测试会话污染 ⇒ 这条不能少。
    """
    from app.modules.admin import router as admin_mod
    from app.storage import dbx

    conn = admin_mod._conn()
    try:
        _assert_test_database(conn, "app.modules.admin.router._conn()")
        conn.execute(
            "INSERT INTO users (id, username, password_hash, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "isolation_probe_user",
                "isolation_probe_u",
                "x",
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT id FROM users WHERE id = ?", ("isolation_probe_user",)
        ).fetchone()
        assert row is not None, "探针用户没写进测试库 ⇒ users 表的写入路径没被覆盖"
    finally:
        conn.close()


def test_documents_table_write_lands_in_the_test_database():
    """documents 表历史上出过整表清空生产库的事故(2026-09-28), 一并守住。

    ⚠️ PG 时代 schema 归 Alembic ⇒ 这里守的是"**写入落点**"，
       不是"建表"（建表已不是业务模块的职责）。
    """
    from app.knowledge.ingestion.ingest import create_document_record
    from app.storage import dbx

    doc_id = create_document_record("isolation_probe.txt", "txt", 10)

    conn = dbx.connect()
    try:
        _assert_test_database(conn, "写入文档后的连接")
        row = conn.execute(
            "SELECT id FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        assert row is not None, "探针文档没写进测试库 ⇒ documents 的写入路径没被覆盖"
    finally:
        conn.close()


def test_under_test_database_is_not_production():
    """兜底: 测试正在使用的库, 必须不是生产库。"""
    from app.storage import dbx

    conn = dbx.connect()
    try:
        actual = _assert_test_database(conn, "app.storage.dbx.connect()")
    finally:
        conn.close()
    prod = _production_db_name()
    assert actual != prod, (
        f"测试正在使用生产库! 测试库={actual} 生产库={prod} —— 这是最严重的隔离失效"
    )
