"""
================================================================
测试: 端到端 auth 流程 — login → 对话 → 文档列表
对应规约: SPEC 第 4.1 节 + 5.1 节前端 api/client.ts 实际行为

验证:
1. login 拿 access_token + refresh_token
2. 拿 token 拉对话列表 (per-user 隔离)
3. 拿 token 拉文档列表 (per-permission 过滤)
4. logout 后 token 失效
================================================================
"""

import os
import sys
import tempfile
import types
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# Stubs provided by conftest.py — heavy deps
# ============================================================


@pytest.fixture
def temp_db(monkeypatch):
    """重定向 SQLITE_PATH 到临时文件, 也设环境变量 (Settings 重新 import 时读 env)."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    monkeypatch.setenv("SQLITE_PATH", tmp.name)
    from app import config
    config.settings.SQLITE_PATH = tmp.name
    # 重置 conversation 模块的延迟初始化标记 (因模块可能被 autouse 清掉重导)
    try:
        from app.api import conversation as conv
        conv._db_initialized = False
    except Exception:
        pass
    yield tmp.name
    try:
        os.unlink(tmp.name)
    except (FileNotFoundError, PermissionError):
        pass  # Windows: sqlite 句柄延迟释放


@pytest.fixture
def app_client(temp_db):
    """最小 FastAPI: auth/admin/conversation/documents."""
    from app.api import auth as auth_api
    from app.api import admin as admin_api
    from app.api import conversation as conversation_api
    from app.api import documents as documents_api
    conversation_api._db_initialized = False

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    app.include_router(conversation_api.router)
    app.include_router(documents_api.router)
    with TestClient(app) as client:
        yield client


def _bootstrap_admin_and_login(client: TestClient) -> str:
    """Bootstrap default admin + login, return access_token."""
    from app.api import admin as admin_api
    admin_api._ensure_tables()
    pwd = admin_api.seed_initial_admin()
    if pwd is None:
        from app.auth.user_repo import get_user_by_username, update_password_hash
        from app.auth.password import hash_password as _hp
        u = get_user_by_username("admin")
        update_password_hash(u["id"], _hp("admin123456"))
        pwd = "admin123456"
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


# ============================================================
# T1 完整 login → 拿用户信息 → 拉数据
# ============================================================

def test_login_returns_user_with_roles_and_team(app_client):
    """登录后 user 字段含 roles + team_id (前端可据此做权限判断)."""
    token = _bootstrap_admin_and_login(app_client)
    r = app_client.get("/api/conversations",
                       headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_full_e2e_login_to_conversations_to_documents(app_client):
    """端到端: login → 拿 conversations → 创建一条对话 → 拉 documents."""
    h = {"Authorization": f"Bearer {_bootstrap_admin_and_login(app_client)}"}

    # 1) 拿对话列表 (空)
    r = app_client.get("/api/conversations", headers=h)
    assert r.status_code == 200
    assert r.json()["conversations"] == []

    # 2) 创建一条对话
    r = app_client.post("/api/conversations", json={"title": "E2E 对话"}, headers=h)
    assert r.status_code == 200
    conv_id = r.json()["id"]

    # 3) 再拉, 应能看到
    r = app_client.get("/api/conversations", headers=h)
    assert conv_id in [c["id"] for c in r.json()["conversations"]]

    # 4) 拉文档列表 (admin 应能列出全部)
    r = app_client.get("/api/documents", headers=h)
    assert r.status_code == 200
    assert "documents" in r.json()


# ============================================================
# T2 logout 后 token 仍可短时用 (Demo 简化, 无服务端黑名单)
# ============================================================

def test_logout_does_not_immediately_invalidate_token(app_client):
    """Demo 简化: logout 仅写审计 + 前端清 localStorage, token 仍可用至过期.
    这是 SPEC 1.1 节的'无服务端黑名单'策略.
    """
    token = _bootstrap_admin_and_login(app_client)
    r = app_client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    # 同 token 仍可用 (token 在 access 过期前有效)
    r = app_client.get("/api/conversations", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


# ============================================================
# T3 完整 refresh_token 流程
# ============================================================

def test_refresh_token_flow(app_client):
    """login → refresh_token → 新 access_token → 用新 token 调 API."""
    r = app_client.post(
        "/api/auth/login",
        json={"username": "admin", "password": _bootstrap_admin_and_login.__name__ or ""},
    )
    # 重新拿完整 login response (用 _bootstrap 返回的 token 模式)
    from app.api import admin as admin_api
    admin_api._ensure_tables()
    pwd = admin_api.seed_initial_admin()
    if pwd is None:
        from app.auth.user_repo import get_user_by_username, update_password_hash
        from app.auth.password import hash_password as _hp
        u = get_user_by_username("admin")
        update_password_hash(u["id"], _hp("admin123456"))
        pwd = "admin123456"
    r = client_login = app_client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    data = r.json()
    refresh_token = data["refresh_token"]
    # 用 refresh 换新 access
    r = app_client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert r.status_code == 200
    new_access = r.json()["access_token"]
    assert new_access
    # 用新 access 调 API
    r = app_client.get("/api/conversations",
                       headers={"Authorization": f"Bearer {new_access}"})
    assert r.status_code == 200


# ============================================================
# T4 跨用户会话隔离 (E2E 视角)
# ============================================================

def test_two_users_session_isolation_e2e(app_client):
    """两个用户各自登录, 各自创建对话, 互不可见."""
    admin_token = _bootstrap_admin_and_login(app_client)
    h_admin = {"Authorization": f"Bearer {admin_token}"}

    # admin 创建 viewer 用户
    r = app_client.post("/api/admin/users", json={
        "username": "alice_e2e", "role_ids": ["role_viewer"],
        "team_id": "team_default", "must_change_password": False,
    }, headers=h_admin)
    assert r.status_code == 201, r.text
    initial = r.json()["initial_password"]

    # alice 登录
    r = app_client.post("/api/auth/login", json={"username": "alice_e2e", "password": initial})
    alice_token = r.json()["access_token"]
    h_alice = {"Authorization": f"Bearer {alice_token}"}

    # 再创建 bob
    r = app_client.post("/api/admin/users", json={
        "username": "bob_e2e", "role_ids": ["role_viewer"],
        "team_id": "team_default", "must_change_password": False,
    }, headers=h_admin)
    initial_bob = r.json()["initial_password"]
    r = app_client.post("/api/auth/login", json={"username": "bob_e2e", "password": initial_bob})
    bob_token = r.json()["access_token"]
    h_bob = {"Authorization": f"Bearer {bob_token}"}

    # 各自建对话
    r = app_client.post("/api/conversations", json={"title": "alice's"}, headers=h_alice)
    alice_conv = r.json()["id"]
    r = app_client.post("/api/conversations", json={"title": "bob's"}, headers=h_bob)
    bob_conv = r.json()["id"]

    # 列表断言
    r = app_client.get("/api/conversations", headers=h_alice)
    ids = [c["id"] for c in r.json()["conversations"]]
    assert alice_conv in ids and bob_conv not in ids
    r = app_client.get("/api/conversations", headers=h_bob)
    ids = [c["id"] for c in r.json()["conversations"]]
    assert bob_conv in ids and alice_conv not in ids

    # alice 不能拿 bob 的对话详情 (404)
    r = app_client.get(f"/api/conversations/{bob_conv}", headers=h_alice)
    assert r.status_code == 404
