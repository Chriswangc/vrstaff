"""
================================================================
测试: 会话置顶（持久化 + 排序 + 归属/权限）
================================================================
需求（2026-12-15）:
  · 置顶的会话排在列表最前，可以取消置顶
  · 置顶状态要持久化（刷新页面后仍然保留）

实现口径:
  · 落库列 conversations.pinned（Alembic 0003），不另开表
  · 列表排序 pinned DESC, updated_at DESC（置顶优先，同档最近更新在前）
  · PUT /api/conversations/{id}/pin  body {"pinned": true|false}
  · 归属判据与改名一致：owner 或持有 user:manage 者可操作，否则 404 隔离
  · 置顶/取消置顶**不动 updated_at**（否则取消置顶后位置永久漂到最前）

⚠️ 与其它会话域测试同款: 直连进程专属 PG 库（tests/_conv_pg.py）,
   不写生产库、不依赖同批其它用例的残留数据。
================================================================
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


from tests._conv_pg import _isolate_conv_pg, conv_pg_dsn  # noqa: F401
from tests._conv_pg import seed_conv as _seed_conv
from tests._conv_pg import seed_user as _seed_user


@pytest.fixture
def conv_client():
    """最小 FastAPI 子应用, 仅挂 conversation 路由."""
    from app.modules.conversation import router as conversation_api

    conversation_api._db_initialized = False
    conversation_api._conn_mgr.reset_for_tests()

    app = FastAPI()
    app.include_router(conversation_api.router)
    with TestClient(app) as client:
        yield client


def _token(user_id: str, username: str, roles: list[str]) -> str:
    from app.auth.jwt_handler import issue_access_token

    return issue_access_token(user_id, username, roles)


def _list(client, token: str, query: str = "") -> dict:
    r = client.get(
        f"/api/conversations{query}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _conv_row(cid: str):
    from app.modules.conversation.router import get_db

    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, title, user_id, updated_at, pinned FROM conversations WHERE id = ?",
            (cid,),
        ).fetchone()
    finally:
        conn.close()


def _pin(client, token: str, cid: str, pinned: bool):
    return client.put(
        f"/api/conversations/{cid}/pin",
        json={"pinned": pinned},
        headers={"Authorization": f"Bearer {token}"},
    )


def test_schema_has_pinned_column(conv_client):
    """pinned 列必须由 Alembic 迁移建出来（缺列 ⇒ 置顶刷新即丢）。"""
    from app.modules.conversation.router import get_db

    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'conversations'"
        ).fetchall()
    finally:
        conn.close()
    cols = {r[0] for r in rows}
    assert "pinned" in cols


def test_list_includes_pinned_flag_default_false(conv_client):
    uid = _seed_user("pin_default", ["admin"])
    token = _token(uid, "pin_default", ["admin"])
    _seed_conv("pin_a", "普通会话", uid, "2026-01-01T00:00:00")

    body = _list(conv_client, token)
    row = body["conversations"][0]
    assert row["pinned"] is False


def test_pin_persists_and_sorts_first_even_if_older(conv_client):
    """⭐ 置顶会话排最前（哪怕它更旧）且落库 —— 刷新后仍保留。"""
    uid = _seed_user("pin_sort", ["admin"])
    token = _token(uid, "pin_sort", ["admin"])
    _seed_conv("pin_a", "旧但置顶", uid, "2026-01-01T00:00:00")
    _seed_conv("pin_b", "新未置顶", uid, "2026-01-02T00:00:00")

    r = _pin(conv_client, token, "pin_a", True)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "id": "pin_a", "pinned": True}
    assert _conv_row("pin_a")["pinned"] is True

    body = _list(conv_client, token)
    assert [c["id"] for c in body["conversations"]] == ["pin_a", "pin_b"]
    assert body["conversations"][0]["pinned"] is True
    assert body["conversations"][1]["pinned"] is False

    # 详情接口也带出置顶态
    detail = conv_client.get(
        "/api/conversations/pin_a",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["pinned"] is True


def test_unpin_restores_updated_at_order(conv_client):
    """⭐ 取消置顶 ⇒ 按 updated_at DESC 回到原顺序（不是排在最前）。"""
    uid = _seed_user("pin_unpin", ["admin"])
    token = _token(uid, "pin_unpin", ["admin"])
    _seed_conv("pin_a", "旧会话", uid, "2026-01-01T00:00:00", pinned=True)
    _seed_conv("pin_b", "新会话", uid, "2026-01-02T00:00:00")

    before = _list(conv_client, token)
    assert [c["id"] for c in before["conversations"]] == ["pin_a", "pin_b"]

    r = _pin(conv_client, token, "pin_a", False)
    assert r.status_code == 200, r.text
    assert r.json()["pinned"] is False
    assert _conv_row("pin_a")["pinned"] is False

    after = _list(conv_client, token)
    assert [c["id"] for c in after["conversations"]] == ["pin_b", "pin_a"]


def test_pin_does_not_change_updated_at(conv_client):
    """置顶只改排序优先级，不改 updated_at（否则取消置顶后位置永久漂移）。"""
    uid = _seed_user("pin_ts", ["admin"])
    token = _token(uid, "pin_ts", ["admin"])
    _seed_conv("pin_a", "会话", uid, "2026-01-01T00:00:00")
    before = _conv_row("pin_a")["updated_at"]

    assert _pin(conv_client, token, "pin_a", True).status_code == 200
    after = _conv_row("pin_a")["updated_at"]
    assert after == before, "置顶不该改 updated_at"

    assert _pin(conv_client, token, "pin_a", False).status_code == 200
    assert _conv_row("pin_a")["updated_at"] == before


def test_pinned_conversation_outside_first_page_still_first(conv_client):
    """⭐ 置顶会话即便很旧也必须在第一页最前（分页 + 排序共同作用）。"""
    uid = _seed_user("pin_page", ["admin"])
    token = _token(uid, "pin_page", ["admin"])
    _seed_conv("pin_old", "被置顶的旧会话", uid, "2025-01-01T00:00:00", pinned=True)
    for i in range(55):
        _seed_conv(
            f"pin_fill_{i:02d}",
            f"新会话{i}",
            uid,
            f"2026-02-{i % 28 + 1:02d}T00:00:{i:02d}",
        )

    body = _list(conv_client, token, "?limit=50&offset=0")
    ids = [c["id"] for c in body["conversations"]]
    assert len(ids) == 50
    assert ids[0] == "pin_old", f"置顶的旧会话没排到第一页最前: {ids[:3]}"
    assert body["conversations"][0]["pinned"] is True


def test_pin_other_users_conversation_is_404(conv_client):
    """非 owner 且无 user:manage ⇒ 404 隔离（不能置顶/干扰别人的会话）。"""
    owner_id = _seed_user("pin_owner", ["viewer"])
    other_id = _seed_user("pin_other", ["viewer"])
    owner_token = _token(owner_id, "pin_owner", ["viewer"])
    other_token = _token(other_id, "pin_other", ["viewer"])
    _seed_conv("pin_mine", "我的会话", owner_id, "2026-01-01T00:00:00")

    r = _pin(conv_client, other_token, "pin_mine", True)
    assert r.status_code == 404, r.text
    assert _conv_row("pin_mine")["pinned"] is False

    # 正向对照: owner 自己能置顶
    ok = _pin(conv_client, owner_token, "pin_mine", True)
    assert ok.status_code == 200, ok.text
    assert _conv_row("pin_mine")["pinned"] is True


def test_admin_with_manage_permission_can_pin_others(conv_client):
    """持有 user:manage 的管理者可以置顶他人会话（与改名同口径）。"""
    owner_id = _seed_user("pin_owner2", ["viewer"])
    admin_id = _seed_user("pin_admin", ["admin"])
    admin_token = _token(admin_id, "pin_admin", ["admin"])
    _seed_conv("pin_other_conv", "他人会话", owner_id, "2026-01-01T00:00:00")

    r = _pin(conv_client, admin_token, "pin_other_conv", True)
    assert r.status_code == 200, r.text
    assert _conv_row("pin_other_conv")["pinned"] is True


def test_pin_nonexistent_conversation_is_404(conv_client):
    uid = _seed_user("pin_missing", ["admin"])
    token = _token(uid, "pin_missing", ["admin"])
    r = _pin(conv_client, token, "no_such_conv", True)
    assert r.status_code == 404
