"""
================================================================
test_extensions_api.py — 拓展管理**只读**契约（规约决策 49 / 65 / 80）
================================================================

口径（**本文件是这条契约的唯一定义处**）:

  1. ⭐ **列表 = 包里声明的 server**（`pack.yaml` 的 `tools.mcp_servers[]`
     与 `tools.builtin[]`）⇒ 数据源是**领域包**，不是数据库。
     每行必须带决策 49 明列的四件事：server / **绑定岗位** / **风险档** /
     **探活结果**。
  2. ⭐ **写接口全部下线**：新建 / 修改 / 删除三个接口**不存在**了
     （决策 80）。HTTP 上必须是 404 / 405 —— 不是 200，也不是"空操作"。
  3. ⭐ **没探过活就不许说它好**：status 必须是 `unknown`（未检测）。
     （旧形态把 status 在启动期写死成 `active` ⇒ 连不上的 server 也显示
     「运行中」—— 那是界面在说谎。）
  4. ⭐ **没有管理权限就拿不到 config**（凭据可能在 env / args 里）。

⚠️ 为什么这些断言写在**HTTP 接缝**上（而不是直接调函数）:
  决策 80 的本质是"接口不存在" ⇒ 只有走一遍路由表才知道它真的没了
  （函数留着但没挂路由 = 用户调不到，但代码里还留着一条假开关）。
================================================================
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def auth_client(tmp_path):
    """一个**管理员**客户端（登录拿到 token）。"""
    from app.api import admin as admin_api
    from app.api import conversation
    from app.auth.password import hash_password
    from app.auth.user_repo import get_user_by_username, update_password_hash
    from app.main import app

    # ⚠️ 2026-09-29: 隔离由 conftest 的全局守卫负责；
    #   ⭐ 切片 5.5: 隔离改成**换库**（PG_DSN 指向 `<生产库名>_test`），
    #   这里只重置连接管理器（原先自己改数据库路径有写进生产库的风险）。
    conversation._conn_mgr._initialized = False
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
    yield client, {"Authorization": f"Bearer {token}"}
    conversation._conn_mgr._initialized = False


def _viewer_client(admin_client, admin_headers, username="ext_viewer"):
    """造一个**没有** `user:manage` 的用户并登录，返回它的客户端。

    ⚠️ 建用户时服务端给的是**初始密码** ⇒ 必须走「登录 → 改密 → 再登录」,
      直接拿建用户时的密码去登录会 401（实测踩过）。
    """
    client, _ = admin_client
    r = client.post(
        "/api/admin/users",
        json={
            "username": username,
            "role_ids": ["role_viewer"],
            "team_id": "team_default",
            "must_change_password": False,
        },
        headers=admin_headers,
    )
    assert r.status_code in (200, 201), r.text
    initial = r.json().get("initial_password") or "viewer-pwd-123"
    resp = client.post(
        "/api/auth/login", json={"username": username, "password": initial}
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    chg = client.post(
        "/api/auth/change-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"old_password": initial, "new_password": "viewer-pwd-123"},
    )
    if chg.status_code == 200:
        resp = client.post(
            "/api/auth/login",
            json={"username": username, "password": "viewer-pwd-123"},
        )
        assert resp.status_code == 200, resp.text
        token = resp.json()["access_token"]
    return client, {"Authorization": f"Bearer {token}"}


# ============================================================
# 1. 列表 = 包里声明的 server
# ============================================================


def test_list_extensions_returns_pack_declared_servers(auth_client):
    """⭐ 列表里的每一行都来自**包**（默认激活的是 IT 包）。

    ⚠️ 判据不是"非空"，而是"**与包一致**" ⇒ 包里声明了什么就是什么。
    """
    from app.packs.runtime import get_active_pack

    client, headers = auth_client
    r = client.get("/api/extensions", headers=headers)
    assert r.status_code == 200, r.text
    rows = r.json()["extensions"]

    pack = get_active_pack()
    assert pack.mcp_servers or pack.builtin_tools, (
        "激活的包一个 server 都没声明 —— 那这条用例证明不了任何事"
    )
    ids = {row["id"] for row in rows}
    assert {s.id for s in pack.mcp_servers} <= ids, (
        f"包里声明的 server 没出现在列表里: {ids}"
    )


def test_row_carries_the_four_facts_of_decision_49(auth_client):
    """⭐ 每行必须带决策 49 明列的四件事：server / 绑定岗位 / 风险档 / 探活结果。"""
    client, headers = auth_client
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    assert rows, "列表为空 ⇒ 没有任何一行可断言"

    for row in rows:
        for key in ("id", "name", "risk", "bound_roles", "status", "status_detail"):
            assert key in row, f"行缺少字段 {key}: {row}"
        assert row["status"] in {"active", "unavailable", "error", "unknown"}, row["status"]
        assert isinstance(row["bound_roles"], list), row


def test_bound_roles_come_from_the_pack(auth_client):
    """⭐ 「绑定岗位」= 包里**声明了它**的岗位（决策 44 的 `employees[].tools`）。"""
    from app.packs.runtime import get_active_pack
    from app.packs.toolbinding import bound_roles

    client, headers = auth_client
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    expected = bound_roles(get_active_pack())

    for row in rows:
        assert row["bound_roles"] == expected.get(row["id"], []), (
            f"绑定岗位与包里的声明不一致: {row}"
        )


def test_risk_comes_from_the_transport_config(auth_client):
    """⭐ 风险档**只有一份**：传输配置里那一份（ActionBus 真正读的那份）。"""
    from app.packs.runtime import get_active_pack
    from app.packs.toolbinding import server_configs

    client, headers = auth_client
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    by_id = {b.server_id: b for b in server_configs(get_active_pack())}

    for row in rows:
        binding = by_id.get(row["id"])
        assert binding is not None
        assert row["risk"] == binding.risk, (
            f"列表里的风险档与绑定信息漂了: {row['risk']} != {binding.risk}"
        )


def test_unprobed_server_is_unknown_not_active(auth_client):
    """⭐⭐ 没探过活 ⇒ `unknown`（未检测），**绝不** `active`（运行中）。

    ⚠️ 这是本文件最重要的一条：旧形态在启动期把 status 写死成 `active`
      ⇒ 连不上的 server 也显示「运行中」⇒ 界面在替系统说谎。
    """
    client, headers = auth_client
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    assert rows, "列表为空 ⇒ 这条用例证明不了任何事"
    for row in rows:
        assert row["status"] != "active", (
            f"从未探过活的 server 报成 active: {row}"
        )


# ============================================================
# 2. 写接口下线（决策 80）
# ============================================================


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("post", "/api/extensions", {"name": "X", "type": "mcp", "config": {}}),
        ("put", "/api/extensions/whatever", {"name": "X"}),
        ("delete", "/api/extensions/whatever", None),
    ],
)
def test_write_routes_are_gone(auth_client, method, path, payload):
    """⭐ 新建 / 修改 / 删除三个接口**下线** ⇒ 必须 404 或 405。

    ⚠️ 断言的是"路由不存在"，不是"返回了空操作" ⇒ 一个**留着但装作
      什么都没做**的写接口同样会被这条打红（那才是"假开关"）。
    """
    client, headers = auth_client
    fn = getattr(client, method)
    r = fn(path, json=payload, headers=headers) if payload is not None else fn(
        path, headers=headers
    )
    assert r.status_code in (404, 405), (
        f"{method.upper()} {path} 仍然可用（{r.status_code}）—— 写接口没下线"
    )


def test_module_has_no_write_symbols():
    """⭐ 模块里**不许**留着写接口的符号（函数留着 = 假开关还在）。"""
    import app.api.extensions as ext

    for name in (
        "ExtensionCreate",
        "ExtensionUpdate",
        "create_extension",
        "update_extension",
        "delete_extension",
        "list_all",
        "list_enabled",
        "get_by_id",
        "_ensure_extensions_table",
        "_row_to_ext",
        "BUILTIN_MCP_SERVERS",
        "ensure_builtin_mcp_servers",
    ):
        assert not hasattr(ext, name), (
            f"app/api/extensions.py 还留着 {name} —— 写接口/种子机制的残留"
        )


# ============================================================
# 3. 探活（保留的唯一写动作）
# ============================================================


def test_probe_of_unknown_server_is_404(auth_client):
    """包里没有声明的 server ⇒ 404（探活不是"随便试一个"）。"""
    client, headers = auth_client
    r = client.post("/api/extensions/根本没这个_server/test", headers=headers)
    assert r.status_code == 404, r.text


def test_probe_records_conclusion_and_list_shows_it(auth_client, monkeypatch):
    """⭐ 探活结论**落库** ⇒ 列表里的 status / probed_at 跟着变。

    ⚠️ 为什么探活要落库（而不是现算）：探活要**起子进程 / 发请求** ⇒
      现算的话打开拓展页就得等 N 个 server 依次起来（旧实现实测卡数秒）。
    """
    import app.retrieval.mcp_client as mcp_mod

    async def _fake_probe(config):
        return {"ok": True, "tools": ["search_code"], "error": None}

    monkeypatch.setattr(mcp_mod, "probe_mcp_server", _fake_probe)

    client, headers = auth_client
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    server_id = rows[0]["id"]

    r = client.post(f"/api/extensions/{server_id}/test", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["status"] == "active"
    assert body["tools"] == ["search_code"]

    after = client.get("/api/extensions", headers=headers).json()["extensions"]
    row = next(x for x in after if x["id"] == server_id)
    assert row["status"] == "active"
    assert row["probed_at"], "探活时间没记下来 ⇒ 界面无法说清「这是上一次的结果」"
    assert row["status_detail"]


def test_probe_failure_is_reported_as_error(auth_client, monkeypatch):
    """探活失败 ⇒ `error`（不是"未检测"，也不是"运行中"）。"""
    import app.retrieval.mcp_client as mcp_mod

    async def _fake_probe(config):
        return {"ok": False, "tools": [], "error": "连不上"}

    monkeypatch.setattr(mcp_mod, "probe_mcp_server", _fake_probe)

    client, headers = auth_client
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    server_id = rows[0]["id"]

    r = client.post(f"/api/extensions/{server_id}/test", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "error"


# ============================================================
# 4. 权限：没有管理权限拿不到 config
# ============================================================


def test_non_manager_sees_redacted_config(auth_client):
    """⭐ 没有 `user:manage` ⇒ config 整体置空（凭据可能在 env / args 里）。"""
    client, headers = auth_client
    viewer_client, viewer_headers = _viewer_client((client, headers), headers)

    r = viewer_client.get("/api/extensions", headers=viewer_headers)
    assert r.status_code == 200, r.text
    rows = r.json()["extensions"]
    assert rows, "列表为空 ⇒ 这条用例证明不了任何事"
    for row in rows:
        assert row["config"] == {}, f"非管理员拿到了 config: {row}"
        assert row.get("config_redacted") is True


# ============================================================
# 5. 汇总
# ============================================================


def test_status_endpoint_counts_by_status(auth_client):
    """汇总口径：`active` 只数**探活通过**的，没探过的只能是 unknown。"""
    client, headers = auth_client
    r = client.get("/api/extensions/status", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "total" in body
    assert "by_status" in body
    assert body["total"] == sum(body["by_status"].values())
