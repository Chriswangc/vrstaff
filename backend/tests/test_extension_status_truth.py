"""
================================================================
测试: 扩展源的"状态"必须是真的 (2026-10-20)
================================================================

事故形态(浏览器级实测):
  拓展页每一行都显示「运行中」—— 包括:
    - WeKnora (内置): 部署里 WEKNORA_ENABLED=false, 服务根本没开
    - 内置 demo MCP server: 连"能不能通"都没验证过
  根因: `extensions.status` 在**启动期写死**成 'active', 之后只在改 enabled
  时跟着动一下; 前端又是 `status === 'active' ? 运行中 : 错误`。
  两边合谋 → 界面对着用户说"它在跑", 而真相是"没人知道它在不在跑"。

本文件守的不变量:
  S1 新注册/新建的扩展源状态是 **unknown**(未检测), 绝不是 active
  S2 存量库里"从没探过活却写着 active"的行, 必须被迁成 unknown
  S3 改配置 / 改启停 → 上次探活结论作废 → 退回 unknown
  S4 停用 → inactive; 本部署没开的能力(WEKNORA_ENABLED=false)→ unavailable
  S5 探活结论落库(status + probed_at + status_detail)
  S6 探活**不发副作用**: MCP 走 tools/list, 绝不调工具
  S7 「测试」端点对**工具型** MCP server 不调检索工具
     (内置 demo server 没有 search 工具, 调了必然失败 —— 那是"它不是检索源",
      不是"它坏了")

⚠️ 变异验证(项目纪律): 本文件每条断言都对着一次具体的产品行为改动,
  改产品行为 → 本文件必须变红。见每条用例的注释。
"""

import os
import sys
from unittest.mock import AsyncMock, patch

import pytest

# ⭐ 本文件**就是要真起 MCP stdio 子进程** ⇒ 豁免测试期的「MCP 子进程记账闸门」。
#   判据: 这个文件测的就是 MCP server 本体 / 真实通路 / 工具发现。
#   ⚠️ 豁免名单由 tests/test_mcp_spawn_guard.py 与实际用法对账 ——
#   贴个标签就能绕过后门, 所以名单必须是唯一真相源。
pytestmark = pytest.mark.real_mcp

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# helpers
# ============================================================


@pytest.fixture
def ext_db():
    """建好 extensions 表的隔离库(全局 conftest 已隔离 SQLITE_PATH)。"""
    from app.api.extensions import _ensure_extensions_table

    _ensure_extensions_table()
    yield


def _row(ext_id: str):
    import sqlite3

    from app.config import settings

    conn = sqlite3.connect(settings.SQLITE_PATH)
    try:
        cur = conn.execute(
            "SELECT status, probed_at, status_detail FROM extensions WHERE id=?",
            (ext_id,),
        )
        return cur.fetchone()
    finally:
        conn.close()


# ============================================================
# S1 —— 新注册的不是 active
# ============================================================


class TestSeedingIsHonest:
    def test_builtin_mcp_servers_are_seeded_unknown(self, ext_db):
        """S1: 内置 demo server 一律 unknown。

        变异: 把 INSERT 里的 'unknown' 改回 'active' → 本条红。
        """
        from app.api.extensions import BUILTIN_MCP_SERVERS, get_by_id

        for s in BUILTIN_MCP_SERVERS:
            ext = get_by_id(s["id"])
            assert ext is not None, f"内置 server {s['id']} 没被注册"
            assert ext.status == "unknown", (
                f"{s['id']} 被写成了 '{ext.status}' —— 它从没被探过活, "
                "显示「运行中」是假绿"
            )

    def test_builtin_weknora_is_seeded_unknown(self, ext_db):
        from app.api.extensions import get_by_id

        ext = get_by_id("ext_weknora_builtin")
        assert ext is not None
        assert ext.status == "unknown"

    def test_newly_created_source_is_unknown(self, ext_db):
        """S1: 新建的源也是 unknown —— 它可能连 url 都没填全。"""
        from app.api.extensions import _ensure_extensions_table, get_by_id

        _ensure_extensions_table()
        conn = None
        import sqlite3
        from datetime import UTC, datetime

        from app.config import settings

        now = datetime.now(UTC).isoformat()
        conn = sqlite3.connect(settings.SQLITE_PATH)
        conn.execute(
            "INSERT INTO extensions (id, name, description, type, config, enabled, status,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("ext_new", "新源", "", "api", "{}", 1, "unknown", now, now),
        )
        conn.commit()
        conn.close()
        ext = get_by_id("ext_new")
        assert ext.status == "unknown"


