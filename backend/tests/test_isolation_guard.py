"""
================================================================
测试: 测试隔离守卫 — 绝不写生产库
================================================================
本文件是 2026-09-29 那次数据污染事故的**回归防线**。

事故还原 (已实测确认, 非推测):
  生产库 D:/vrstaff-data/sqlite/conversations.db 里有 478 个会话,
  其中 455 个是孤儿 (user_id 不在 users 表), 全部由
  test_api_auth_integration.py 的 Alice/Bob 测试会话累积而成。

根因链:
  1. conftest._reset_app_modules 每个测试前后删除 sys.modules 里的 app.*
  2. 测试 fixture 里 patch 的 config.settings.SQLITE_PATH 打在**旧模块实例**上
  3. 后续 import 链又造出一个读 .env (生产路径) 的新 app.config 实例
  4. → 测试数据静默写入生产库, 没有任何报错

失效的关键: 旧 fixture 只重置了 conversation_api._db_initialized,
**漏了 _conn_mgr.reset_for_tests()** —— 而 _conn_mgr._conn_path 才是
"我已在哪个路径建过库"的记忆。

本测试不依赖业务逻辑, 只验证"测试跑完, 真库没被动过"。
================================================================
"""

import os
import sqlite3
from pathlib import Path


def _live_settings():
    """取**当前 sys.modules 里的** settings 实例。

    ⚠️ 不能在模块顶层 `from app.config import settings` 缓存它:
    conftest._reset_app_modules 每个测试都会删掉 sys.modules 里的 app.*,
    顶层拿到的引用随即变成**陈旧实例**, 与 app 实际使用的实例不是同一个 ——
    于是测试断言的是"陈旧对象", 而真正建库/写库的是另一个对象,
    表现为"单独跑绿、整文件跑红" (本次就踩了这个坑)。
    """
    import app.config as _cfg
    return _cfg.settings


def _prod_db_path() -> Path:
    """生产库真值。

    ⚠️ 不能读 settings.SQLITE_PATH —— 守卫生效时它已被指向 tmp_path,
    那样读到的就是临时库, 断言会永远成立(假绿)。必须自己算。

    ⭐⚠️ 2026-10-21 实测修正: 原来只读 .env 里的 `SQLITE_PATH=`,
    那是**死配置** —— config 的派生规则("根显式设置时根是整棵树的权威")
    会用 VRSTAFF_DATA_DIR 把它重算掉, 所以 .env 里那条 D: 路径**根本不是**
    实际使用的生产库。后果有两个方向:
      ① 断言拿 D: 路径去比, 而测试实际用的是 C: 生产库 → **假绿**
      ② `_count_rows(prod, ...)` 会对 D: 做 exists() 探测 ——
         而 D: 是会复位的外接盘, 读操作可能**永久挂起**。
    所以这里必须按**同一套派生规则**算出真实生产路径:
    先看根(VRSTAFF_DATA_DIR)有没有显式设置, 有就从根派生; 没有才用
    .env 里单独钉的 SQLITE_PATH。
    """
    env_file = Path(__file__).resolve().parents[1] / ".env"
    env: dict[str, str] = {}
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()

    # ① 根显式设置 → 根是权威, 路径从根派生 (与 config._derive_runtime_paths 同款)
    root = env.get("VRSTAFF_DATA_DIR", "").rstrip("/\\")
    if root:
        return Path(root) / "sqlite" / "conversations.db"

    # ② 根没设 → 用 .env 里单独钉的 SQLITE_PATH
    value = env.get("SQLITE_PATH", "")
    if value:
        return Path(value)

    # ③ .env 缺失时回落 settings —— 此时无法断言隔离, 至少给出可诊断的路径
    return Path(_live_settings().SQLITE_PATH)


def _count_rows(db: Path, table: str) -> int:
    """行数; 表/库不存在返回 -1 (区别于"存在但是 0 行")。

    ⚠️ execute 只接受字面量 SQL, 按表名分派 (安全门禁: 不给拼接/f-string
    留形状); 白名单之外的表名直接拒绝。
    ⚠️ 先判 exists 再 connect: connect 一个不存在的路径会**创建**空库文件,
       对生产路径的探测绝不能有写副作用。
    """
    if not db.exists():
        return -1
    conn = sqlite3.connect(db)
    try:
        if table == "conversations":
            return conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        if table == "messages":
            return conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        if table == "documents":
            return conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        if table == "users":
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        raise ValueError(f"未登记的表名: {table}")
    except sqlite3.OperationalError:
        return -1
    finally:
        conn.close()


# ============================================================
# 守卫自身: 测试期间 SQLITE_PATH 必须指向临时库
# ============================================================

def test_isolation_guard_redirects_sqlite_to_tmp(tmp_path):
    """守卫生效时, _live_settings().SQLITE_PATH 必须在 tmp_path 下"""
    assert str(_live_settings().SQLITE_PATH).startswith(str(tmp_path)), (
        f"守卫未生效: SQLITE_PATH={_live_settings().SQLITE_PATH} 不在 tmp_path={tmp_path} 内, "
        "测试会写入生产库。"
    )


