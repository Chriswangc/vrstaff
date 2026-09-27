"""api/conversation.py 单元测试 — DB helpers"""
import pytest


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    """Use tmp sqlite db for tests"""
    db_path = tmp_path / "conv.db"
    from app.api import conversation
    # 重置 module-level 连接管理
    conversation._conn_mgr.reset_for_tests()
    monkeypatch.setattr(conversation.settings, "SQLITE_PATH", str(db_path))
    return db_path


def test_ensure_db_idempotent(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_db()
    conn = conversation.get_db()
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {r[0] for r in cur.fetchall()}
    assert "conversations" in tables
    assert "messages" in tables


def test_ensure_conversation(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c1", title="测试对话")
    rows = conversation.get_db().execute(
        "SELECT id, title FROM conversations WHERE id=?", ("c1",)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][1] == "测试对话"


def test_ensure_conversation_default_title(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c2")
    row = conversation.get_db().execute(
        "SELECT title FROM conversations WHERE id=?", ("c2",)
    ).fetchone()
    assert row[0] == "新对话"


def test_ensure_conversation_with_user(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c3", title="T", user_id="u1")
    row = conversation.get_db().execute(
        "SELECT user_id FROM conversations WHERE id=?", ("c3",)
    ).fetchone()
    assert row[0] == "u1"


def test_save_message(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c4")
    conversation.save_message("c4", "m1", role="user", content="你好")
    rows = conversation.get_db().execute(
        "SELECT id, role, content FROM messages WHERE conversation_id=?", ("c4",)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][2] == "你好"


def test_save_message_idempotent_ignores(tmp_db):
    """INSERT OR IGNORE — second save with same id is a no-op (v1 stays)."""
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c5")
    conversation.save_message("c5", "m2", role="user", content="v1")
    conversation.save_message("c5", "m2", role="user", content="v2")
    rows = conversation.get_db().execute(
        "SELECT content FROM messages WHERE id=?", ("m2",)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "v1"


def test_load_messages_empty(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c6")
    msgs = conversation.load_messages("c6")
    assert msgs == []


def test_load_messages_limit(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c7")
    for i in range(5):
        conversation.save_message("c7", f"m{i}", role="user", content=f"msg {i}")
    msgs = conversation.load_messages("c7", limit=3)
    assert len(msgs) == 3


def test_load_messages_order(tmp_db):
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c8")
    conversation.save_message("c8", "m1", role="user", content="first")
    conversation.save_message("c8", "m2", role="assistant", content="second")
    msgs = conversation.load_messages("c8")
    assert len(msgs) == 2
    assert msgs[0]["content"] == "first"
    assert msgs[1]["content"] == "second"


def test_ensure_conversation_idempotent(tmp_db):
    """INSERT OR IGNORE — ensure_conversation 不会覆盖已存在的 title。"""
    from app.api import conversation
    conversation.ensure_db()
    conversation.ensure_conversation("c9", title="测试")
    conversation.ensure_conversation("c9", title="新标题")
    row = conversation.get_db().execute(
        "SELECT title FROM conversations WHERE id=?", ("c9",)
    ).fetchone()
    assert row[0] == "测试"


def test_init_db_creates_user_id_column(tmp_db):
    """Test ALTER TABLE migration path - manually create without user_id"""
    import sqlite3 as _sqlite3
    conn = _sqlite3.connect(str(tmp_db))
    conn.execute("""CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT,
        created_at TEXT,
        updated_at TEXT
    )""")
    conn.commit()
    conn.close()
    from app.api import conversation
    # reset + re-init via _reset_db_for_tests + ensure_db
    conversation._conn_mgr.reset_for_tests()
    conversation.ensure_db()
    cols = conversation.get_db().execute("PRAGMA table_info(conversations)").fetchall()
    col_names = [c[1] for c in cols]
    assert "user_id" in col_names
