"""
================================================================
测试: 会话列表接口的**按归属分组计数** (2026-10-30 批次 8-H)
================================================================
为什么要有这一组:

  侧栏分组标题写「我的会话 (N)」⇒ 用户读作**我名下有多少条会话**。
  而 8-H 实测发现: 前端那个 N 算的是「**已加载的那一页**」
  ⇒ 用户有 71 条时侧栏写 (50) ⇒ 显示与实际不符。

  ⭐ 而前端**没有任何办法**自己算对:
    · admin 的 `total` 是**全部可见行数**(含别人的), 不是"我的";
    · 普通用户的 `total` 只算 `user_id = ?` 的**严格**自己的,
      而产品口径是「**缺省即自己**」(无归属的也算自己的) ⇒ 两个口径不相等。
  ⇒ 只能让后端给**按归属分组的 total**。

这一组钉住那个口径 —— 它是前端能不能说真话的前提。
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
    """直接建用户行并返回 id (与 test_conversation_pagination.py 同款做法)."""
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
        # ⚠️ 必须同时写 user_roles 关联: 权限来自查库, 不看 JWT 里的 roles
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def _seed_conv(cid: str, title: str, user_id, updated_at: str) -> None:
    from app.api.conversation import ensure_conversation, get_db

    ensure_conversation(cid, title, user_id=user_id)
    conn = get_db()
    try:
        conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (updated_at, cid))
        conn.commit()
    finally:
        conn.close()


def _token(uid: str, username: str, roles: list[str]) -> str:
    from app.auth.jwt_handler import issue_access_token

    return issue_access_token(uid, username, roles)


def _list(client: TestClient, token: str, query: str = "") -> dict:
    r = client.get(f"/api/conversations{query}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    return r.json()


# ============================================================
# 1. admin 视角: mine = 自己的 + 无归属; others = 别人的
# ============================================================


def test_admin_counts_split_by_owner(conv_client, tmp_db_path):
    """admin: mine_count = 自己的 60 + 无归属 1 = 61; others_count = viewer 的 10."""
    admin_id = _seed_user("oc_admin", ["admin"])
    viewer_id = _seed_user("oc_viewer", ["viewer"])
    for i in range(60):
        _seed_conv(f"oc_a{i:03d}", f"admin会话{i}", admin_id, f"2026-01-{i % 28 + 1:02d}T00:00:00")
    for i in range(10):
        _seed_conv(f"oc_v{i:03d}", f"viewer会话{i}", viewer_id, f"2026-02-{i + 1:02d}T00:00:00")
    _seed_conv("oc_orphan", "无归属会话", None, "2026-03-01T00:00:00")

    token = _token(admin_id, "oc_admin", ["admin"])
    body = _list(conv_client, token)

    assert body["mine_count"] == 61, "缺省即自己 ⇒ 无归属的那条也算 mine"
    assert body["others_count"] == 10, "别人的 10 条"
    assert body["total"] == 71, "total 语义不变(全部可见行数)"
    assert body["mine_count"] + body["others_count"] == body["total"]


def test_admin_counts_ignore_pagination(conv_client, tmp_db_path):
    """⭐ 计数**不受分页限制** —— 这是它能当"总数"用的前提."""
    admin_id = _seed_user("oc_admin2", ["admin"])
    for i in range(60):
        _seed_conv(f"oc2_{i:03d}", f"会话{i}", admin_id, f"2026-01-{i % 28 + 1:02d}T00:00:00")

    token = _token(admin_id, "oc_admin2", ["admin"])
    body = _list(conv_client, token, "?limit=1&offset=0")

    assert len(body["conversations"]) == 1, "只返回 1 行"
    assert body["mine_count"] == 60, "但计数必须是全量的 60, 不是 1"


# ============================================================
# 2. 普通用户: mine = 自己的; others = 0
# ============================================================


def test_normal_user_counts_only_own(conv_client, tmp_db_path):
    """普通用户: mine_count = 自己的 10 条, others_count = 0."""
    viewer_id = _seed_user("oc_viewer2", ["viewer"])
    other_id = _seed_user("oc_other", ["viewer"])
    for i in range(10):
        _seed_conv(f"oc3_v{i:02d}", f"我的会话{i}", viewer_id, f"2026-04-{i + 1:02d}T00:00:00")
    for i in range(5):
        _seed_conv(f"oc3_o{i:02d}", f"别人的会话{i}", other_id, f"2026-05-{i + 1:02d}T00:00:00")

    token = _token(viewer_id, "oc_viewer2", ["viewer"])
    body = _list(conv_client, token)

    assert body["mine_count"] == 10
    assert body["others_count"] == 0, "普通用户看不到别人的 ⇒ others 恒为 0"
    assert body["total"] == 10


def test_normal_user_others_count_never_negative(conv_client, tmp_db_path):
    """⭐⭐ 无归属会话对普通用户**不可见**(列表过滤 user_id = ?)。

    ⇒ 普通用户的 total 不含无归属行, 而 mine_count 的口径是"缺省即自己" ——
    若 mine_count 把不可见的无归属行也算进去, 界面就会写
    「我的会话 (11)」而用户永远看不到第 11 条。
    ⇒ mine_count 必须与**可见范围**复合 ⇒ 对普通用户 = 自己的条数。
    """
    viewer_id = _seed_user("oc_viewer3", ["viewer"])
    for i in range(3):
        _seed_conv(f"oc4_v{i}", f"我的会话{i}", viewer_id, f"2026-06-{i + 1:02d}T00:00:00")
    _seed_conv("oc4_orphan", "无归属会话", None, "2026-07-01T00:00:00")

    token = _token(viewer_id, "oc_viewer3", ["viewer"])
    body = _list(conv_client, token)

    assert body["mine_count"] == 3, "不可见的无归属会话不能算进 mine_count"
    assert body["others_count"] == 0
    assert body["others_count"] >= 0, "others_count 绝不能是负数"
    assert body["mine_count"] + body["others_count"] == body["total"]


def test_admin_with_no_others_has_zero_others_count(conv_client, tmp_db_path):
    """admin 但库里只有自己的会话 ⇒ others_count = 0 (不是负数, 也不是 total)."""
    admin_id = _seed_user("oc_admin3", ["admin"])
    for i in range(4):
        _seed_conv(f"oc5_{i}", f"会话{i}", admin_id, f"2026-08-{i + 1:02d}T00:00:00")

    token = _token(admin_id, "oc_admin3", ["admin"])
    body = _list(conv_client, token)

    assert body["mine_count"] == 4
    assert body["others_count"] == 0
    assert body["total"] == 4


def test_empty_list_counts_are_zero(conv_client, tmp_db_path):
    """空库: 计数必须是 0 而不是 None/负数 (前端会直接把它显示在标题上)."""
    admin_id = _seed_user("oc_admin4", ["admin"])
    token = _token(admin_id, "oc_admin4", ["admin"])
    body = _list(conv_client, token)

    assert body["conversations"] == []
    assert body["mine_count"] == 0
    assert body["others_count"] == 0
    assert body["total"] == 0


def test_counts_are_independent_of_limit_clamp(conv_client, tmp_db_path):
    """limit 被钳到 200 时, 计数仍然是全量的 (钳制只影响返回多少行)."""
    admin_id = _seed_user("oc_admin5", ["admin"])
    for i in range(250):
        _seed_conv(f"oc6_{i:03d}", f"会话{i}", admin_id, f"2026-09-{(i % 28) + 1:02d}T00:00:00")

    token = _token(admin_id, "oc_admin5", ["admin"])
    body = _list(conv_client, token, "?limit=99999&offset=0")

    assert len(body["conversations"]) == 200, "limit 上限钳制仍然生效"
    assert body["mine_count"] == 250, "但计数是全量的 250"
