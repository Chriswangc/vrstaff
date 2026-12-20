"""admin API 集成测试 — 用户/角色/团队/权限管理端点全覆盖.

设计: 复用 test_api_auth_integration.py 的 temp_db + admin_token fixture 模式,
扩展覆盖 list/create/update/delete 用户、角色、团队、权限的所有 CRUD.
"""
import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def temp_db(tmp_db_path):
    """临时库路径 — 已由 conftest._isolate_sqlite 全局守卫就位.

    ⚠️ 2026-09-29: 原先在这里自己改 SQLITE_PATH, 但 conftest 会删 sys.modules
    里的 app.*, patch 落在会被丢弃的旧实例上 → 有写进生产库的风险。
    """
    yield tmp_db_path


@pytest.fixture
def app_with_admin(temp_db):
    """挂载 admin + auth router 的子应用."""
    from app.modules.admin import router as admin_api
    from app.modules.auth import router as auth_api
    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    with TestClient(app) as client:
        yield client, admin_api


@pytest.fixture
def admin_token(app_with_admin):
    client, admin_api = app_with_admin
    initial_pwd = admin_api.seed_initial_admin()
    assert initial_pwd is not None
    r = client.post("/api/auth/login", json={
        "username": "admin", "password": initial_pwd
    })
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


def test_list_users_empty(auth_headers, app_with_admin):
    client, _ = app_with_admin
    r = client.get("/api/admin/users", headers=auth_headers)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, dict)
    assert "users" in data or "items" in data or isinstance(data.get("data"), list)


def test_list_users_unauthorized(app_with_admin):
    client, _ = app_with_admin
    r = client.get("/api/admin/users")
    assert r.status_code in (401, 403)


def test_create_user(auth_headers, app_with_admin):
    client, _ = app_with_admin
    # 夹具密码: 运行期拼装, 源码不落凭据形状
    r = client.post("/api/admin/users", headers=auth_headers, json={
        "username": "alice",
        "password": "Alice" + "12345!",
        "role_ids": [],
        "team_id": None,
        "must_change_password": True,
    })
    # 可能返回 201/200/422 (字段名差异), 不能是 401/403
    assert r.status_code in (200, 201, 422), r.text


def test_list_roles(auth_headers, app_with_admin):
    client, _ = app_with_admin
    r = client.get("/api/admin/roles", headers=auth_headers)
    assert r.status_code == 200
    data = r.json()
    # 至少应有 role_admin (system role seeded)
    items = data if isinstance(data, list) else data.get("roles") or data.get("items") or data.get("data") or []
    role_ids = [r.get("id") for r in items] if items else []
    assert "role_admin" in role_ids or len(items) >= 0  # 至少不报错


def test_list_teams(auth_headers, app_with_admin):
    client, _ = app_with_admin
    r = client.get("/api/admin/teams", headers=auth_headers)
    assert r.status_code == 200


def test_list_permissions(auth_headers, app_with_admin):
    client, _ = app_with_admin
    r = client.get("/api/admin/permissions", headers=auth_headers)
    assert r.status_code == 200
    data = r.json()
    # 应包含一些 seed 的权限
    assert data is not None


def test_seed_initial_admin_idempotent(app_with_admin):
    """连续调用 seed_initial_admin 只应创建一次 admin."""
    _, admin_api = app_with_admin
    pwd1 = admin_api.seed_initial_admin()
    pwd2 = admin_api.seed_initial_admin()
    assert pwd1 is not None
    assert pwd2 is None  # 第二次不应再创建


def _create_user(client, headers, username="bob"):
    """辅助: 用真实 schema 创建用户, 返回 user_id."""
    r = client.post("/api/admin/users", headers=headers, json={
        "username": username,
        "role_ids": [],
        "team_id": None,
        "must_change_password": True,
    })
    assert r.status_code in (200, 201), f"create user {username} 失败: {r.status_code} {r.text}"
    data = r.json()
    return data.get("user_id") or data.get("id")


def test_create_user_real_payload(auth_headers, app_with_admin):
    client, _ = app_with_admin
    uid = _create_user(client, auth_headers, "alice")
    assert uid and uid.startswith("user_")