def test_isolation_guard_sets_env_var():
    """⚠️ 必须 setenv, 不能只改 settings 对象。

    _reset_app_modules 之后 app.config 会被**重新 import**, 新实例走
    load_dotenv 读 .env; 环境变量优先级高于 .env, 所以只有 setenv 能压住它。
    """
    assert os.environ.get("SQLITE_PATH"), (
        "环境变量 SQLITE_PATH 未设置 —— 重新 import 的 app.config "
        "会读到 .env 里的生产路径"
    )


def test_connection_manager_knows_tmp_path():
    """⚠️ _conn_mgr 必须已重置 —— 否则它记着"已在生产路径建过库",
    拿到临时路径也认为"建过了"而跳过 CREATE TABLE, 继续用旧路径。"""
    from app.api import conversation

    assert conversation._conn_mgr._conn_path is None, (
        f"_conn_mgr._conn_path 未重置: {conversation._conn_mgr._conn_path} —— "
        "它会跳过建表并继续使用旧(可能是生产)路径"
    )


def test_connection_manager_initialized_flag_reset():
    """_initialized 也必须为 False, 否则首次连接不会建表"""
    from app.api import conversation

    assert conversation._conn_mgr._initialized is False, (
        "_conn_mgr._initialized 未重置 —— 首次连接会跳过建表"
    )


def test_db_file_actually_created_in_tmp(tmp_path):
    """守卫必须让连接真的落到临时文件上"""
    from app.api import conversation

    conversation.ensure_db()
    assert Path(_live_settings().SQLITE_PATH).exists()
    assert str(_live_settings().SQLITE_PATH).startswith(str(tmp_path))


# ============================================================
# 核心防线: 写操作只落在临时库
# ============================================================

def test_writing_conversation_does_not_touch_prod_db():
    """⭐ 本文件最重要的一条: 模拟"测试里建会话", 断言生产库行数不变。"""
    prod = _prod_db_path()
    before = _count_rows(prod, "conversations")

    # 走真实代码路径 (与 chat.py 调用方式一致)
    from app.api.conversation import ensure_conversation

    ensure_conversation("isolation_probe_conv", "隔离探针", user_id="probe_user")

    after = _count_rows(prod, "conversations")
    assert before == after, (
        f"生产库被写入了! conversations 行数 {before} → {after} (db={prod})。"
        "测试隔离失效。"
    )

    # 同时确认临时库里确实写进去了 —— 否则"没污染"是因为根本没写
    assert _count_rows(Path(_live_settings().SQLITE_PATH), "conversations") >= 1, (
        "临时库里没有记录 —— 测试可能根本没执行到写入, "
        "本文件会退化成'永远通过'的假绿"
    )


def test_writing_message_does_not_touch_prod_db():
    """消息写入同样不得碰生产库"""
    prod = _prod_db_path()
    before_msgs = _count_rows(prod, "messages")
    before_convs = _count_rows(prod, "conversations")

    from app.api.conversation import ensure_conversation, save_message

    ensure_conversation("isolation_probe_conv2", "隔离探针2", user_id="probe_user")
    save_message("isolation_probe_conv2", "m1", "user", "探针消息")
    save_message("isolation_probe_conv2", "m2", "assistant", "探针回复")

    assert _count_rows(prod, "messages") == before_msgs, "生产库 messages 被写入"
    assert _count_rows(prod, "conversations") == before_convs, "生产库 conversations 被写入"


def test_users_table_also_isolated():
    """users 表走 admin.py 的独立连接, 必须同样被守卫覆盖"""
    prod = _prod_db_path()
    before = _count_rows(prod, "users")

    from app.api.admin import _conn, _ensure_tables

    _ensure_tables()
    conn = _conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO users (id, username, password_hash, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("isolation_probe_user", "probe_u", "x", "2026-01-01"),
        )
        conn.commit()
    finally:
        conn.close()

    assert _count_rows(prod, "users") == before, "生产库 users 被写入"


def test_documents_table_also_isolated():
    """documents 表历史上出过整表清空生产库的事故(2026-09-28), 一并守住"""
    prod = _prod_db_path()
    before = _count_rows(prod, "documents")

    from app.ingestion.ingest import _ensure_documents_table

    _ensure_documents_table()

    assert _count_rows(prod, "documents") == before, "生产库 documents 被写入"


def test_under_test_path_is_not_production():
    """兜底: 测试正在使用的库, 必须不是生产库。"""
    prod = _prod_db_path()
    tmp = Path(_live_settings().SQLITE_PATH)
    assert str(tmp) != str(prod), (
        f"测试正在使用生产库! tmp={tmp} prod={prod} —— 这是最严重的隔离失效"
    )
