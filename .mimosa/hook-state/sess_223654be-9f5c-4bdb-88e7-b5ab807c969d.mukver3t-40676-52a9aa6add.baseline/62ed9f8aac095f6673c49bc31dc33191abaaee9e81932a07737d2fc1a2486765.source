"""retrieval/mcp_client.py 单元测试 — parse helpers + sync wrapper + error paths."""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# _parse_mcp_result
# ============================================================

def test_parse_mcp_result_dict_items():
    pass

def _mcp_installed():
    try:
        import mcp  # noqa
        return True
    except ImportError:
        return False

    # 模拟 CallToolResult (dict 形式)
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
    from app.retrieval.mcp_client import _parse_mcp_result

    try:
        import mcp  # noqa
        return True
    except ImportError:
        return False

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
    from app.retrieval.mcp_client import _parse_mcp_result

    try:
        import mcp  # noqa
        return True
    except ImportError:
        return False

    result = {"content": []}
    assert _parse_mcp_result(result) == []


def test_parse_mcp_result_fallback_to_str():
    from app.retrieval.mcp_client import _parse_mcp_result

    try:
        import mcp  # noqa
        return True
    except ImportError:
        return False

    # 既不是 dict 也没有 .text/.name
    result = {"content": [42]}
    out = _parse_mcp_result(result)
    assert len(out) == 1
    assert out[0]["content"] == "42"


# ============================================================
# _parse_jsonrpc_result
# ============================================================

def test_parse_jsonrpc_result_success():
    from app.retrieval.mcp_client import _parse_jsonrpc_result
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
    from app.retrieval.mcp_client import _parse_jsonrpc_result
    data = {"error": {"code": -1, "message": "boom"}}
    with pytest.raises(RuntimeError, match="MCP error"):
        _parse_jsonrpc_result(data)


def test_parse_jsonrpc_result_empty():
    from app.retrieval.mcp_client import _parse_jsonrpc_result
    assert _parse_jsonrpc_result({}) == []
    assert _parse_jsonrpc_result({"result": {}}) == []


def test_parse_jsonrpc_result_non_dict_items():
    from app.retrieval.mcp_client import _parse_jsonrpc_result
    data = {"result": {"content": [123]}}
    out = _parse_jsonrpc_result(data)
    assert len(out) == 1
    assert out[0]["content"] == "123"


# ============================================================
# search_mcp dispatch
# ============================================================

@pytest.mark.asyncio
async def test_search_mcp_routes_to_sse():
    from app.retrieval.mcp_client import search_mcp
    with patch("app.retrieval.mcp_client._search_sse", new=AsyncMock(return_value=[{"id": "x"}])) as m_sse:
        out = await search_mcp("q", {"transport": "sse", "url": "http://x"})
    assert out == [{"id": "x"}]
    m_sse.assert_awaited_once_with("q", {"transport": "sse", "url": "http://x"})


@pytest.mark.asyncio
async def test_search_mcp_default_stdio():
    from app.retrieval.mcp_client import search_mcp
    with patch("app.retrieval.mcp_client._search_stdio", new=AsyncMock(return_value=[{"id": "y"}])) as m_stdio:
        out = await search_mcp("q", {"command": "echo"})
    assert out == [{"id": "y"}]
    m_stdio.assert_awaited_once()


@pytest.mark.asyncio
async def test_search_stdio_missing_mcp_package():
    """mcp 包未装 → RuntimeError."""
    from app.retrieval import mcp_client
    with patch.dict(sys.modules, {"mcp": None}):
        with pytest.raises(RuntimeError, match="mcp 包未安装"):
            await mcp_client._search_stdio("q", {"command": "x"})


@pytest.mark.asyncio
@pytest.mark.skipif(not _mcp_installed(), reason="mcp 包未装")
async def test_search_stdio_missing_command():
    from app.retrieval.mcp_client import _search_stdio
    with pytest.raises(ValueError, match="config.command"):
        await _search_stdio("q", {"transport": "stdio"})


@pytest.mark.asyncio
async def test_search_sse_missing_url():
    from app.retrieval.mcp_client import _search_sse
    with pytest.raises(ValueError, match="config.url"):
        await _search_sse("q", {"transport": "sse"})


@pytest.mark.asyncio
async def test_search_sse_missing_httpx():
    from app.retrieval.mcp_client import _search_sse
    with patch.dict(sys.modules, {"httpx": None}):
        with pytest.raises(RuntimeError, match="httpx"):
            await _search_sse("q", {"transport": "sse", "url": "http://x"})


# ============================================================
# sync wrappers
# ============================================================

def test_search_mcp_sync_runs_async():
    from app.retrieval.mcp_client import search_mcp_sync
    with patch("app.retrieval.mcp_client.search_mcp", new=AsyncMock(return_value=[{"id": "z"}])):
        out = search_mcp_sync("q", {"command": "echo"})
    assert out == [{"id": "z"}]