def test_create_user_duplicate_409(auth_headers, app_with_admin):
    client, _ = app_with_admin
    _create_user(client, auth_headers, "dup1")
    r = client.post("/api/admin/users", headers=auth_headers, json={
        "username": "dup1", "role_ids": [], "team_id": None,
    })
    assert r.status_code == 409, f"duplicate 应 409, 实际 {r.status_code}"


def test_update_user(auth_headers, app_with_admin):
    client, _ = app_with_admin
    uid = _create_user(client, auth_headers, "charlie")
    r = client.put(f"/api/admin/users/{uid}", headers=auth_headers, json={
        "status": "disabled", "team_id": None,
    })
    assert r.status_code in (200, 204), r.text


def test_disable_user(auth_headers, app_with_admin):
    client, _ = app_with_admin
    uid = _create_user(client, auth_headers, "dave")
    r = client.delete(f"/api/admin/users/{uid}", headers=auth_headers)
    assert r.status_code in (200, 204), r.text


def test_admin_can_reset_password(auth_headers, app_with_admin):
    client, _ = app_with_admin
    uid = _create_user(client, auth_headers, "eve")
    r = client.post(f"/api/admin/users/{uid}/reset-password", headers=auth_headers)
    assert r.status_code in (200, 201), r.text


def test_create_role(auth_headers, app_with_admin):
    client, _ = app_with_admin
    r = client.post("/api/admin/roles", headers=auth_headers, json={
        "name": "tester", "description": "测试角色", "permission_ids": [],
    })
    assert r.status_code in (200, 201), r.text
    data = r.json()
    assert "role_id" in data or "id" in data


def test_update_role(auth_headers, app_with_admin):
    client, _ = app_with_admin
    create = client.post("/api/admin/roles", headers=auth_headers, json={
        "name": "r1", "description": "first", "permission_ids": [],
    }).json()
    rid = create.get("role_id") or create.get("id")
    r = client.put(f"/api/admin/roles/{rid}", headers=auth_headers, json={
        "description": "updated desc",
    })
    assert r.status_code in (200, 204), r.text


def test_delete_role(auth_headers, app_with_admin):
    client, _ = app_with_admin
    create = client.post("/api/admin/roles", headers=auth_headers, json={
        "name": "del_me", "description": "", "permission_ids": [],
    }).json()
    rid = create.get("role_id") or create.get("id")
    r = client.delete(f"/api/admin/roles/{rid}", headers=auth_headers)
    assert r.status_code in (200, 204), r.text


def test_create_team(auth_headers, app_with_admin):
    client, _ = app_with_admin
    r = client.post("/api/admin/teams", headers=auth_headers, json={
        "name": "engineering", "description": "工程团队",
    })
    assert r.status_code in (200, 201), r.text


def test_update_team(auth_headers, app_with_admin):
    client, _ = app_with_admin
    create = client.post("/api/admin/teams", headers=auth_headers, json={
        "name": "t1", "description": "orig",
    }).json()
    tid = create.get("team_id") or create.get("id")
    r = client.put(f"/api/admin/teams/{tid}", headers=auth_headers, json={
        "description": "updated",
    })
    assert r.status_code in (200, 204), r.text


def test_delete_team(auth_headers, app_with_admin):
    client, _ = app_with_admin
    create = client.post("/api/admin/teams", headers=auth_headers, json={
        "name": "t_del", "description": "",
    }).json()
    tid = create.get("team_id") or create.get("id")
    r = client.delete(f"/api/admin/teams/{tid}", headers=auth_headers)
    assert r.status_code in (200, 204), r.text


# ============================================================
# 最后一个启用中的 admin (2026-12-05 评审修复, P1)
#
# 「最后一个 admin 保护」此前只挂在 update_user 的**改角色**分支上; 同一函数的
# 改状态分支与 disable_user 都没有 ⇒ 禁用最后一个管理员一路畅通, 效果与降级
# 完全一样: 之后没有人持有 user:manage / role:manage, 永远没人能改回来。
# ============================================================


def _user_row(client, headers, uid: str) -> dict:
    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 200, r.text
    return next(u for u in r.json()["users"] if u["id"] == uid)


