"""
================================================================
测试: custom_api_client + mcp_client 安全加固 — 防止 SSRF (P0-04)
================================================================
对应审查报告 Cody §C-04:
  - backend/app/agent/tools/custom_api_client.py:32-65 任意 URL
  - backend/app/agent/tools/mcp_client.py:61-91 SSE 任意 URL
  - 攻击者构造恶意 url 可:
      · 命中 127.0.0.0/8 (localhost)
      · 命中 169.254.169.254 (AWS/GCP/Azure 元数据)
      · 命中 10.0.0.0/8 / 172.16.0.0/12 / 192.168.0.0/16 (内网)
      · 命中 ::1 (IPv6 localhost)
      · 用 file:// 协议读本地文件
目标:
  1. URL 必须 http/https 协议
  2. 默认拒绝私有 IP / 回环 IP / link-local IP
  3. body_template {query} 替换必须 json.dumps 转义, 防止 JSON 注入

⚠️ 2026-12-06 (切片 1 台账 F): MCP 侧的用例已从
  `mcp_client._search_sse`(随扩展源检索路删除) 改写到**仍会发起网络请求**
  的两个 SSE 入口 —— `list_mcp_tools`(工具发现) 与 `call_mcp_tool`(工具调用),
  并加了一条「校验必须先于 httpx 客户端构造」的顺序不变量(见 T5)。
================================================================
"""

import os
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: _validate_url 拒绝非 http(s) 协议
# ============================================================

class TestValidateUrl:
    """_validate_url 必须校验协议 + 主机名（防止 SSRF）"""

    def test_rejects_file_protocol(self):
        from app.agent.tools.custom_api_client import _validate_url
        with pytest.raises(ValueError, match="(?i)protocol|scheme"):
            _validate_url("file:///etc/passwd")

    def test_rejects_ftp_protocol(self):
        from app.agent.tools.custom_api_client import _validate_url
        with pytest.raises(ValueError):
            _validate_url("ftp://internal.host/file")

    def test_rejects_gopher_protocol(self):
        from app.agent.tools.custom_api_client import _validate_url
        with pytest.raises(ValueError):
            _validate_url("gopher://internal.host")

    def test_accepts_https_protocol(self):
        from app.agent.tools.custom_api_client import _validate_url
        # 公网 IP 允许 (但具体测试需要 mock DNS)
        url = _validate_url("https://api.public-service.com/v1/search")
        assert url == "https://api.public-service.com/v1/search"

    def test_accepts_http_protocol(self):
        from app.agent.tools.custom_api_client import _validate_url
        url = _validate_url("http://api.public-service.com/search")
        assert url.startswith("http://")

    def test_rejects_empty_url(self):
        from app.agent.tools.custom_api_client import _validate_url
        with pytest.raises(ValueError):
            _validate_url("")

    def test_rejects_url_without_scheme(self):
        from app.agent.tools.custom_api_client import _validate_url
        with pytest.raises(ValueError):
            _validate_url("//example.com/path")


# ============================================================
# T2: _validate_url 拒绝私有 IP (默认模式)
# ============================================================

class TestValidateUrlPrivateIPRejection:
    """默认拒绝内网/回环/link-local IP, 防止内网探测 + 云元数据泄露"""

    @pytest.mark.parametrize("url,description", [
        ("http://127.0.0.1/admin", "IPv4 loopback"),
        ("http://127.0.0.1:8080/internal", "IPv4 loopback with port"),
        ("http://localhost/admin", "localhost hostname"),
        ("http://10.0.0.1/internal", "10.0.0.0/8 private"),
        ("http://172.16.0.1/internal", "172.16.0.0/12 private"),
        ("http://172.31.255.1/private", "172.16-31 private end"),
        ("http://192.168.1.1/admin", "192.168.0.0/16 private"),
        ("http://169.254.169.254/latest/meta-data", "AWS metadata"),
        ("http://[::1]/admin", "IPv6 loopback"),
        ("http://[fc00::1]/admin", "IPv6 ULA"),
        ("http://[fe80::1]/admin", "IPv6 link-local"),
        ("http://0.0.0.0/admin", "0.0.0.0 wildcard"),
    ])
    def test_rejects_private_ip(self, url, description):
        from app.agent.tools.custom_api_client import _validate_url
        with pytest.raises(ValueError, match="(?i)private|loopback|link-local|metadata|disallowed"):
            _validate_url(url)


