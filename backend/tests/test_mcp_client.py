"""agent/tools/mcp_client.py 单元测试 — parse helpers + sync wrapper + error paths."""
import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# _parse_mcp_result
# ============================================================

def _mcp_installed():
    try:
        import mcp  # noqa
        return True
    except ImportError:
        return False


def test_parse_mcp_result_dict_items():
    """content items 是 dict 形式 (原始 JSON 响应) → 带 mime 键.

    ⚠️ 本测试曾整体丢失: 函数体只剩 pass, 断言被误粘进 _mcp_installed 的
    return 之后成为不可达死代码 —— 测试恒绿但什么都没测 (F821 才暴露)。
    """
    from app.agent.tools.mcp_client import _parse_mcp_result

    result = {
        "content": [
            {"type": "text", "text": "first result", "name": "Doc1", "mimeType": "text/plain"},
            {"type": "text", "text": "second", "name": "Doc2", "mimeType": "text/html"},
        ]
    }
    out = _parse_mcp_result(result)
    assert len(out) == 2
    assert out[0]["id"] == "mcp_0"
    assert out[0]["content"] == "first result"
    assert out[0]["title"] == "Doc1"
    assert out[0]["mime"] == "text/plain"
    assert out[1]["content"] == "second"


def test_parse_mcp_result_object_items():
    """content items 是带 .text/.name 属性的对象."""
    from app.agent.tools.mcp_client import _parse_mcp_result

    c1 = MagicMock()
    c1.text = "via object"
    c1.name = "ObjTitle"
    c2 = MagicMock()
    c2.text = "another"
    # 没有 name 属性
    del c2.name
    result = MagicMock()
    result.content = [c1, c2]
    out = _parse_mcp_result(result)
    assert len(out) == 2
    assert out[0]["content"] == "via object"
    assert out[0]["title"] == "ObjTitle"
    assert out[1]["content"] == "another"
    assert "Result" in out[1]["title"]


def test_parse_mcp_result_empty_content():
    from app.agent.tools.mcp_client import _parse_mcp_result

    result = {"content": []}
    assert _parse_mcp_result(result) == []


def test_parse_mcp_result_fallback_to_str():
    from app.agent.tools.mcp_client import _parse_mcp_result

    # 既不是 dict 也没有 .text/.name
    result = {"content": [42]}
    out = _parse_mcp_result(result)
    assert len(out) == 1
    assert out[0]["content"] == "42"


# ============================================================
# _parse_jsonrpc_result
# ============================================================

def test_parse_jsonrpc_result_success():
    from app.agent.tools.mcp_client import _parse_jsonrpc_result
    data = {
        "result": {
            "content": [
                {"text": "abc", "name": "DocA"},
                {"text": "def", "name": "DocB"},
            ]
        }
    }
    out = _parse_jsonrpc_result(data)
    assert len(out) == 2
    assert out[0]["content"] == "abc"
    assert out[1]["title"] == "DocB"


def test_parse_jsonrpc_result_error_raises():
    from app.agent.tools.mcp_client import _parse_jsonrpc_result
    data = {"error": {"code": -1, "message": "boom"}}
    with pytest.raises(RuntimeError, match="MCP error"):
        _parse_jsonrpc_result(data)


def test_parse_jsonrpc_result_empty():
    from app.agent.tools.mcp_client import _parse_jsonrpc_result
    assert _parse_jsonrpc_result({}) == []
    assert _parse_jsonrpc_result({"result": {}}) == []


def test_parse_jsonrpc_result_non_dict_items():
    from app.agent.tools.mcp_client import _parse_jsonrpc_result
    data = {"result": {"content": [123]}}
    out = _parse_jsonrpc_result(data)
    assert len(out) == 1
    assert out[0]["content"] == "123"


# ============================================================
# (已下线) search_mcp dispatch
#     —— MCP「作为检索源」的身份被切片 1 删除
#     (search_mcp / _search_stdio / _search_sse / search_mcp_sync),
#     连同它们的守卫一起删(规约决策 70: 守卫随功能同生共死)。
#     MCP 作为「工具源」的身份保留
#     (list_mcp_tools / call_mcp_tool / mcp_tools_to_langchain / probe_mcp_server)。
# ============================================================