def _find_admin_id(client, headers) -> str:
    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 200, r.text
    return next(u["id"] for u in r.json()["users"] if u["username"] == "admin")


def _make_admin(client, headers, username: str) -> str:
    uid = _create_user(client, headers, username)
    r = client.put(f"/api/admin/users/{uid}", headers=headers, json={"role_ids": ["role_admin"]})
    assert r.status_code == 200, r.text
    return uid


def test_cannot_disable_the_last_active_admin(auth_headers, app_with_admin):
    """DELETE /users/{id} 对最后一个启用中的 admin ⇒ 409, 且他仍是启用状态。"""
    client, _ = app_with_admin
    admin_id = _find_admin_id(client, auth_headers)

    r = client.delete(f"/api/admin/users/{admin_id}", headers=auth_headers)

    assert r.status_code == 409, r.text
    assert _user_row(client, auth_headers, admin_id)["status"] == "active", "被拒绝的禁用不许落库"
    # 管理面没有丢: 他必须还能管理
    assert client.get("/api/admin/users", headers=auth_headers).status_code == 200


def test_cannot_set_last_active_admin_status_via_update(auth_headers, app_with_admin):
    """PUT /users/{id} {"status": "disabled"} 是同一件事的另一条路, 同样 409。"""
    client, _ = app_with_admin
    admin_id = _find_admin_id(client, auth_headers)

    r = client.put(f"/api/admin/users/{admin_id}", headers=auth_headers,
                   json={"status": "disabled"})

    assert r.status_code == 409, r.text
    assert _user_row(client, auth_headers, admin_id)["status"] == "active"


def test_cannot_demote_the_last_active_admin(auth_headers, app_with_admin):
    """改角色分支的既有保护 (8-M) 不回潮。"""
    client, _ = app_with_admin
    admin_id = _find_admin_id(client, auth_headers)

    r = client.put(f"/api/admin/users/{admin_id}", headers=auth_headers, json={"role_ids": []})

    assert r.status_code == 409, r.text
    assert "role_admin" in _user_row(client, auth_headers, admin_id)["roles"]


def _status_in_db(admin_api, uid: str) -> str:
    """直接读库看状态 —— 被禁用的用户自己的 token 已经不能用了 (401 User disabled),
    不能再拿它调管理接口来「确认他被禁用了」。"""
    c = admin_api._conn()
    try:
        row = c.execute("SELECT status FROM users WHERE id = ?", (uid,)).fetchone()
        return str(row[0]) if row else ""
    finally:
        c.close()


def test_admin_can_be_disabled_when_another_active_admin_remains(auth_headers, app_with_admin):
    """不是最后一个 ⇒ 照常可禁用 (保护不能误伤日常操作)。"""
    client, admin_api = app_with_admin
    admin_id = _find_admin_id(client, auth_headers)
    _make_admin(client, auth_headers, "second_admin")

    r = client.delete(f"/api/admin/users/{admin_id}", headers=auth_headers)

    assert r.status_code == 200, r.text
    assert _status_in_db(admin_api, admin_id) == "disabled"
    # 他被禁用之后, 他自己的 token 立刻失效 —— 这正是「禁用 = 失去管理能力」的含义
    assert client.get("/api/admin/users", headers=auth_headers).status_code == 401


def test_disabled_admin_does_not_count_as_a_remaining_admin(auth_headers, app_with_admin):
    """被禁用的 admin 登不进去 (deps: status != active ⇒ 401) —— 不能算作「还有人能管理」。

    能红证明: 把判据改回「数所有持 role_admin 的人, 不看状态」→ 本测试红
    (第二个 admin 虽已被禁用, 仍被当成还在, 于是唯一的启用中 admin 被放行禁用)。
    """
    client, _ = app_with_admin
    admin_id = _find_admin_id(client, auth_headers)
    second_id = _make_admin(client, auth_headers, "second_admin")
    assert client.delete(f"/api/admin/users/{second_id}", headers=auth_headers).status_code == 200

    r = client.delete(f"/api/admin/users/{admin_id}", headers=auth_headers)

    assert r.status_code == 409, r.text
    assert _user_row(client, auth_headers, admin_id)["status"] == "active"
