"""api/extensions.py 单元测试 — list/create/update/delete/test/status."""
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient


@pytest.fixture
def temp_db(tmp_path):
    from app.api import conversation
    from app.api.extensions import _ensure_extensions_table
    db = tmp_path / "ext.db"
    # ⚠️ 2026-09-29: 路径隔离已由 conftest._isolate_sqlite 全局守卫负责。
    # 这里只重置连接管理器并建表 —— 原先自己改 SQLITE_PATH, 而 conftest 会删
    # sys.modules 里的 app.*, patch 落在会被丢弃的旧实例上 → 有写进生产库的风险。
    conversation._conn_mgr._initialized = False
    _ensure_extensions_table()
    yield str(db)
    conversation._conn_mgr._initialized = False


@pytest.fixture
def auth_client(temp_db):
    from app.api import admin as admin_api
    from app.auth.password import hash_password
    from app.auth.user_repo import get_user_by_username, update_password_hash
    from app.main import app
    client = TestClient(app)
    admin_api._ensure_tables()
    initial_pwd = admin_api.seed_initial_admin()
    if initial_pwd is None:
        user = get_user_by_username("admin")
        update_password_hash(user["id"], hash_password("admin123456"))
        initial_pwd = "admin123456"
    r = client.post("/api/auth/login", json={"username": "admin", "password": initial_pwd})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return client, {"Authorization": f"Bearer {token}"}


# ============================================================
# create / list / get
# ============================================================

def test_create_extension(auth_client):
    client, headers = auth_client
    r = client.post("/api/extensions", json={
        "name": "Test MCP",
        "type": "mcp",
        "config": {"endpoint": "http://localhost:9000"},
        "enabled": True,
    }, headers=headers)
    assert r.status_code == 201
    assert "id" in r.json()


def test_create_extension_invalid_type(auth_client):
    client, headers = auth_client
    r = client.post("/api/extensions", json={
        "name": "X",
        "type": "invalid",
        "config": {},
    }, headers=headers)
    assert r.status_code == 422


def test_create_extension_missing_name(auth_client):
    client, headers = auth_client
    r = client.post("/api/extensions", json={
        "type": "mcp",
        "config": {},
    }, headers=headers)
    assert r.status_code == 422


def test_list_extensions_has_builtin(auth_client):
    """list 应该返回内置 WeKnora."""
    client, headers = auth_client
    r = client.get("/api/extensions", headers=headers)
    assert r.status_code == 200
    exts = r.json()["extensions"]
    ids = [e["id"] for e in exts]
    assert "ext_weknora_builtin" in ids


# ============================================================
# update
# ============================================================

def test_update_builtin_blocked(auth_client):
    """WeKnora 内置不可更新."""
    client, headers = auth_client
    r = client.put("/api/extensions/ext_weknora_builtin",
                   json={"name": "NewName"}, headers=headers)
    assert r.status_code == 400


def test_update_nonexistent(auth_client):
    client, headers = auth_client
    r = client.put("/api/extensions/ext_missing",
                   json={"name": "X"}, headers=headers)
    assert r.status_code == 404


def test_update_no_fields(auth_client):
    client, headers = auth_client
    c = client.post("/api/extensions", json={
        "name": "E1", "type": "api", "config": {}
    }, headers=headers)
    ext_id = c.json()["id"]
    r = client.put(f"/api/extensions/{ext_id}", json={}, headers=headers)
    assert r.status_code == 200
    assert r.json()["updated"] == []


def test_update_name_and_enabled(auth_client):
    client, headers = auth_client
    c = client.post("/api/extensions", json={
        "name": "E2", "type": "api", "config": {}, "enabled": True
    }, headers=headers)
    ext_id = c.json()["id"]
    r = client.put(f"/api/extensions/{ext_id}",
                   json={"name": "Renamed", "enabled": False},
                   headers=headers)
    assert r.status_code == 200
    assert "name" in r.json()["updated"]
    assert "enabled" in r.json()["updated"]


