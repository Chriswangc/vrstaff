"""
================================================================
测试: 会话列表分页 + 归属人 + 孤儿清理
================================================================
对应 2026-09-29 的两个问题:
  1. 列表无分页 — 生产库被测试数据堆到 478 条, admin 每次拉全量
  2. 455 条孤儿会话(user_id 不在 users 表)混在列表里, 用户误以为
     "看到了别人的对话"
================================================================
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def conv_client(tmp_db_path):
    """最小 FastAPI 子应用, 仅挂 conversation 路由."""
    from app.api import conversation as conversation_api

    conversation_api._db_initialized = False
    conversation_api._conn_mgr.reset_for_tests()

    app = FastAPI()
    app.include_router(conversation_api.router)
    with TestClient(app) as client:
        yield client


def _seed_user(username: str, roles: list[str]) -> str:
    """直接建用户行并返回 id。

    ⚠️ 不走 admin.create_user: 它是 FastAPI 路由处理器(req: CreateUserRequest),
    参数签名与内部 helper 不同, 直接调会 TypeError。
    这里按 admin._ensure_tables 建好的表结构直接 INSERT —— 与
    test_api_auth_integration.py 的做法一致。
    """
    import uuid

    from app.api import admin as admin_api

    admin_api._ensure_tables()
    uid = f"user_{uuid.uuid4().hex[:12]}"
    conn = admin_api._conn()
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "status, team_id, created_at, updated_at) "
            "VALUES (?, ?, ?, 0, 'active', ?, ?, ?)",
            (uid, username, "x", "team_default", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
        )
        # ⚠️ 必须同时写 user_roles 关联: deps.get_current_user 的权限来自
        #   get_user_roles(user_id) 查库, **不看 JWT 里的 roles** ——
        #   只建 users 行的话 short_roles=[] → 无任何权限 →
        #   admin 也拿不到 user:read:any, 列表返回空 (本文件曾踩)。
        #
        #   ⚠️ 这里存**短名**("admin"/"viewer")而不是 role_admin: deps 的
        #   _ROLE_ID_TO_SHORT 只把 role_admin 映射成 admin, 传入 "admin"
        #   会原样透传 —— 两种都能得到正确短名, 短名更直观。
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def _seed_conv(cid: str, title: str, user_id: str, updated_at: str) -> None:
    from app.api.conversation import ensure_conversation, get_db

    ensure_conversation(cid, title, user_id=user_id)
    conn = get_db()
    try:
        conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (updated_at, cid))
        conn.commit()
    finally:
        conn.close()


# ============================================================
# 1. 分页
# ============================================================

def test_list_returns_default_limit_50(conv_client, tmp_db_path):
    """默认 limit=50"""
    admin_id = _seed_user("pg_admin", ["admin"])
    for i in range(60):
        _seed_conv(f"pg_{i:03d}", f"会话{i}", admin_id, f"2026-01-{i%28+1:02d}T00:00:00")

    from app.auth.jwt_handler import issue_access_token
    token = issue_access_token(admin_id, "pg_admin", ["admin"])
    r = conv_client.get("/api/conversations", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert len(r.json()["conversations"]) == 50
    assert r.json()["total"] == 60


def test_list_offset_returns_next_page(conv_client, tmp_db_path):
    admin_id = _seed_user("pg_admin2", ["admin"])
    for i in range(60):
        _seed_conv(f"pg2_{i:03d}", f"会话{i}", admin_id, f"2026-01-{i%28+1:02d}T00:00:00")

    from app.auth.jwt_handler import issue_access_token
    token = issue_access_token(admin_id, "pg_admin2", ["admin"])

    p1 = conv_client.get("/api/conversations?limit=50&offset=0",
                         headers={"Authorization": f"Bearer {token}"}).json()
    p2 = conv_client.get("/api/conversations?limit=50&offset=50",
                         headers={"Authorization": f"Bearer {token}"}).json()

    ids1 = {c["id"] for c in p1["conversations"]}
    ids2 = {c["id"] for c in p2["conversations"]}
    assert len(p2["conversations"]) == 10
    assert not (ids1 & ids2), "两页不应有重复"
    assert p1["total"] == p2["total"] == 60


def test_limit_clamped_to_200(conv_client, tmp_db_path):
    """limit 超上限被夹到 200, 防止 limit=99999 拖库"""
    admin_id = _seed_user("pg_admin3", ["admin"])
    for i in range(5):
        _seed_conv(f"pg3_{i}", f"c{i}", admin_id, f"2026-02-{i+1:02d}T00:00:00")

    import inspect

    from app.api import conversation as conv_mod
    src = inspect.getsource(conv_mod.list_conversations)
    assert "min(int(limit), 200)" in src, "limit 必须有上限钳制"


def test_offset_beyond_end_returns_empty(conv_client, tmp_db_path):
    admin_id = _seed_user("pg_admin4", ["admin"])
    _seed_conv("pg4_a", "a", admin_id, "2026-03-01T00:00:00")

    from app.auth.jwt_handler import issue_access_token
    token = issue_access_token(admin_id, "pg_admin4", ["admin"])
    r = conv_client.get("/api/conversations?offset=9999",
                        headers={"Authorization": f"Bearer {token}"})
    assert r.json()["conversations"] == []
    assert r.json()["total"] == 1


# ============================================================
# 2. 归属人 (分区展示的前提)
# ============================================================

def test_list_includes_owner_id_and_name(conv_client, tmp_db_path):
    admin_id = _seed_user("pg_admin5", ["admin"])
    _seed_conv("pg5_a", "我的会话", admin_id, "2026-04-01T00:00:00")

    from app.auth.jwt_handler import issue_access_token
    token = issue_access_token(admin_id, "pg_admin5", ["admin"])
    c = conv_client.get("/api/conversations",
                        headers={"Authorization": f"Bearer {token}"}).json()["conversations"][0]

    assert c["owner_id"] == admin_id
    assert c["owner_name"] == "pg_admin5", "前端要靠 owner_name 显示归属人"


def test_orphan_conversation_visible_with_placeholder(conv_client, tmp_db_path):
    """⭐ LEFT JOIN 而非 INNER JOIN: 孤儿会话不能从列表静默消失。

    INNER JOIN 会让它们消失 → 用户以为对话丢了。必须可见且归属明确。"""
    admin_id = _seed_user("pg_admin6", ["admin"])
    _seed_conv("pg6_orphan", "孤儿会话", "user_does_not_exist", "2026-05-01T00:00:00")

    from app.auth.jwt_handler import issue_access_token
    token = issue_access_token(admin_id, "pg_admin6", ["admin"])
    items = conv_client.get("/api/conversations",
                            headers={"Authorization": f"Bearer {token}"}).json()["conversations"]

    ids = {c["id"] for c in items}
    assert "pg6_orphan" in ids, "孤儿会话从列表消失了 —— 用户会以为对话丢了"
    orphan = next(c for c in items if c["id"] == "pg6_orphan")
    assert orphan["owner_name"] == "(已删除用户)"


# ============================================================
# 3. 权限隔离 (分页不能破坏原有隔离)
# ============================================================

def test_pagination_preserves_user_isolation(conv_client, tmp_db_path):
    """普通用户的 total 也必须只算自己的 —— 否则显示"总数 60"却只翻得到 3 条"""
    admin_id = _seed_user("pg_admin7", ["admin"])
    viewer_id = _seed_user("pg_viewer", ["viewer"])
    for i in range(10):
        _seed_conv(f"pg7_admin_{i}", f"admin会话{i}", admin_id, f"2026-06-{i+1:02d}T00:00:00")
    for i in range(3):
        _seed_conv(f"pg7_view_{i}", f"viewer会话{i}", viewer_id, f"2026-07-{i+1:02d}T00:00:00")

    from app.auth.jwt_handler import issue_access_token
    vtoken = issue_access_token(viewer_id, "pg_viewer", ["viewer"])
    r = conv_client.get("/api/conversations", headers={"Authorization": f"Bearer {vtoken}"}).json()

    assert r["total"] == 3, f"viewer 的 total 应为 3, 实际 {r['total']}"
    assert all(c["owner_id"] == viewer_id for c in r["conversations"])


# ============================================================
# 4. 孤儿清理
# ============================================================

def test_count_orphan_conversations(conv_client, tmp_db_path):
    admin_id = _seed_user("pg_admin8", ["admin"])
    _seed_conv("pg8_real", "正常", admin_id, "2026-08-01T00:00:00")
    _seed_conv("pg8_orphan", "孤儿", "ghost_user", "2026-08-02T00:00:00")

    from app.api.conversation import count_orphan_conversations
    assert count_orphan_conversations() == 1


def test_purge_dry_run_deletes_nothing(conv_client, tmp_db_path):
    """dry_run 必须只统计不删 —— 清理不可逆, 要先看清楚"""
    admin_id = _seed_user("pg_admin9", ["admin"])
    _seed_conv("pg9_real", "正常", admin_id, "2026-09-01T00:00:00")
    _seed_conv("pg9_orphan", "孤儿", "ghost_user", "2026-09-02T00:00:00")

    from app.api.conversation import count_orphan_conversations, purge_orphan_conversations
    result = purge_orphan_conversations(dry_run=True)
    assert result["conversations"] == 1
    assert result["dry_run"] is True
    assert count_orphan_conversations() == 1, "dry_run 不该删除任何东西"


def test_purge_removes_orphan_and_its_messages(conv_client, tmp_db_path):
    """⭐ 删除会话时消息必须一并清除。

    不能依赖 ON DELETE CASCADE —— 它要求连接开 PRAGMA foreign_keys,
    而 admin.py 的 _conn() 没开; 一旦走那条路径, 级联静默失效,
    messages 表自己又没有外键, 孤儿消息就永远留在库里没人发现。"""
    admin_id = _seed_user("pg_admin10", ["admin"])
    _seed_conv("pg10_real", "正常", admin_id, "2026-10-01T00:00:00")
    _seed_conv("pg10_orphan", "孤儿", "ghost_user", "2026-10-02T00:00:00")

    from app.api.conversation import get_db, purge_orphan_conversations, save_message
    save_message("pg10_real", "pg10_m1", "user", "保留消息")
    save_message("pg10_orphan", "pg10_m2", "user", "孤儿消息")

    result = purge_orphan_conversations()
    assert result["conversations"] == 1
    assert result["messages"] == 1

    conn = get_db()
    try:
        left_msgs = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation_id=?", ("pg10_orphan",)
        ).fetchone()[0]
        real_msgs = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation_id=?", ("pg10_real",)
        ).fetchone()[0]
    finally:
        conn.close()

    assert left_msgs == 0, "孤儿消息残留 —— 级联不可靠, 必须显式删"
    assert real_msgs == 1, "正常会话的消息被误删了"


def test_purge_keeps_real_conversations(conv_client, tmp_db_path):
    admin_id = _seed_user("pg_admin11", ["admin"])
    _seed_conv("pg11_keep", "要保留", admin_id, "2026-11-01T00:00:00")

    from app.api.conversation import count_orphan_conversations, purge_orphan_conversations
    purge_orphan_conversations()

    from app.api.conversation import get_db
    conn = get_db()
    try:
        n = conn.execute("SELECT COUNT(*) FROM conversations WHERE id=?", ("pg11_keep",)).fetchone()[0]
    finally:
        conn.close()
    assert n == 1
    assert count_orphan_conversations() == 0
