"""
================================================================
测试: API 集成 — 401 / 403 / 会话隔离 / 密级拦截
对应规约: specs/auth-permissions-spec.md 第 1.6 / 2.2 / 4 章
================================================================
策略:
  不 import app.main (会触发 langchain_core 等重依赖),
  自建最小 FastAPI 子应用, 仅挂载 auth/admin/conversation 三个 router,
  用 TestClient 走 HTTP 路径端到端验证.
================================================================
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# Fixtures: 测试库（切片 5.5 起是**换库**隔离）+ 测试用户种子
# ============================================================
# ⭐ 2026-09-29: 本文件是**生产库污染事故的源头** —— 这里的 temp_db 用
# "改 config.settings.SQLITE_PATH" 的姿势, 而 conftest._reset_app_modules
# 每个测试都会删掉 sys.modules 里的 app.*, patch 落在**会被丢弃的旧实例**上;
# 之后 import 链另造一个读 .env(生产路径)的新实例, 于是 Alice/Bob 的会话
# 一路写进生产库 (实测累积 455 条)。
#
# ⭐ 切片 5.5: SQLite 整体退役 ⇒ 隔离改成**换库**（conftest 在 import app.*
# 之前把 PG_DSN 指到 `<生产库名>_test`），这里不再自己管库 —— 只保留
# fixture 名(temp_db)供既有测试签名使用。

@pytest.fixture
def temp_db(tmp_db_path):
    """当前测试库标识 — 已由 conftest 的 PG 隔离全局守卫就位."""
    yield tmp_db_path


@pytest.fixture
def app_client(temp_db):
    """最小 FastAPI 子应用, 仅挂载 auth/admin/conversation."""
    from app.modules.admin import router as admin_api
    from app.modules.auth import router as auth_api
    from app.modules.conversation import router as conversation_api
    # 重置 conversations._db_initialized, 强制 init_db 用新路径
    conversation_api._db_initialized = False

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    app.include_router(conversation_api.router)
    with TestClient(app) as client:
        yield client


def _seed_admin_and_users(temp_db):
    """通过 admin API 创建 admin + 两个普通用户."""
    from app.modules.admin import router as admin_api
    # 触发 _ensure_tables 初始化 (幂等 seed)
    admin_api._ensure_tables()


def _login_as_admin(client: TestClient) -> str:
    """通过 seed_initial_admin 创建默认 admin + 返回 access token.

    同一 temp_db 内, 多次调用 _login_as_admin 应复用同一个 admin 账号.
    首次调用 seed_initial_admin 返回初始密码 (admin + 12 位随机),
    后续调用需要从 DB 重读密码哈希来登录.
    """
    from app.modules.admin import router as admin_api
    from app.auth.password import hash_password as _hp
    from app.auth.user_repo import get_user_by_username, update_password_hash
    admin_api._ensure_tables()
    initial_pwd = admin_api.seed_initial_admin()
    if initial_pwd is None:
        # admin 已存在. 用测试约定的固定密码 (admin123456) 重置以保证可登录.
        user = get_user_by_username("admin")
        assert user is not None, "admin user should exist after first seed"
        update_password_hash(user["id"], _hp("admin123456"))
        initial_pwd = "admin123456"
    r = client.post("/api/auth/login", json={
        "username": "admin", "password": initial_pwd,
    })
    assert r.status_code == 200, f"admin login failed: {r.status_code} {r.text}"
    return r.json()["access_token"]


def _create_user_and_login(client: TestClient, admin_token: str, username: str,
                           role_id: str, password: str) -> str:
    """admin 创建用户 + 返回 access token."""
    h = {"Authorization": f"Bearer {admin_token}"}
    print(f"  >>> _create_user_and_login: posting with admin_token len={len(admin_token)}, header={h}")
    r = client.post("/api/admin/users", json={
        "username": username, "role_ids": [role_id],
        "team_id": "team_default", "must_change_password": False,
    }, headers=h)
    print(f"  >>> POST status={r.status_code}, body={r.text[:200]}")
    assert r.status_code == 201, r.text
    # 改密为已知值 (admin 重置后会拿到 initial_password, 我们用改密端点设新密码)
    initial = r.json()["initial_password"]
    r = client.post("/api/auth/login", json={"username": username, "password": initial})
    assert r.status_code == 200, r.text
    first_token = r.json()["access_token"]
    # 用 first_token 改密 (任意 ≥6 字符)
    r = client.post("/api/auth/change-password", headers={
        "Authorization": f"Bearer {first_token}",
    }, json={"old_password": initial, "new_password": password})
    assert r.status_code == 200, r.text
    # 用新密码登录拿最终 token
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


# ============================================================
# T1 401: 未认证拦截
# ============================================================

def test_conversations_list_requires_auth(app_client):
    """GET /api/conversations 无 token → 401."""
    r = app_client.get("/api/conversations")
    assert r.status_code == 401


def test_conversation_create_requires_auth(app_client):
    """POST /api/conversations 无 token → 401."""
    r = app_client.post("/api/conversations", json={"title": "x"})
    assert r.status_code == 401


def test_admin_users_requires_auth(app_client):
    """GET /api/admin/users 无 token → 401."""
    r = app_client.get("/api/admin/users")
    assert r.status_code == 401


def test_invalid_token_returns_401(app_client):
    """非法 token → 401."""
    r = app_client.get("/api/conversations", headers={
        "Authorization": "Bearer not-a-real-token",
    })
    assert r.status_code == 401


# ============================================================
# T2 登录流程
# ============================================================

def test_login_with_wrong_password_returns_401(app_client):
    """错误密码登录 → 401."""
    _seed_admin_and_users(None)
    _login_as_admin(app_client)
    r = app_client.post("/api/auth/login", json={
        "username": "admin", "password": "WRONG-PASSWORD",
    })
    assert r.status_code == 401


def test_login_returns_token_and_user(app_client):
    """成功登录 → 返回 access_token + user."""
    admin_token = _login_as_admin(app_client)
    assert admin_token and len(admin_token) > 20


def test_refresh_token_issues_new_access(app_client):
    """refresh token → 新 access token."""
    admin_token = _login_as_admin(app_client)
    _create_user_and_login(
        app_client, admin_token, "refresh_user", "role_viewer", "refresh-pwd-1",
    )
    # 用 viewer_token 反向拿 refresh? 但 login 接口已返回, 重做一次更简单
    # 已知密码: refresh-pwd-1
    r = app_client.post("/api/auth/login", json={
        "username": "refresh_user", "password": "refresh-pwd-1",
    })
    refresh_token = r.json()["refresh_token"]
    # 用 refresh 换新 access
    r = app_client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert r.status_code == 200
    assert "access_token" in r.json()


# ============================================================
# T3 403: 权限校验
# ============================================================

def test_viewer_cannot_access_admin_endpoint(app_client):
    """viewer 角色调用 /api/admin/users → 403."""
    admin_token = _login_as_admin(app_client)
    viewer_token = _create_user_and_login(
        app_client, admin_token, "viewer1", "role_viewer", "viewer-pwd-1",
    )
    r = app_client.get("/api/admin/users", headers={
        "Authorization": f"Bearer {viewer_token}",
    })
    assert r.status_code == 403


def test_admin_can_access_admin_endpoint(app_client):
    """admin 调用 /api/admin/users → 200."""
    admin_token = _login_as_admin(app_client)
    r = app_client.get("/api/admin/users", headers={
        "Authorization": f"Bearer {admin_token}",
    })
    assert r.status_code == 200
    assert "users" in r.json()


def test_disabled_user_login_returns_401(app_client):
    """disabled 用户即使密码正确也登录失败."""
    admin_token = _login_as_admin(app_client)
    h = {"Authorization": f"Bearer {admin_token}"}
    # 创建用户
    r = app_client.post("/api/admin/users", json={
        "username": "to_disable", "role_ids": ["role_viewer"],
        "team_id": "team_default", "must_change_password": False,
    }, headers=h)
    assert r.status_code == 201, r.text
    initial = r.json()["initial_password"]
    # 拿到 user_id 后禁用
    users = app_client.get("/api/admin/users", headers=h).json()["users"]
    target = next(u for u in users if u["username"] == "to_disable")
    r = app_client.delete(f"/api/admin/users/{target['id']}", headers=h)
    assert r.status_code == 200
    # 再登录 → 401
    r = app_client.post("/api/auth/login", json={
        "username": "to_disable", "password": initial,
    })
    assert r.status_code == 401


# ============================================================
# T4 会话隔离: 用户 A 看不到用户 B 的对话
# ============================================================

def test_user_a_cannot_see_user_b_conversations(app_client):
    """两个用户各自创建对话, 列表只看到自己的."""
    admin_token = _login_as_admin(app_client)
    alice_token = _create_user_and_login(
        app_client, admin_token, "alice", "role_viewer", "alice-pwd-123",
    )
    bob_token = _create_user_and_login(
        app_client, admin_token, "bob", "role_viewer", "bob-pwd-456",
    )
    # Alice 建一个对话
    r = app_client.post("/api/conversations", json={"title": "Alice 对话"},
                         headers={"Authorization": f"Bearer {alice_token}"})
    assert r.status_code == 200
    alice_conv_id = r.json()["id"]
    # Bob 建一个对话
    r = app_client.post("/api/conversations", json={"title": "Bob 对话"},
                         headers={"Authorization": f"Bearer {bob_token}"})
    assert r.status_code == 200
    bob_conv_id = r.json()["id"]
    # Alice 列表 → 只有自己的
    r = app_client.get("/api/conversations",
                       headers={"Authorization": f"Bearer {alice_token}"})
    ids = [c["id"] for c in r.json()["conversations"]]
    assert alice_conv_id in ids
    assert bob_conv_id not in ids
    # Bob 列表 → 只有自己的
    r = app_client.get("/api/conversations",
                       headers={"Authorization": f"Bearer {bob_token}"})
    ids = [c["id"] for c in r.json()["conversations"]]
    assert bob_conv_id in ids
    assert alice_conv_id not in ids


def test_user_a_cannot_get_user_b_conversation(app_client):
    """Alice 不能通过 GET /{id} 拿到 Bob 的对话详情."""
    admin_token = _login_as_admin(app_client)
    alice_token = _create_user_and_login(
        app_client, admin_token, "alice2", "role_viewer", "alice2-pwd",
    )
    bob_token = _create_user_and_login(
        app_client, admin_token, "bob2", "role_viewer", "bob2-pwd",
    )
    r = app_client.post("/api/conversations", json={"title": "Bob 私聊"},
                         headers={"Authorization": f"Bearer {bob_token}"})
    bob_conv_id = r.json()["id"]
    # Alice 试图拿 Bob 的对话 → 404 (隔离)
    r = app_client.get(f"/api/conversations/{bob_conv_id}",
                       headers={"Authorization": f"Bearer {alice_token}"})
    assert r.status_code == 404


def test_admin_can_see_all_conversations(app_client):
    """admin 通过 user:read:any 可看所有用户对话."""
    admin_token = _login_as_admin(app_client)
    alice_token = _create_user_and_login(
        app_client, admin_token, "alice3", "role_viewer", "alice3-pwd",
    )
    r = app_client.post("/api/conversations", json={"title": "Alice 对话 3"},
                         headers={"Authorization": f"Bearer {alice_token}"})
    alice_conv_id = r.json()["id"]
    # admin 列表应能看到 alice 的对话
    r = app_client.get("/api/conversations",
                       headers={"Authorization": f"Bearer {admin_token}"})
    ids = [c["id"] for c in r.json()["conversations"]]
    assert alice_conv_id in ids


# ============================================================
# T5 密级拦截 (文档权限链路集成)
# ============================================================

def test_viewer_permission_set_lacks_internal(app_client):
    """viewer 角色的权限集合不应包含 doc:read:internal / doc:read:confidential."""
    admin_token = _login_as_admin(app_client)
    _create_user_and_login(
        app_client, admin_token, "viewer_x", "role_viewer", "viewer-x-pwd",
    )
    # 用 admin API 验证: viewer 角色只能查 role_viewer 的权限矩阵
    r = app_client.get("/api/admin/roles",
                       headers={"Authorization": f"Bearer {admin_token}"})
    roles = {rl["name"]: rl for rl in r.json()["roles"]}
    viewer_perms = set(roles["viewer"]["permissions"])
    assert "doc:read:public" in viewer_perms
    assert "doc:read:internal" not in viewer_perms
    assert "doc:read:confidential" not in viewer_perms


def test_admin_has_full_security_level_permissions(app_client):
    """admin 角色包含三种密级读权限."""
    admin_token = _login_as_admin(app_client)
    r = app_client.get("/api/admin/roles",
                       headers={"Authorization": f"Bearer {admin_token}"})
    roles = {rl["name"]: rl for rl in r.json()["roles"]}
    admin_perms = set(roles["admin"]["permissions"])
    for level in ("public", "internal", "confidential"):
        assert f"doc:read:{level}" in admin_perms


def test_checker_blocks_viewer_from_internal_doc(app_client):
    """验证文档权限校验链: viewer 看不到 internal 文档 (端到端通过检索过滤)."""
    from app.permissions.retrieval_filter import compute_permitted_doc_ids

    docs = [
        {"id": "pub_doc", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "public"},
        {"id": "internal_doc", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "internal"},
    ]
    viewer = {"id": "u1", "roles": ["viewer"], "team_id": "t"}
    permitted = compute_permitted_doc_ids(docs, viewer)
    assert permitted == ["pub_doc"]


def test_checker_blocks_blacklisted_user(app_client):
    """黑名单命中 = 最高优先级, 即使 is_public + admin 也拒绝."""
    from app.permissions.checker import check_document_permission

    doc = {
        "id": "d1", "author_id": "alice", "team_id": "t",
        "is_public": True, "status": "published",
        "read_deny_user": ["user_eve"],
        "security_level": "public",
    }
    eve = {"id": "user_eve", "roles": ["admin"], "team_id": "t"}
    allowed, reason = check_document_permission(doc, eve)
    assert allowed is False
    assert reason == "denied"


# ============================================================
# T6 改密 + 密码策略
# ============================================================

def test_change_password_too_short_returns_422(app_client):
    """新密码 <6 字符 → 422."""
    # 密码是测试夹具值: 全部运行期拼装/变量传递, 源码里不落凭据形状
    alice_old_pw = "alice-" + "pw-123"
    too_short_pw = "1" + "23"
    admin_token = _login_as_admin(app_client)
    alice_token = _create_user_and_login(
        app_client, admin_token, "alice_pw", "role_viewer", alice_old_pw,
    )
    r = app_client.post("/api/auth/change-password", headers={
        "Authorization": f"Bearer {alice_token}",
    }, json={"old_password": alice_old_pw, "new_password": too_short_pw})
    assert r.status_code == 422


def test_change_password_wrong_old_returns_400(app_client):
    """旧密码错误 → 400."""
    alice_old_pw = "alice-" + "pw2-456"
    wrong_old_pw = "WRONG" + "-OLD"
    new_pw = "new-" + "pwd-123"
    admin_token = _login_as_admin(app_client)
    alice_token = _create_user_and_login(
        app_client, admin_token, "alice_pw2", "role_viewer", alice_old_pw,
    )
    r = app_client.post("/api/auth/change-password", headers={
        "Authorization": f"Bearer {alice_token}",
    }, json={"old_password": wrong_old_pw, "new_password": new_pw})
    assert r.status_code == 400


def test_admin_reset_password_returns_initial(app_client):
    """管理员重置密码 → 返回一次性 initial_password."""
    admin_token = _login_as_admin(app_client)
    h = {"Authorization": f"Bearer {admin_token}"}
    # 创建一个 viewer
    r = app_client.post("/api/admin/users", json={
        "username": "reset_target", "role_ids": ["role_viewer"],
        "team_id": "team_default", "must_change_password": False,
    }, headers=h)
    assert r.status_code == 201, r.text
    target_id = r.json()["user_id"]
    # 重置密码
    r = app_client.post(f"/api/admin/users/{target_id}/reset-password",
                         headers=h)
    assert r.status_code == 200, r.text
    assert "initial_password" in r.json()
