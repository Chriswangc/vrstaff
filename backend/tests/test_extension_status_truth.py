"""
================================================================
test_extension_status_truth.py — 拓展页「状态」列的**真话**守卫
================================================================

⭐ 这份文件守的是本项目里**最容易说谎**的一处:

  界面上「运行中 / 未检测 / 错误」三行字，直接决定用户要不要信这个能力。
  旧形态有两处说谎:
    ① 后端在**启动期**把 status 写死成 `active` ⇒ 连不上的 server
       也显示「运行中」（实测 WeKnora health_check()=False 也显示运行中）;
    ② 界面把「没测过」与「坏了」渲染成同一档 ⇒ 用户以为系统知道，
       其实系统不知道。

切片 2 · 2d 之后口径变成（决策 49 / 65 / 80）:

  · 状态**只有四档**，每档的来源是**确定**的:
      active      —— 探活通过（真的可达）
      unavailable —— 包里声明了，但**配置不成立**（脚本不存在 / 声明不完整）
      error       —— 探活失败（连不上 / 报错）
      unknown     —— **从未探过活** ⇒ 界面必须显示「未检测」
  · ⭐ **没有 `inactive`**：写接口下线后**没有启停开关** ⇒ 这一档不再产生。
    留着它 = 给一个不存在的状态留位置 ⇒ 界面会渲染出一档没人能产生的状态。
  · ⭐ 探活结论**落库** ⇒ 界面显示的是「**上一次**检测的结果」，
    而不是冒充实时状态。

⚠️ 本文件**真的要起 MCP stdio 子进程**（探活本体）⇒ 豁免测试期的
  「MCP 子进程记账闸门」。豁免名单由 `tests/test_extension_gate_guard.py`
  与实际 marker 用法对账 —— 贴个标签就能绕过后门，所以名单必须唯一。
================================================================
"""

from __future__ import annotations

import os
import sys

import pytest

# ⭐ 本文件**就是要真起 MCP stdio 子进程**（探活要真连一次）
#   ⇒ 豁免测试期的「MCP 子进程记账闸门」。
pytestmark = pytest.mark.real_mcp

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def auth_client(tmp_path):
    from app.api import admin as admin_api
    from app.api import conversation
    from app.auth.password import hash_password
    from app.auth.user_repo import get_user_by_username, update_password_hash
    from app.main import app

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


def _first_server(client, headers) -> dict:
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    assert rows, "包里一个 server 都没声明 ⇒ 这份守卫证明不了任何事"
    return rows[0]


# ============================================================
# 1. 词汇表：只有四档，且**没有 inactive**
# ============================================================


def test_status_vocabulary_has_no_inactive():
    """⭐ 写接口下线 ⇒ 没有启停开关 ⇒ **`inactive` 这一档不再产生**。

    ⚠️ 为什么值得钉：多一档就多一种「界面在渲染一个没人能产生的状态」
      的可能；而 `presentExtensionStatus`（前端）会把它渲染成「已禁用」
      ⇒ 用户以为那个能力被人关了，实际上**根本没人能关**。
    """
    from app.api.extensions import (
        STATUS_ACTIVE,
        STATUS_ERROR,
        STATUS_UNAVAILABLE,
        STATUS_UNKNOWN,
    )

    vocabulary = {STATUS_ACTIVE, STATUS_UNAVAILABLE, STATUS_ERROR, STATUS_UNKNOWN}
    assert "inactive" not in vocabulary, vocabulary
    assert len(vocabulary) == 4, vocabulary


def test_probe_outcome_is_recorded_not_recomputed(auth_client, monkeypatch):
    """⭐ 探活结论**落库** ⇒ 列表读的是**上一次**的结论（不是现算）。"""
    import app.retrieval.mcp_client as mcp_mod

    calls: list[int] = []

    async def _fake_probe(config):
        calls.append(1)
        return {"ok": True, "tools": ["search_code"], "error": None}

    monkeypatch.setattr(mcp_mod, "probe_mcp_server", _fake_probe)

    client, headers = auth_client
    row = _first_server(client, headers)
    assert row["status"] == "unknown", row
    assert row["probed_at"] is None

    r = client.post(f"/api/extensions/{row['id']}/test", headers=headers)
    assert r.status_code == 200, r.text
    assert len(calls) == 1

    # 再拉一次列表: **不会**再次起子进程（结论在库里）
    after = _first_server(client, headers)
    assert after["status"] == "active"
    assert after["probed_at"]
    assert len(calls) == 1, f"列表又去探了一次活: {calls}"


# ============================================================
# 2. 四档各自的来源
# ============================================================


def test_broken_declaration_is_unavailable_not_error(monkeypatch):
    """⭐ 包里声明了但**配置不成立** ⇒ `unavailable`（不是 error，也不是 unknown）。

    ⚠️ 三档的区别不是文字游戏:
      unknown     = 没测过（不知道）
      unavailable = 声明有问题（**不用测也知道**不能用）
      error       = 测了，挂了
    ⇒ 把 unavailable 渲成 error ⇒ 用户以为「刚测过、挂了」；
      把它渲成 unknown ⇒ 用户以为「还没测」⇒ 两种都在骗人。
    """
    import app.api.extensions as ext_mod
    import app.packs.toolbinding as binding_mod
    from app.packs.models import Pack

    def _broken(pack, server_id):
        raise ValueError("内置 server 脚本不存在: <打桩>")

    # 造一个「声明了内置 server」的包, 再把它的配置打成"脚本不存在"
    fake_pack = Pack(
        id="it_support",
        name="IT 运维助手",
        builtin_tools=("workspace",),
        root=os.path.abspath("."),
    )
    monkeypatch.setattr(ext_mod, "get_active_pack", lambda: fake_pack)
    monkeypatch.setattr(binding_mod, "builtin_server_config", _broken)

    rows = ext_mod.pack_server_rows()
    assert rows, "列表为空"
    row = next(r for r in rows if r["id"] == "workspace")
    assert row["status"] == "unavailable", row
    assert row["status_detail"], "不可用必须说清原因"


def test_probe_failure_is_error(auth_client, monkeypatch):
    """探活失败 ⇒ `error`，且**带原因**。"""
    import app.retrieval.mcp_client as mcp_mod

    async def _fake_probe(config):
        return {"ok": False, "tools": [], "error": "连不上"}

    monkeypatch.setattr(mcp_mod, "probe_mcp_server", _fake_probe)

    client, headers = auth_client
    row = _first_server(client, headers)
    r = client.post(f"/api/extensions/{row['id']}/test", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "error"
    assert body["error"]

    after = _first_server(client, headers)
    assert after["status"] == "error"
    assert after["status_detail"]


# ============================================================
# 3. 真探活（要真起子进程）
# ============================================================


def test_real_probe_reaches_the_pack_server(auth_client):
    """⭐ 真探活：起**包里随包携带**的 MCP server，发现它的工具。

    ⚠️ 为什么这条要真起子进程：探活的全部意义就是「它到底通不通」；
      用假探针验它 ⇒ 验的是假探针。
    """
    from app.packs.runtime import get_active_pack
    from app.packs.toolbinding import server_binding

    pack = get_active_pack()
    if not pack.mcp_servers:
        pytest.skip("当前激活的包没声明随包 server（无需真探活）")

    decl = pack.mcp_servers[0]
    binding = server_binding(pack, decl.id)
    assert binding is not None and not binding.error, binding

    client, headers = auth_client
    r = client.post(f"/api/extensions/{decl.id}/test", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True, body
    assert body["status"] == "active"
    assert body["tools"], f"探活说可达却一个工具都没发现: {body}"