def test_update_config_only(auth_client):
    client, headers = auth_client
    c = client.post("/api/extensions", json={
        "name": "E3", "type": "api", "config": {"k": 1}
    }, headers=headers)
    ext_id = c.json()["id"]
    r = client.put(f"/api/extensions/{ext_id}",
                   json={"config": {"k": 2, "x": "y"}},
                   headers=headers)
    assert r.status_code == 200
    assert "config" in r.json()["updated"]


# ============================================================
# delete
# ============================================================

def test_delete_builtin_blocked(auth_client):
    client, headers = auth_client
    r = client.delete("/api/extensions/ext_weknora_builtin", headers=headers)
    assert r.status_code == 400


def test_delete_nonexistent(auth_client):
    client, headers = auth_client
    r = client.delete("/api/extensions/ext_missing", headers=headers)
    assert r.status_code == 404


def test_delete_success(auth_client):
    client, headers = auth_client
    c = client.post("/api/extensions", json={
        "name": "Del1", "type": "mcp", "config": {}
    }, headers=headers)
    ext_id = c.json()["id"]
    r = client.delete(f"/api/extensions/{ext_id}", headers=headers)
    assert r.status_code == 200
    assert r.json()["deleted"] is True


# ============================================================
# test / status
# ============================================================

def test_test_extension_not_found(auth_client):
    client, headers = auth_client
    r = client.post("/api/extensions/ext_missing/test",
                    json={"query": "q"}, headers=headers)
    assert r.status_code == 404


def test_test_extension_returns_results(auth_client):
    """mock dispatch_query → 200 OK + results."""
    client, headers = auth_client
    mock = AsyncMock(return_value=[{"title": "t", "content": "c", "score": 0.9}])
    with patch("app.api.extensions.dispatch_query", mock):
        r = client.post("/api/extensions/ext_weknora_builtin/test",
                        json={"query": "hello"}, headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["result_count"] == 1


def test_test_extension_handles_exception(auth_client):
    client, headers = auth_client
    mock = AsyncMock(side_effect=RuntimeError("boom"))
    with patch("app.api.extensions.dispatch_query", mock):
        r = client.post("/api/extensions/ext_weknora_builtin/test",
                        json={"query": "hello"}, headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert "RuntimeError" in body["error"]


def test_extensions_status(auth_client):
    client, headers = auth_client
    r = client.get("/api/extensions/status", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert "total" in body
    assert "enabled" in body
    assert "active" in body


# ============================================================
# helpers
# ============================================================

def test_row_to_ext():
    from app.api.extensions import _row_to_ext
    ext = _row_to_ext(("id1", "n", "d", "mcp", '{}', 1, "active", "c", "u"))
    assert ext.id == "id1"
    assert ext.enabled is True
    assert ext.type == "mcp"


def test_row_to_ext_with_null_description():
    from app.api.extensions import _row_to_ext
    ext = _row_to_ext(("id2", "n", None, "api", '{}', 0, "inactive", "c", "u"))
    assert ext.description == ""
    assert ext.enabled is False


def test_ensure_extensions_table_idempotent(temp_db):
    from app.api.extensions import _ensure_extensions_table
    _ensure_extensions_table()
    _ensure_extensions_table()  # 二次调用应不报错


def test_get_by_id_missing(temp_db):
    """⚠️ 必须依赖 temp_db 建表。

    此前这个测试**不依赖任何 fixture**, 于是它读的是**生产库**里已存在的
    extensions 表 —— 隔离守卫上线后临时库是空的, 于是报
    "no such table"。这正是隐式依赖生产数据的典型: 测试"通过"了,
    只是因为它根本没在自己造的库里跑。
    """
    from app.api.extensions import get_by_id
    assert get_by_id("ext_does_not_exist") is None


def test_list_enabled_helper(temp_db):
    from app.api.extensions import list_enabled
    out = list_enabled()
    assert isinstance(out, list)
