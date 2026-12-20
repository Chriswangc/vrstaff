"""api/conversation.py 单元测试 — DB helpers

⭐ 切片 5.3: 存储底座从 SQLite 换成 PostgreSQL ⇒
  · 用例隔离由全局 conftest 负责（每个用例前清空业务数据表，
    见 backend/tests/conftest.py 的 `_reset_pg_data`）；
  · schema 不再由业务代码建 ⇒ 断言改成查 **PG 的 information_schema**
    （真相源是 Alembic，见 backend/alembic/versions/0001_baseline.py）。
"""

from tests._conv_pg import _isolate_conv_pg, conv_pg_dsn  # noqa: F401


def _column_names(table: str) -> set[str]:
    """PG 里某张表的列名集合（schema 的真相源 = Alembic）。"""
    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            (table,),
        ).fetchall()
    finally:
        conn.close()
    return {r[0] for r in rows}


def test_ensure_db_idempotent():
    """ensure_db 现在是**空操作**（schema 归 Alembic）⇒ 调多次不炸，表仍在。"""
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_db()
    assert _column_names("conversations"), "conversations 表不见了（Alembic 建的）"
    assert _column_names("messages"), "messages 表不见了（Alembic 建的）"


def test_schema_tables_exist():
    """会话域两张表必须由 Alembic 建好（业务代码不再建表 ⇒ 建表失败会在这里炸）。"""
    assert "id" in _column_names("conversations")
    assert "conversation_id" in _column_names("messages")


def test_ensure_conversation():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c1", title="测试对话")
    rows = conversation.get_db().execute(
        "SELECT id, title FROM conversations WHERE id=?", ("c1",)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][1] == "测试对话"


def test_ensure_conversation_default_title():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c2")
    row = conversation.get_db().execute(
        "SELECT title FROM conversations WHERE id=?", ("c2",)
    ).fetchone()
    assert row[0] == "新对话"


def test_ensure_conversation_with_user():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c3", title="T", user_id="u1")
    row = conversation.get_db().execute(
        "SELECT user_id FROM conversations WHERE id=?", ("c3",)
    ).fetchone()
    assert row[0] == "u1"


def test_save_message():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c4")
    conversation.save_message("c4", "m1", role="user", content="你好")
    rows = conversation.get_db().execute(
        "SELECT id, role, content FROM messages WHERE conversation_id=?", ("c4",)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][2] == "你好"


def test_save_message_idempotent_ignores():
    """INSERT OR IGNORE — second save with same id is a no-op (v1 stays)."""
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c5")
    conversation.save_message("c5", "m2", role="user", content="v1")
    conversation.save_message("c5", "m2", role="user", content="v2")
    rows = conversation.get_db().execute(
        "SELECT content FROM messages WHERE id=?", ("m2",)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "v1"


def test_load_messages_empty():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c6")
    msgs = conversation.load_messages("c6")
    assert msgs == []


def test_load_messages_limit():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c7")
    for i in range(5):
        conversation.save_message("c7", f"m{i}", role="user", content=f"msg {i}")
    msgs = conversation.load_messages("c7", limit=3)
    assert len(msgs) == 3


def test_load_messages_order():
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c8")
    conversation.save_message("c8", "m1", role="user", content="first")
    conversation.save_message("c8", "m2", role="assistant", content="second")
    msgs = conversation.load_messages("c8")
    assert len(msgs) == 2
    assert msgs[0]["content"] == "first"
    assert msgs[1]["content"] == "second"


def test_ensure_conversation_idempotent():
    """INSERT OR IGNORE — ensure_conversation 不会覆盖已存在的 title。"""
    from app.modules.conversation import router as conversation

    conversation.ensure_db()
    conversation.ensure_conversation("c9", title="测试")
    conversation.ensure_conversation("c9", title="新标题")
    row = conversation.get_db().execute(
        "SELECT title FROM conversations WHERE id=?", ("c9",)
    ).fetchone()
    assert row[0] == "测试"


def test_schema_has_user_id_column():
    """⭐ 切片 5.3: user_id 列由 **Alembic** 建（不再是"老库 ALTER TABLE 补列"）。

    ⚠️ 为什么这条守卫的形状变了: SQLite 时代"缺列 → 自动补齐"是业务代码的
      职责（PRAGMA table_info + ALTER TABLE）；PG 时代 schema 只有一份真相源
      ⇒ 业务代码**不许**再补列 ⇒ 这里改成断言"基线里确实有这一列"。
    """
    assert "user_id" in _column_names("conversations")


def test_schema_has_pending_interrupt_column():
    """pending_interrupt 列必须在（前端靠它避开挂起会话 ⇒ 缺列即 D-8 复发）。"""
    assert "pending_interrupt" in _column_names("conversations")