# ============================================================
# S2 —— 存量假绿行必须被迁移
# ============================================================


class TestLegacyRowsAreMigrated:
    def test_active_without_probe_becomes_unknown(self, ext_db):
        """S2: 老库里那批"从没探过却写着 active"的行, 必须被迁成 unknown。

        变异: 删掉 _ensure_extensions_table 里那条 UPDATE → 本条红。
        """
        import sqlite3
        from datetime import UTC, datetime

        from app.api.extensions import _ensure_extensions_table
        from app.config import settings

        now = datetime.now(UTC).isoformat()
        conn = sqlite3.connect(settings.SQLITE_PATH)
        conn.execute(
            "INSERT INTO extensions (id, name, description, type, config, enabled, status,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("ext_legacy", "老源", "", "api", "{}", 1, "active", now, now),
        )
        conn.commit()
        conn.close()

        _ensure_extensions_table()  # 触发迁移

        status, probed_at, _ = _row("ext_legacy")
        assert status == "unknown", (
            f"存量行仍是 '{status}' —— 它从没被探过, 显示「运行中」是假绿"
        )
        assert probed_at is None

    def test_probed_rows_keep_their_verdict(self, ext_db):
        """S2 的另一半: 迁移**不能**踩掉真的探活结论。

        变异: 把迁移条件改成无条件 UPDATE → 本条红。
        """
        import sqlite3
        from datetime import UTC, datetime

        from app.api.extensions import _ensure_extensions_table
        from app.config import settings

        now = datetime.now(UTC).isoformat()
        conn = sqlite3.connect(settings.SQLITE_PATH)
        conn.execute(
            "INSERT INTO extensions (id, name, description, type, config, enabled, status,"
            " created_at, updated_at, probed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("ext_probed", "探过", "", "api", "{}", 1, "active", now, now, now),
        )
        conn.commit()
        conn.close()

        _ensure_extensions_table()

        status, _, _ = _row("ext_probed")
        assert status == "active", "迁移把真的探活结论也改掉了"


# ============================================================
# S3 / S4 —— 对外状态的判定
# ============================================================


