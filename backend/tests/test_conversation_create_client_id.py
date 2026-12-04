"""
================================================================
测试: 会话创建接口接受**客户端指定的 id**
================================================================
对应 2026-10-29 浏览器级回归抓到的真实缺陷:

  前端的「新建会话」是**本地草稿** —— 它自己生成 id, 而后端要等第一条
  消息走完才 ensure 出这一行。于是:
    新建会话 → 改个名字 → 刷新 ⇒ **名字和会话一起没了**
  根因: 改名走 PUT /api/conversations/{id}/title, 而那一行此刻根本不存在
  (404), 且前端的 rename() 吞掉异常 ⇒ 静默失败, 界面看起来是成功的。

  ⇒ 修法: 创建接口允许带 id, 前端在改名时先把草稿建出来。
  ⚠️ 但 id 是客户端给的 —— **归属校验必须有**: 绝不能让一个用户顶掉
     别人的会话。

本文件守的契约:
  1. 带 id 创建 → 建出来的就是那个 id (前端本地 id 成了真 id)
  2. 同一 id 重复创建 → 幂等(更新标题), 不报冲突
  3. ⭐ id 已被**别人**占用 → 409, 绝不顶掉别人的会话
  4. 不带 id → 行为不变(服务端生成)
  5. 非法 id 形状 → 400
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
    """建用户行并返回 id (与 test_conversation_pagination.py 同款做法)."""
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
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def _token(user_id: str, username: str, roles: list[str]) -> str:
    from app.auth.jwt_handler import issue_access_token

    return issue_access_token(user_id, username, roles)


def _conv_row(cid: str):
    from app.api.conversation import get_db

    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, title, user_id FROM conversations WHERE id = ?", (cid,)
        ).fetchone()
    finally:
        conn.close()


# ============================================================
# 1. 客户端指定 id
# ============================================================

def test_create_with_client_id_uses_that_id(conv_client, tmp_db_path):
    """⭐ 前端本地生成的 id 必须原样成为后端的 id —— 否则草稿与真会话对不上."""
    uid = _seed_user("cc_owner", ["admin"])
    token = _token(uid, "cc_owner", ["admin"])

    r = conv_client.post(
        "/api/conversations",
        json={"title": "差旅报销口径", "id": "conv_local_abc123"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"] == "conv_local_abc123"

    row = _conv_row("conv_local_abc123")
    assert row is not None, "带 id 创建后库里没有这一行"
    assert row["title"] == "差旅报销口径"
    assert row["user_id"] == uid


def test_create_without_id_behaves_as_before(conv_client, tmp_db_path):
    """不带 id → 仍然由服务端生成 (老行为不许被改坏)."""
    uid = _seed_user("cc_plain", ["admin"])
    token = _token(uid, "cc_plain", ["admin"])

    r = conv_client.post(
        "/api/conversations",
        json={"title": "普通会话"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"].startswith("conv_")
    assert r.json()["id"] != "conv_local_abc123"


def test_create_same_id_twice_is_idempotent(conv_client, tmp_db_path):
    """⭐ 同一个 id 再建一次 → 幂等(更新标题), 不该报冲突."""
    uid = _seed_user("cc_twice", ["admin"])
    token = _token(uid, "cc_twice", ["admin"])

    first = conv_client.post(
        "/api/conversations",
        json={"title": "第一版", "id": "conv_same_id_1"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert first.status_code == 200

    second = conv_client.post(
        "/api/conversations",
        json={"title": "改过的名字", "id": "conv_same_id_1"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert second.status_code == 200, second.text
    assert second.json()["id"] == "conv_same_id_1"
    assert _conv_row("conv_same_id_1")["title"] == "改过的名字"


# ============================================================
# 2. 归属校验 (id 是客户端给的 ⇒ 必须防顶号)
# ============================================================

def test_client_id_owned_by_other_user_is_rejected(conv_client, tmp_db_path):
    """⭐⭐ id 已被**别人**占用 → 409, 绝不能顶掉别人的会话.

    这是"允许客户端指定 id"必须配套的安全门: 否则任何人都能改写
    别人的会话标题(甚至把会话内容换成自己的)。
    """
    owner = _seed_user("cc_owner2", ["admin"])
    other = _seed_user("cc_other", ["viewer"])

    owner_token = _token(owner, "cc_owner2", ["admin"])
    other_token = _token(other, "cc_other", ["viewer"])

    made = conv_client.post(
        "/api/conversations",
        json={"title": "别人的会话", "id": "conv_taken_1"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert made.status_code == 200, made.text

    # 另一个人拿同一个 id 来"创建"
    r = conv_client.post(
        "/api/conversations",
        json={"title": "我要顶掉它", "id": "conv_taken_1"},
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert r.status_code == 409, f"顶号被放行了: {r.status_code} {r.text}"

    # 原会话的标题不能被改
    assert _conv_row("conv_taken_1")["title"] == "别人的会话"


def test_invalid_client_id_shape_is_rejected(conv_client, tmp_db_path):
    """⭐ id 会进 URL 路径与日志 ⇒ 形状必须收窄."""
    uid = _seed_user("cc_bad", ["admin"])
    token = _token(uid, "cc_bad", ["admin"])

    for bad in ["conv with space", "conv/../etc", "x" * 200, "会话名"]:
        r = conv_client.post(
            "/api/conversations",
            json={"title": "t", "id": bad},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 400, f"id={bad!r} 被放行了: {r.status_code} {r.text}"
