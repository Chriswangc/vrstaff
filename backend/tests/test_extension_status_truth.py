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

⭐ 旧版（本文件的前身）守的是 `extensions` 表的 **upsert / 去重**，
  那个机制已随切片 2 · 2d **整体删除** ⇒ 本文件是它的**继任者**，
  守的是「**状态必须是真的**」这条新性质。
================================================================
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# ⭐ 本文件**就是要真起 MCP stdio 子进程**（探活要真连一次）
#   ⇒ 豁免测试期的「MCP 子进程记账闸门」。
pytestmark = pytest.mark.real_mcp

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def auth_client(tmp_path):
    from app.modules.admin import router as admin_api
    from app.modules.conversation import router as conversation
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
# 夹具包（造出「配置不成立」这种**现实里难碰**的状态）
# ============================================================


def _write_pack(root: Path, pack_id: str, *, servers: list[dict]) -> Path:
    """在**临时目录**里造一个领域包，返回它的目录。

    ⚠️ **id 必须等于目录名**（loader 的硬校验：存储命名空间由 id 决定）。
    ⚠️ `servers` 里的每一项是**清单片段**（`tools.mcp_servers[]` 的元素），
      故意允许「声明不完整」⇒ 才能造出 `unavailable` 那种状态。
    """
    import yaml

    pack_dir = root / pack_id
    pack_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": pack_id,
        "name": f"夹具包 {pack_id}",
        "description": "拓展状态守卫用的夹具包",
        "tools": {"mcp_servers": servers},
    }
    (pack_dir / "pack.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return pack_dir


def _activate(monkeypatch, pack_dir: Path) -> None:
    """把当前激活包切到 `pack_dir`（**必须重置缓存**，否则拿到的是上一个包）。"""
    monkeypatch.setenv("VRSTAFF_DOMAIN_PACK", str(pack_dir))
    from app.packs.runtime import reset_active_pack

    reset_active_pack()


# ============================================================
# 1. 词汇表：只有四档，且**没有 inactive**
# ============================================================


def test_status_vocabulary_has_no_inactive():
    """⭐ 写接口下线 ⇒ 没有启停开关 ⇒ **`inactive` 这一档不再产生**。

    ⚠️ 为什么值得钉：多一档就多一种「界面在渲染一个没人能产生的状态」
      的可能；而 `presentExtensionStatus`（前端）会把它渲染成「已禁用」
      ⇒ 用户以为那个能力被人关了，实际上**根本没人能关**。
    """
    from app.modules.extensions.router import (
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
    import app.agent.tools.mcp_client as mcp_mod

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
    import app.modules.extensions.router as ext_mod
    import app.agent.tools.toolbinding as binding_mod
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
    import app.agent.tools.mcp_client as mcp_mod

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
# 2b. `unavailable` 走**真实夹具包**那条路（不是打桩）
# ============================================================


def test_pack_declared_broken_server_is_unavailable(tmp_path, monkeypatch):
    """⭐⭐ 包里声明了但**配置不成立** ⇒ `unavailable`（不是 error、不是 unknown）。

    ⚠️ 为什么用**夹具包**而不是打桩（`monkeypatch` 掉配置函数）:
      打桩验的是「我改了配置函数，它报不报错」；
      夹具包验的是「**清单本身写错了**时，列表如实说不可用」
      —— 后者才是真实会发生的形态（实施人员把清单写错 ⇒ 拓展页必须说清楚）。
    ⚠️ 三档的区别不是文字游戏:
      unknown     = 没测过（不知道）
      unavailable = 声明有问题（**不用测也知道**不能用）
      error       = 测了，挂了
    ⇒ 把 unavailable 渲成 error ⇒ 用户以为「刚测过、挂了」；
      把它渲成 unknown ⇒ 用户以为「还没测」⇒ 两种都在骗人。
    """
    pack_dir = _write_pack(
        tmp_path,
        "fx_broken",
        servers=[
            {
                "id": "srv_broken",
                "name": "声明不完整的 server",
                "description": "既没有 stdio 也没有 http",
                "risk": "READ",
            }
        ],
    )
    _activate(monkeypatch, pack_dir)

    from app.modules.extensions.router import pack_server_rows

    rows = pack_server_rows()
    assert rows, "列表为空"
    row = next(r for r in rows if r["id"] == "srv_broken")
    assert row["status"] == "unavailable", row
    assert row["status_detail"], "不可用必须说清原因"
    assert row["probed_at"] is None, (
        "从没探过活就不该有探活时间 —— 有的话说明它被当成「测过了」"
    )


def test_unavailable_detail_names_the_actual_cause(tmp_path, monkeypatch):
    """⭐ `status_detail` 要说清**到底哪一步不成立**（不是一句「不可用」）。

    ⚠️ 为什么值得钉：界面把这句话直接显示给用户 ⇒ 「stdio server 缺少 command」
      用户能立刻改清单；只说「不可用」⇒ 用户得自己猜是路径错了还是少写了参数。
    """
    pack_dir = _write_pack(
        tmp_path,
        "fx_broken2",
        servers=[
            {
                "id": "srv_broken",
                "name": "声明不完整的 server",
                "description": "既没有 stdio 也没有 http",
                "risk": "READ",
            }
        ],
    )
    _activate(monkeypatch, pack_dir)

    from app.modules.extensions.router import pack_server_rows

    row = next(r for r in pack_server_rows() if r["id"] == "srv_broken")
    detail = row["status_detail"]
    assert "command" in detail, (
        f"不可用的原因没有点名缺什么: {detail!r} —— 界面只显示这一句，"
        "它必须让实施人员知道要改清单的哪一处"
    )


def test_probe_of_unavailable_server_stays_unavailable(auth_client, tmp_path, monkeypatch):
    """⭐ 探活一个**配置不成立**的 server ⇒ 结论仍是 `unavailable`（不是 error）。

    ⚠️ 三档各自的来源必须**互不串**：
      探活接口对「配置不成立」的 server 报 `error` ⇒ 用户以为「刚才测了，它挂了」
      ⇒ 而真相是「它从来就没法用」⇒ 于是去反复重试一件不可能成功的事。
    """
    pack_dir = _write_pack(
        tmp_path,
        "fx_broken3",
        servers=[
            {
                "id": "srv_broken",
                "name": "声明不完整的 server",
                "description": "既没有 stdio 也没有 http",
                "risk": "READ",
            }
        ],
    )
    _activate(monkeypatch, pack_dir)

    client, headers = auth_client
    r = client.post("/api/extensions/srv_broken/test", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "unavailable", body
    assert body["ok"] is False
    assert body["detail"], "必须说清为什么不可用"


def test_unknown_row_carries_no_probed_at(auth_client):
    """⭐ 从未探过 ⇒ `probed_at` 是空（界面不能显示一个假的检测时间）。"""
    client, headers = auth_client
    rows = client.get("/api/extensions", headers=headers).json()["extensions"]
    assert rows, "列表为空 ⇒ 这条用例证明不了任何事"
    for row in rows:
        if row["status"] == "unknown":
            assert row["probed_at"] is None, (
                f"没探过活的 server 却带着探活时间: {row}"
            )


# ============================================================
# 3. 真探活（要真起子进程）
# ============================================================


def test_real_probe_reaches_the_pack_server(auth_client):
    """⭐ 真探活：起**包里随包携带**的 MCP server，发现它的工具。

    ⚠️ 为什么这条要真起子进程：探活的全部意义就是「它到底通不通」；
      用假探针验它 ⇒ 验的是假探针。
    """
    from app.packs.runtime import get_active_pack
    from app.agent.tools.toolbinding import server_binding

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