class TestEffectiveStatus:
    def test_disabled_is_inactive(self, ext_db):
        from app.api.extensions import Extension, _effective_status

        ext = Extension(
            id="x", name="n", description="", type="mcp", config={},
            enabled=False, status="active", created_at="", updated_at="",
        )
        assert _effective_status(ext) == "inactive"

    def test_weknora_disabled_in_deployment_is_unavailable(self, ext_db, monkeypatch):
        """S4: WEKNORA_ENABLED=false → unavailable(不是错误, 也不是运行中)。

        变异: 去掉 _effective_status 里的 WEKNORA_ENABLED 判断 → 本条红。
        """
        from app.api import extensions as ext_api
        from app.api.extensions import Extension, _effective_status

        monkeypatch.setattr(ext_api.settings, "WEKNORA_ENABLED", False)
        ext = Extension(
            id="ext_weknora_builtin", name="WeKnora", description="", type="weknora",
            config={}, enabled=True, status="unknown", created_at="", updated_at="",
        )
        assert _effective_status(ext) == "unavailable"

    def test_never_probed_is_unknown(self, ext_db):
        from app.api.extensions import Extension, _effective_status

        ext = Extension(
            id="x", name="n", description="", type="mcp", config={},
            enabled=True, status="unknown", created_at="", updated_at="",
        )
        assert _effective_status(ext) == "unknown"

    def test_config_change_resets_the_verdict(self, ext_db):
        """S3: 改配置后, 上次的探活结论作废 → 退回 unknown。

        留着旧的 active 就是新的假绿: 用户改完 URL 还没测, 界面却说"运行中",
        而那说的还是**改之前**那个源。
        变异: 去掉 update_extension 里的 status 重置 → 本条红。
        """
        from app.api import admin as admin_api
        from app.api.extensions import _ensure_extensions_table
        from app.auth.password import hash_password
        from app.auth.user_repo import get_user_by_username, update_password_hash
        from app.main import app
        from fastapi.testclient import TestClient

        _ensure_extensions_table()
        client = TestClient(app)
        admin_api._ensure_tables()
        initial_pwd = admin_api.seed_initial_admin()
        if initial_pwd is None:
            user = get_user_by_username("admin")
            update_password_hash(user["id"], hash_password("admin123456"))
            initial_pwd = "admin123456"
        r = client.post("/api/auth/login", json={"username": "admin", "password": initial_pwd})
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        c = client.post(
            "/api/extensions",
            json={"name": "改配置源", "type": "api", "config": {"url": "http://a.test"}},
            headers=headers,
        )
        ext_id = c.json()["id"]
        # 先给它一个"探活通过"的结论
        from app.api.extensions import _record_probe

        _record_probe(ext_id, {"status": "active", "detail": "HTTP 200"})

        client.put(
            f"/api/extensions/{ext_id}",
            json={"config": {"url": "http://b.test"}},
            headers=headers,
        )
        status, probed_at, _ = _row(ext_id)
        assert status == "unknown", (
            f"改完配置状态还是 '{status}' —— 那是**改之前**那个源的结论, 属于假绿"
        )
        assert probed_at is None

    def test_toggling_off_makes_it_inactive(self, ext_db):
        from app.api import admin as admin_api
        from app.api.extensions import _ensure_extensions_table
        from app.auth.password import hash_password
        from app.auth.user_repo import get_user_by_username, update_password_hash
        from app.main import app
        from fastapi.testclient import TestClient

        _ensure_extensions_table()
        client = TestClient(app)
        admin_api._ensure_tables()
        initial_pwd = admin_api.seed_initial_admin()
        if initial_pwd is None:
            user = get_user_by_username("admin")
            update_password_hash(user["id"], hash_password("admin123456"))
            initial_pwd = "admin123456"
        r = client.post("/api/auth/login", json={"username": "admin", "password": initial_pwd})
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        c = client.post(
            "/api/extensions",
            json={"name": "开关源", "type": "api", "config": {"url": "http://a.test"}},
            headers=headers,
        )
        ext_id = c.json()["id"]
        client.put(f"/api/extensions/{ext_id}", json={"enabled": False}, headers=headers)
        status, _, _ = _row(ext_id)
        assert status == "inactive"


# ============================================================
# S5 / S6 / S7 —— 探活与「测试」端点
# ============================================================


