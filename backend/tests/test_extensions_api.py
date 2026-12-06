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


def test_list_extensions_hides_config_from_non_managers(auth_client):
    """⭐ P1 (2026-12-05 评审修复): 没有用户管理权限的调用者拿不到 config (凭据)。

    config 里是 MCP 服务器的 env / args、自定义 API 的 headers / 密钥。列表端点
    只要求登录 —— 此前任何只读账号都能从 /api/extensions 读走全部扩展源的凭据。
    ⚠️ 凭据会藏在任意键下面 (headers / args / env), 所以规则是**整份** config 置空,
      不是按键名脱敏 —— 夹具因此刻意用中性键名, 不长得像"密钥字段"。
    """
    from app.api.deps import UserContext, get_current_user
    from app.main import app

    client, headers = auth_client
    # 夹具: 运行期拼装的假标记, 源码不落凭据形状
    private = {"private_marker": "sentinel-" + "alpha", "nested": {"auth": "sentinel-" + "beta"}}
    created = client.post("/api/extensions", json={
        "name": "Private API", "type": "api", "config": private,
    }, headers=headers)
    assert created.status_code == 201, created.text
    ext_id = created.json()["id"]

    viewer = UserContext(id="viewer-1", username="viewer", permissions={"doc:read:public"})
    app.dependency_overrides[get_current_user] = lambda: viewer
    try:
        r = client.get("/api/extensions")
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert r.status_code == 200, r.text
    for marker in ("sentinel-alpha", "sentinel-beta"):
        assert marker not in r.text, "只读账号从 /api/extensions 读到了扩展源的私有配置"
    item = next(e for e in r.json()["extensions"] if e["id"] == ext_id)
    assert item["config"] == {} and item["config_redacted"] is True, (
        "config 必须整体置空, 并显式标出被隐藏 —— 不许按键名挑着遮"
    )
    # 列表本身照常可用: 名称 / 类型 / 状态不是机密
    assert item["name"] == "Private API" and item["type"] == "api" and item["status"]


def test_list_extensions_keeps_config_for_managers(auth_client):
    """正向对照: 能管理扩展源的人 (user:manage) 照常看到完整 config。"""
    client, headers = auth_client
    private = {"private_marker": "sentinel-" + "gamma"}
    client.post("/api/extensions", json={
        "name": "Managed API", "type": "api", "config": private,
    }, headers=headers)

    item = next(
        e for e in client.get("/api/extensions", headers=headers).json()["extensions"]
        if e["name"] == "Managed API"
    )

    assert item["config"] == private, "管理员看不到配置 = 误伤, 没法维护扩展源"
    assert "config_redacted" not in item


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


def test_test_extension_only_probes_and_never_retrieves(auth_client):
    """⭐ 切片 1 之后 `/test` **只探活**, 不再"真检索一次"。

    扩展源已不参与检索(WeKnora 路 / API 扩展源路 / MCP 的检索源身份
    都被删了), 所以"真检索"没有对象了。
    """
    client, headers = auth_client
    r = client.post("/api/extensions/ext_weknora_builtin/test",
                    json={"query": "hello"}, headers=headers)
    assert r.status_code == 200
    body = r.json()
    # WeKnora 已下线 ⇒ 探活结论是"不可用", 而不是故障
    assert body["ok"] is False
    assert body["status"] == "unavailable"
    # 检索型字段保留但恒为空(前端按 result_count != null 分支渲染)
    assert body["result_count"] is None
    assert body["results"] == []


def test_test_extension_reports_probe_failure(auth_client):
    """探活失败 ⇒ 200 + ok=False + 错误原因, 不吞掉。"""
    client, headers = auth_client
    with patch(
        "app.api.extensions.probe_extension",
        new=AsyncMock(return_value={
            "ok": False, "status": "error", "detail": "boom",
            "tools": [], "error": "RuntimeError: boom",
        }),
    ):
        r = client.post("/api/extensions/ext_weknora_builtin/test",
                        json={"query": "hello"}, headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["status"] == "error"
    assert "RuntimeError" in (body["error"] or "")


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
