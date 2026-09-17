"""
================================================================
模块名: mcp_client.py
作用: MCP (Model Context Protocol) 扩展源客户端
     支持 stdio (启动子进程) 和 SSE (远程 HTTP) 两种传输方式
================================================================
"""

import asyncio
import json
from typing import Any


async def search_mcp(query: str, config: dict) -> list[dict]:
    """
    MCP 统一入口. config 字段:
      transport: 'stdio' | 'sse' (默认 stdio)
      command: str (stdio 模式必填)
      args: list[str] (stdio 模式可选)
      env: dict[str, str] (stdio 模式可选)
      url: str (SSE 模式必填, e.g. http://localhost:3000/sse)
      tool_name: str (默认 'search')
      tool_args: dict (默认 {'query': query})
    返回: list[dict], 每条 {id, content, title, score}
    """
    transport = config.get('transport', 'stdio')
    if transport == 'sse':
        return await _search_sse(query, config)
    return await _search_stdio(query, config)


async def _search_stdio(query: str, config: dict) -> list[dict]:
    """stdio 模式: 启动 MCP 服务器子进程, 通过 stdio 通信."""
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError:
        raise RuntimeError("mcp 包未安装, 请运行: pip install mcp")

    cmd = config.get('command')
    if not cmd:
        raise ValueError("stdio 模式需要 config.command 字段")

    params = StdioServerParameters(
        command=cmd,
        args=config.get('args', []),
        env=config.get('env'),
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tool_name = config.get('tool_name', 'search')
            tool_args = config.get('tool_args') or {'query': query}
            result = await session.call_tool(tool_name, tool_args)
            return _parse_mcp_result(result)


async def _search_sse(query: str, config: dict) -> list[dict]:
    """SSE 模式: 连接远程 MCP 服务器 (HTTP/SSE 传输)."""
    url = config.get('url')
    if not url:
        raise ValueError("SSE 模式需要 config.url 字段")

    try:
        import httpx
    except ImportError:
        raise RuntimeError("httpx 包未安装")

    headers = config.get('headers', {})
    # SSE MCP 协议: POST initialize -> GET sse stream
    # 简化实现: 直接 POST /messages, 用 httpx 流式
    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. initialize
        init_resp = await client.post(url, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "VRstaff", "version": "1.0"}}
        }, headers=headers)
        session_id = init_resp.headers.get('mcp-session-id')

        # 2. call tool
        tool_name = config.get('tool_name', 'search')
        tool_args = config.get('tool_args') or {'query': query}
        call_headers = {**headers}
        if session_id:
            call_headers['mcp-session-id'] = session_id

        call_resp = await client.post(url, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": tool_name, "arguments": tool_args}
        }, headers=call_headers)

        data = call_resp.json()
        return _parse_jsonrpc_result(data)


def _parse_mcp_result(result: Any) -> list[dict]:
    """MCP call_tool 返回 CallToolResult, 提取 content 列表."""
    contents = getattr(result, 'content', None) or (result.get('content') if isinstance(result, dict) else [])
    out: list[dict] = []
    for i, c in enumerate(contents):
        if isinstance(c, dict):
            text = c.get('text', '') or c.get('data', '')
            mime = c.get('mimeType', 'text/plain')
            out.append({
                'id': f'mcp_{i}',
                'content': text,
                'title': c.get('name', f'Result {i + 1}'),
                'score': 1.0,
                'mime': mime,
            })
        else:
            # 对象形式 (有 .text 属性)
            out.append({
                'id': f'mcp_{i}',
                'content': getattr(c, 'text', str(c)),
                'title': getattr(c, 'name', f'Result {i + 1}'),
                'score': 1.0,
            })
    return out


def _parse_jsonrpc_result(data: dict) -> list[dict]:
    """JSON-RPC 响应格式: {result: {content: [...]}} 或 error."""
    if 'error' in data:
        raise RuntimeError(f"MCP error: {data['error']}")
    result = data.get('result', {})
    contents = result.get('content', []) if isinstance(result, dict) else []
    out: list[dict] = []
    for i, c in enumerate(contents):
        if isinstance(c, dict):
            out.append({
                'id': f'mcp_{i}',
                'content': c.get('text', '') or c.get('data', ''),
                'title': c.get('name', f'Result {i + 1}'),
                'score': 1.0,
            })
        else:
            out.append({'id': f'mcp_{i}', 'content': str(c), 'title': f'Result {i + 1}', 'score': 1.0})
    return out


async def _search_stdio_sync(query: str, config: dict) -> list[dict]:
    """同步入口 (兼容同步 RAG 流程)."""
    return await search_mcp(query, config)


def search_mcp_sync(query: str, config: dict) -> list[dict]:
    """RAG 同步调用入口. 当前线程中跑异步."""
    return asyncio.run(_search_stdio_sync(query, config))
