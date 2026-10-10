"""
================================================================
测试: MCP 传输超时语义 (P0 前置项)
================================================================
Slice 5b 之后, MCP 成了数字员工**唯一的副作用执行通路**。原来为"只读检索"
写的传输实现有两个问题, 在执行长动作时会致命:

  1. `httpx.AsyncClient(timeout=30.0)` 写死。一次"建工单 + 通知财务"超过
     30s 是常态, 而超时后**服务端可能已经把工单建好了**。
  2. 每次调用都重新 initialize; stdio 模式每次调用还新起一个子进程。
     任务里连做 N 个动作 = N 次握手 + N 个进程。

⚠️ 本文件守的最要紧的一条不是超时数值, 而是**超时后错误信息必须说清
"副作用可能已生效"**。因为 ActionBus 按设计**不自动重试**失败动作 ——
若操作者看到一句干巴巴的"timeout"就手动重试, 不可逆动作会执行两次。

本文件守的不变量:
  X1  动作路径的默认读超时**显著长于**检索路径(执行动作本就该慢)
  X2  connect 超时必须**短**于 read 超时 —— 服务器不可达时要快速失败,
      不能让调用方白等 5 分钟
  X3  超时错误必须带"可能已生效 / 勿自动重试"警告
  X4  timeout 可被 config["timeout"] 覆盖(不同 server 差异极大)
  X5  非法 timeout 值(负数/非数字/0)回退默认, **不崩** ——
      配置写错不该让整条任务链路挂掉
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ============================================================
# X1 / X2 / X4 / X5 —— 超时构造
# ============================================================


class TestTimeoutConstruction:
    def test_action_default_is_much_longer_than_read_default(self):
        """X1"""
        from app.retrieval.mcp_client import (
            DEFAULT_ACTION_TIMEOUT,
            DEFAULT_READ_TIMEOUT,
            _http_timeout,
        )

        assert DEFAULT_ACTION_TIMEOUT > DEFAULT_READ_TIMEOUT * 3, (
            f"动作默认超时({DEFAULT_ACTION_TIMEOUT}s) 相对检索({DEFAULT_READ_TIMEOUT}s) "
            "提升太少 —— 执行长动作会照样超时"
        )
        assert _http_timeout({}, default_read=DEFAULT_ACTION_TIMEOUT).read == (
            DEFAULT_ACTION_TIMEOUT
        )

    def test_connect_timeout_is_shorter_than_read(self):
        """X2: 服务器不可达要快速失败。"""
        from app.retrieval.mcp_client import _http_timeout

        t = _http_timeout({}, default_read=300.0)
        assert t.connect < t.read, (
            f"connect={t.connect} 未短于 read={t.read} —— 目标不可达时会白等整个读超时"
        )

    def test_config_can_override_read_timeout(self):
        """X4"""
        from app.retrieval.mcp_client import _http_timeout

        t = _http_timeout({"timeout": 45}, default_read=300.0)
        assert t.read == 45

    def test_config_can_override_connect_timeout(self):
        from app.retrieval.mcp_client import _http_timeout

        t = _http_timeout({"connect_timeout": 3}, default_read=300.0)
        assert t.connect == 3

    def test_bad_timeout_values_fall_back_without_raising(self):
        """X5: 配置写错不该让整条任务链路挂掉。"""
        from app.retrieval.mcp_client import _http_timeout

        for junk in (0, -1, "abc", None, [], {}, float("nan")):
            t = _http_timeout({"timeout": junk}, default_read=300.0)
            assert t.read == 300, f"非法 timeout={junk!r} 未回退默认, 反而是 {t.read}"
            assert t.connect and t.connect < t.read

    def test_extremely_large_timeout_is_capped(self):
        """无上限的 timeout 会被一个慢服务器永久挂住。"""
        from app.retrieval.mcp_client import MAX_TIMEOUT, _http_timeout

        t = _http_timeout({"timeout": 10**9}, default_read=300.0)
        assert t.read == MAX_TIMEOUT


# ============================================================
# X3 —— 超时错误必须带警告
# ============================================================


class TestTimeoutErrorCarriesWarning:
    def test_timeout_error_mentions_side_effect_may_have_happened(self):
        """X3: 这条最要紧。

        ActionBus 按设计不自动重试, 是因为"失败"可能意味着"已部分生效"。
        若错误信息只写 timeout, 操作者看到就会手动重试 —— 不可逆动作执行两次。
        警告必须出现在**会进审计表的 error 字段**里。
        """
        from app.retrieval.mcp_client import action_timeout_error

        msg = str(action_timeout_error("create_ticket", 300.0))
        assert "create_ticket" in msg
        assert "可能已" in msg, f"警告缺失, 操作者会盲目重试: {msg}"
        assert "重试" in msg

    def test_timeout_error_says_not_to_auto_retry(self):
        from app.retrieval.mcp_client import action_timeout_error

        assert "勿" in str(action_timeout_error("t", 1.0)) or "不要" in str(
            action_timeout_error("t", 1.0)
        )


# ============================================================
# 真实调用路径: 超时确实被用上了
# ============================================================


class TestCallPathUsesConfiguredTimeout:
    def _capture(self, monkeypatch, config):
        """替换 httpx.AsyncClient, 抓下实际传入的 timeout。"""
        from app.retrieval import mcp_client

        seen = {}

        class _Resp:
            headers = {}
            status_code = 200

            def json(self):
                return {"result": {"content": [{"text": "ok"}]}}

        class _Client:
            def __init__(self, *a, **kw):
                seen["timeout"] = kw.get("timeout")

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **kw):
                return _Resp()

        monkeypatch.setattr(mcp_client.httpx, "AsyncClient", _Client)
        import asyncio

        asyncio.run(mcp_client.call_mcp_tool(dict(config), "create_ticket", {"amount": 1}))
        return seen["timeout"]

    def test_action_path_picks_up_the_action_default(self, monkeypatch):
        from app.retrieval.mcp_client import DEFAULT_ACTION_TIMEOUT

        t = self._capture(monkeypatch, {"transport": "sse", "url": "https://x.test/mcp"})
        assert t.read == DEFAULT_ACTION_TIMEOUT, f"动作路径仍用着检索的短超时: read={t.read}"

    def test_config_timeout_wins_on_the_action_path(self, monkeypatch):
        t = self._capture(
            monkeypatch,
            {"transport": "sse", "url": "https://x.test/mcp", "timeout": 77},
        )
        assert t.read == 77


# ============================================================
# X6 —— SSE 路径的 isError 标志(实施验证补全)
# ============================================================


class TestSseToolErrorFlag:
    """MCP 的"工具执行失败"不是 JSON-RPC error, 而是 result.isError 的
    正常返回。stdio 路径在 P1-5 已修(67948bd), SSE 路径漏了 —— 经 SSE 的
    工具失败会被总线记成 EXECUTED, 审计说工单建了、实际没建。"""

    def test_iserror_result_raises(self):
        from app.retrieval.mcp_client import _parse_jsonrpc_result

        data = {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "content": [{"type": "text", "text": "权限不足"}],
                "isError": True,
            },
        }
        with pytest.raises(RuntimeError, match="执行失败"):
            _parse_jsonrpc_result(data)

    def test_is_error_snake_case_also_caught(self):
        from app.retrieval.mcp_client import _parse_jsonrpc_result

        data = {"result": {"content": [], "is_error": True}}
        with pytest.raises(RuntimeError):
            _parse_jsonrpc_result(data)

    def test_normal_result_still_parses(self):
        from app.retrieval.mcp_client import _parse_jsonrpc_result

        data = {"result": {"content": [{"type": "text", "text": "TKT-1"}]}}
        out = _parse_jsonrpc_result(data)
        assert out and out[0]["content"] == "TKT-1"
