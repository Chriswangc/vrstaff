"""
================================================================
测试: 质量闭环 M2-c —— 反馈持久化（`app/modules/feedback/router.py` + 迁移 0007）
对应 SPEC: specs/agent-quality-loop-spec.md §4.2 M2-c（决策 D14）
================================================================
守什么:
  · POST 落库并返回 `{"received": true, "id": <int>}`（旧契约 `received` 向后兼容）；
  · GET 列表（triage 入口）需要审计读权限，按赞/踩过滤、最新在前；
  · 非法 rating ⇒ 422；未登录 ⇒ 401；无权限 ⇒ 403；
  · 落库失败 ⇒ 503（「没存上」不能说成「收到了」）。
================================================================
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """最小子应用：auth（登录）+ admin（造用户）+ feedback。"""
    from app.modules.admin import router as admin_api
    from app.modules.auth import router as auth_api
    from app.modules.feedback import router as feedback_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    app.include_router(feedback_api.router)
    with TestClient(app) as c:
        yield c


def _token(uid: str, username: str, roles: list[str]) -> str:
    from app.auth.jwt_handler import issue_access_token

    return issue_access_token(uid, username, roles)


@pytest.fixture
def admin_headers(client):
    from app.modules.admin import router as admin_api

    initial_pwd = admin_api.seed_initial_admin()
    assert initial_pwd is not None
    r = client.post("/api/auth/login", json={"username": "admin", "password": initial_pwd})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _viewer_headers(client, admin_headers) -> dict:
    """一个**真实存在**但没有任何角色的用户：登录态合法，没有审计读权限。

    ⚠️ 不能直接签 JWT：`get_current_user` 会回表查用户，查不到 ⇒ 401 "User not found"。
    ⚠️ admin API 不收调用方给的密码，而是**生成**初始密码（响应里的 initial_password）。
    """
    created = client.post(
        "/api/admin/users",
        headers=admin_headers,
        json={
            "username": "fb_viewer",
            "role_ids": [],
            "team_id": None,
            "must_change_password": False,
        },
    )
    assert created.status_code in (200, 201), created.text
    initial = created.json()["initial_password"]
    login = client.post("/api/auth/login", json={"username": "fb_viewer", "password": initial})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_post_persists_and_lists_down_votes(client, admin_headers):
    r = client.post(
        "/api/feedback",
        headers=admin_headers,
        json={
            "message_id": "msg-1",
            "rating": "down",
            "comment": "把建议说成了已执行",
            "conversation_id": "conv-9",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["received"] is True
    assert isinstance(body["id"], int) and body["id"] > 0

    client.post(
        "/api/feedback",
        headers=admin_headers,
        json={"message_id": "msg-2", "rating": "up"},
    )

    down = client.get("/api/feedback", headers=admin_headers, params={"rating": "down"})
    assert down.status_code == 200, down.text
    page = down.json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["id"] == body["id"]
    assert item["message_id"] == "msg-1"
    assert item["conversation_id"] == "conv-9"
    assert item["comment"] == "把建议说成了已执行"
    assert item["rating"] == "down"

    everything = client.get("/api/feedback", headers=admin_headers).json()
    assert everything["total"] == 2
    ratings = [i["rating"] for i in everything["items"]]
    assert ratings == ["up", "down"], "最新的在前（第二条是 up）"


def test_invalid_rating_is_422(client, admin_headers):
    r = client.post(
        "/api/feedback", headers=admin_headers, json={"message_id": "m", "rating": "meh"}
    )
    assert r.status_code == 422
    assert client.get("/api/feedback", headers=admin_headers).json()["total"] == 0


def test_post_requires_login(client):
    r = client.post("/api/feedback", json={"message_id": "m", "rating": "up"})
    assert r.status_code in (401, 403)


def test_list_requires_audit_permission(client, admin_headers):
    viewer = _viewer_headers(client, admin_headers)
    # 登录态合法 ⇒ 能提交
    r = client.post("/api/feedback", headers=viewer, json={"message_id": "m", "rating": "down"})
    assert r.status_code == 200, r.text
    # 但没有审计读权限 ⇒ 看不到别人的反馈
    assert client.get("/api/feedback", headers=viewer).status_code == 403
    assert client.get("/api/feedback").status_code in (401, 403)


def test_list_rejects_unknown_rating_filter(client, admin_headers):
    assert (
        client.get("/api/feedback", headers=admin_headers, params={"rating": "x"}).status_code
        == 422
    )


def test_storage_failure_is_503_not_200(client, admin_headers, monkeypatch):
    from app.modules.feedback import router as feedback_api

    def boom(**kwargs):
        raise RuntimeError("库不可达")

    monkeypatch.setattr(feedback_api, "_insert", boom)
    r = client.post(
        "/api/feedback", headers=admin_headers, json={"message_id": "m", "rating": "down"}
    )
    assert r.status_code == 503, r.text
    assert client.get("/api/feedback", headers=admin_headers).json()["total"] == 0