# ============================================================
# T3: search_custom_api 集成校验 URL
# ============================================================

def test_search_custom_api_rejects_private_ip_url():
    """search_custom_api 调用前 _validate_url 必须拦截内网 URL"""
    from app.agent.tools.custom_api_client import search_custom_api
    with pytest.raises(ValueError, match="(?i)private|loopback"):
        search_custom_api("test", {"url": "http://127.0.0.1:8080/internal"})
    # httpx.Client 从未被调用
    # (mock 验证放在下一个测试)


def test_search_custom_api_rejects_file_protocol():
    from app.agent.tools.custom_api_client import search_custom_api
    with pytest.raises(ValueError):
        search_custom_api("test", {"url": "file:///etc/passwd"})


# ============================================================
# T4: body_template {query} 注入防护 — JSON 转义
# ============================================================

def test_body_template_query_is_json_escaped():
    """body_template 中 {query} 替换必须 json.dumps 转义, 防止 JSON 注入"""
    from app.agent.tools.custom_api_client import _render_body_template
    # 攻击 query: 含 JSON 特殊字符 + 闭合
    malicious = 'test", "evil_field": "injected'
    body_str = _render_body_template('{"query": "{query}"}', malicious)
    import json
    # 应能成功解析为合法 JSON
    parsed = json.loads(body_str)
    # query 字段应包含完整恶意字符串 (转义后)
    assert parsed["query"] == malicious
    # 不应有恶意字段
    assert "evil_field" not in parsed


def test_body_template_unparseable_raises():
    """body_template 不是合法 JSON 时, search_custom_api 必须抛 ValueError"""
    from app.agent.tools.custom_api_client import search_custom_api
    with pytest.raises(ValueError, match="(?i)template|json|JSON"):
        search_custom_api("test", {
            "url": "https://api.example.com/v1/search",
            "body_template": "not json at all {query}",
        })


def test_body_template_without_query_placeholder_returns_as_is():
    """没有 {query} 占位符的模板应原样返回 (不报错)"""
    from app.agent.tools.custom_api_client import _render_body_template
    out = _render_body_template('{"fixed": "value"}', "ignored")
    assert out == '{"fixed": "value"}'


# ============================================================
# T5: MCP 的 SSE 传输同样校验 URL
# ============================================================
# ⚠️ 2026-12-06 (切片 1 台账 F · R2 改写): 原用例打的是
#   `app.agent.tools.mcp_client._search_sse` —— 那个函数已随扩展源检索路删除。
#   SSRF 这条不变量**没有**跟着没: mcp_client 仍有两条**会发起网络请求**的
#   SSE 入口 —— 工具发现 `list_mcp_tools` 与工具调用 `call_mcp_tool`,
#   两者都在建 httpx 客户端**之前**调 _validate_url。
#   ⇒ 改写成打这两个仍存在的入口, 并**加强**:
#     除了「抛 ValueError」, 还要断言「httpx 客户端压根没被构造」
#     —— 先发请求再校验 = SSRF 已经成立。


@pytest.fixture
def default_ssrf_policy(monkeypatch):
    """确保走**默认**策略(不放行内网), 不受本机 env 影响。"""
    import importlib

    monkeypatch.delenv("VRSTAFF_ALLOW_PRIVATE_NETWORK", raising=False)
    from app.agent.tools import custom_api_client

    importlib.reload(custom_api_client)
    assert custom_api_client._ALLOW_PRIVATE_NETWORK is False