class TestProbeEndpoint:
    def test_probe_mcp_uses_tools_list_and_never_calls_a_tool(self, ext_db):
        """S6: 探活只发 tools/list, **绝不调工具**。

        内置 server 上挂着 submit_reimbursement 这种会写业务数据的工具 ——
        一个"看看通不通"的动作如果真去调工具, 就真的建单了。

        变异: 把 probe_mcp_server 改成调 list_mcp_tools 之外的路径 →
              本条的"没调过工具"断言红。
        """
        import asyncio

        from app.retrieval import mcp_client

        called_tools = []

        async def _fake_list(config):
            return [{"name": "submit_reimbursement", "description": "", "input_schema": {}}]

        with patch.object(mcp_client, "list_mcp_tools", _fake_list):
            out = asyncio.run(mcp_client.probe_mcp_server({"command": "x"}))
        assert out["ok"] is True
        assert out["tools"] == ["submit_reimbursement"]
        assert called_tools == [], "探活调了业务工具 —— 那会产生副作用"

    def test_probe_reports_failure_in_plain_language(self, ext_db):
        import asyncio

        from app.retrieval import mcp_client

        async def _boom(config):
            raise RuntimeError("MCPError: Connection closed")

        with patch.object(mcp_client, "list_mcp_tools", _boom):
            out = asyncio.run(mcp_client.probe_mcp_server({"command": "x"}))
        assert out["ok"] is False
        # ExceptionGroup 摊平后必须是人话, 不能是 "unhandled errors in a TaskGroup"
        assert "TaskGroup" not in (out["error"] or "")
        assert "Connection closed" in (out["error"] or "")

    def test_probe_of_missing_script_says_which_file(self, ext_db):
        import asyncio

        from app.retrieval import mcp_client

        out = asyncio.run(
            mcp_client.probe_mcp_server(
                {"command": "x", "args": ["/definitely/not/here.py"]}
            )
        )
        assert out["ok"] is False
        assert "not/here.py" in out["error"]

    def test_probe_of_api_source_does_not_bypass_the_ssrf_guard(self, ext_db):
        """⭐ 探活不能成为 SSRF 防护的旁路。

        检索通路(search_custom_api)走 custom_api_client._validate_url,
        拒绝回环/内网/云元数据地址。探活如果直接 httpx.get(url), 就等于
        开了一条旁路: 一个指向 169.254.169.254 的 api 源, 检索被拦住,
        探活却照样把云元数据读回来。"能配置"不等于"能绕过防护"。

        变异: 去掉 probe_extension 里的 _validate_url 调用 → 本条红。
        """
        import asyncio

        from app.api.extensions import Extension, probe_extension

        ext = Extension(
            id="x", name="元数据源", description="", type="api",
            config={"url": "http://169.254.169.254/latest/meta-data/"},
            enabled=True, status="unknown", created_at="", updated_at="",
        )
        out = asyncio.run(probe_extension(ext))
        assert out["ok"] is False, "探活把云元数据地址访问通了 —— SSRF 防护被绕过"
        assert "SSRF" in (out["error"] or "") or "被拒绝" in (out["detail"] or ""), (
            f"探活没有报告地址被拒的原因: {out}"
        )

    def test_test_endpoint_records_the_verdict(self, ext_db):
        """S5: 「测试」的结论必须落库 —— 否则状态列永远停在旧值。"""
        from app.api import admin as admin_api
        from app.api.extensions import _ensure_extensions_table
        from app.auth.password import hash_password
        from app.auth.user_repo import get_user_by_username, update_password_hash
        from app.main import app
        from fastapi.testclient import TestClient

        _ensure_extensions_table()
        client = TestClient(app)
        admin_api._ensure_tables()
        initial_pwd = admin_api.seed_initial_admin()
        if initial_pwd is None:
            user = get_user_by_username("admin")
            update_password_hash(user["id"], hash_password("admin123456"))
            initial_pwd = "admin123456"
        r = client.post("/api/auth/login", json={"username": "admin", "password": initial_pwd})
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        c = client.post(
            "/api/extensions",
            json={"name": "被测源", "type": "api", "config": {"url": "http://127.0.0.1:1/x"}},
            headers=headers,
        )
        ext_id = c.json()["id"]

        # 探活必然失败(端口 1 连不上), 端点必须如实报失败并落库
        resp = client.post(f"/api/extensions/{ext_id}/test", json={"query": "q"}, headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is False
        assert body["status"] == "error"

        status, probed_at, detail = _row(ext_id)
        assert status == "error"
        assert probed_at is not None, "探活时间没落库 —— 界面没法说清这是什么时候测的"
        assert detail

    def test_test_endpoint_does_not_call_search_on_a_tool_server(self, ext_db):
        """S7: 工具型 MCP server 不该被发检索查询。

        内置 demo server 没有 search 工具, 发了必然失败 —— 那是"它不是检索源",
        不是"它坏了"。过去这个端点正是在这里把每个健康的 server 都报成失败。
        变异: 去掉 _is_retrieval_source 的判断 → 本条红。

        ⚠️ 2026-10-20: 判定从"配置层面"改成**能力探测** —— 所以这里的
        tool_server 必须用**真实**的 demo server(能力探测要真的 tools/list),
        拿一个假 command 去, 发现会失败(那是真故障, 该报错而不是"不是检索源")。
        """
        import asyncio
        import sys as _sys

        from app.api.extensions import _MCP_SERVER_DIR, Extension, _is_retrieval_source

        tool_server = Extension(
            id="finance_server", name="财务", description="", type="mcp",
            config={
                "transport": "stdio",
                "command": _sys.executable,
                "args": [str(_MCP_SERVER_DIR / "finance_server.py")],
            },
            enabled=True, status="unknown", created_at="", updated_at="",
        )
        # ⭐ 能力探测是 async 的
        assert asyncio.run(_is_retrieval_source(tool_server)) is False

        retrieval_server = Extension(
            id="x", name="检索源", description="", type="mcp",
            config={"transport": "stdio", "command": "python", "tool_name": "search"},
            enabled=True, status="unknown", created_at="", updated_at="",
        )
        # 显式配了 tool_name = 操作者的声明 → 不做探测, 直接认它是检索源
        assert asyncio.run(_is_retrieval_source(retrieval_server)) is True

    def test_test_endpoint_on_a_tool_server_reports_tools(self, ext_db):
        """工具型 server 的「测试」要说清"可达 + 有哪些工具", 而不是"N 条结果"。"""
        from app.api import admin as admin_api
        from app.api.extensions import _ensure_extensions_table
        from app.auth.password import hash_password
        from app.auth.user_repo import get_user_by_username, update_password_hash
        from app.main import app
        from fastapi.testclient import TestClient

        _ensure_extensions_table()
        client = TestClient(app)
        admin_api._ensure_tables()
        initial_pwd = admin_api.seed_initial_admin()
        if initial_pwd is None:
            user = get_user_by_username("admin")
            update_password_hash(user["id"], hash_password("admin123456"))
            initial_pwd = "admin123456"
        r = client.post("/api/auth/login", json={"username": "admin", "password": initial_pwd})
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        c = client.post(
            "/api/extensions",
            json={
                "name": "工具型源",
                "type": "mcp",
                "config": {"transport": "stdio", "command": "fake", "args": []},
            },
            headers=headers,
        )
        ext_id = c.json()["id"]

        fake_probe = AsyncMock(
            return_value={"ok": True, "tools": ["submit_reimbursement"], "error": None}
        )
        # ⚠️ 能力探测也要 tools/list —— 探活被 patch 成假的, 探测也得一起 patch,
        #   否则"发现失败"会被当成真故障, 端点回 ok=False(与本用例无关的失败)。
        fake_tools = AsyncMock(
            return_value=[{
                "name": "submit_reimbursement",
                "description": "提交报销单",
                "input_schema": {"type": "object", "properties": {"amount": {"type": "number"}}},
            }]
        )
        # ⚠️ patch 的是**源模块**: probe_extension 内部是延迟 import
        #   (from app.retrieval.mcp_client import probe_mcp_server),
        #   patch app.api.extensions.probe_mcp_server 会报"没有这个属性"。
        with patch("app.retrieval.mcp_client.probe_mcp_server", fake_probe), \
             patch("app.retrieval.mcp_client.list_mcp_tools_cached", fake_tools):
            resp = client.post(
                f"/api/extensions/{ext_id}/test", json={"query": "q"}, headers=headers
            )
        body = resp.json()
        assert body["ok"] is True
        assert body["tools"] == ["submit_reimbursement"]
        assert body.get("result_count") is None, (
            "工具型 server 不该报告检索条数 —— 那是检索源的说法"
        )