@pytest.mark.parametrize("entry", ["list", "call"])
@pytest.mark.parametrize("url,pattern", [
    ("http://169.254.169.254/metadata", r"(?i)private|loopback|link-local|metadata|disallowed"),
    ("http://127.0.0.1:8080/internal", r"(?i)private|loopback"),
    ("file:///etc/passwd", r"(?i)protocol|scheme"),
])
def test_mcp_sse_entry_rejects_unsafe_url(entry, url, pattern, default_ssrf_policy):
    """MCP 的两个 SSE 入口都必须先校验 URL, 且**校验不过就不建客户端**。"""
    import asyncio

    from app.agent.tools import mcp_client

    async def _drive():
        if entry == "list":
            return await mcp_client.list_mcp_tools({"transport": "sse", "url": url})
        return await mcp_client.call_mcp_tool({"transport": "sse", "url": url}, "t", {})

    with patch("app.agent.tools.mcp_client.httpx.AsyncClient") as mock_client:
        with pytest.raises(ValueError, match=pattern):
            asyncio.run(_drive())
        # ⭐ 关键: 客户端构造都未发生 —— 先发请求再校验, SSRF 就已经成立了
        mock_client.assert_not_called()


def test_mcp_sse_entry_validates_before_creating_the_client(default_ssrf_policy):
    """⭐ 顺序不变量: _validate_url 必须**先于** httpx 客户端被调用。

    只断言"抛 ValueError"不够 —— 校验与建客户端的先后顺序错了
    (先建客户端再校验), 请求可能已经发出去。
    """
    import asyncio

    from app.agent.tools import mcp_client

    calls: list[str] = []
    real_validate = mcp_client._validate_url

    def _spy_validate(url):
        calls.append("validate")
        return real_validate(url)

    with patch.object(mcp_client, "_validate_url", _spy_validate):
        with patch("app.agent.tools.mcp_client.httpx.AsyncClient") as mock_client:
            with pytest.raises(ValueError):
                asyncio.run(mcp_client.list_mcp_tools(
                    {"transport": "sse", "url": "http://127.0.0.1:8080/internal"}
                ))
            mock_client.assert_not_called()

    assert calls == ["validate"], f"校验没有被调用: {calls}"


# ============================================================
# T6: 通过环境变量放宽白名单（生产不应启用）
# ============================================================

def test_allow_private_network_env_relaxes_rules(monkeypatch):
    """当 VRSTAFF_ALLOW_PRIVATE_NETWORK=true 时允许内网 (开发用)"""
    monkeypatch.setenv("VRSTAFF_ALLOW_PRIVATE_NETWORK", "true")
    # 重置模块级 cache (如果有)
    import importlib

    from app.agent.tools import custom_api_client
    importlib.reload(custom_api_client)

    # 现在 127.0.0.1 应被允许
    url = custom_api_client._validate_url("http://127.0.0.1:8080/internal")
    assert url == "http://127.0.0.1:8080/internal"


def test_default_disallows_private_network(monkeypatch):
    """默认 VRSTAFF_ALLOW_PRIVATE_NETWORK 未设/不为 true 时拒绝内网"""
    monkeypatch.delenv("VRSTAFF_ALLOW_PRIVATE_NETWORK", raising=False)
    import importlib

    from app.agent.tools import custom_api_client
    importlib.reload(custom_api_client)

    with pytest.raises(ValueError):
        custom_api_client._validate_url("http://10.0.0.1/admin")


# ============================================================
# T7: 防回归 — 拒绝协议仍阻止 httpx 实际调用
# ============================================================

def test_search_custom_api_does_not_call_httpx_on_invalid_url():
    """SSRF 防护必须在 httpx.Client 之前触发, 不允许先发请求再校验"""
    from app.agent.tools.custom_api_client import search_custom_api

    with patch("app.agent.tools.custom_api_client.httpx.Client") as mock_client:
        with pytest.raises(ValueError):
            search_custom_api("test", {"url": "http://127.0.0.1:8080"})
        # 关键: Client 构造都未发生
        mock_client.assert_not_called()
