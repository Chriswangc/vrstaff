"""
================================================================
模块名: mcp_client.py
作用: MCP (Model Context Protocol) 扩展源客户端
     支持 stdio (启动子进程) 和 SSE (远程 HTTP) 两种传输方式
     Phase 2 升级: 从"固定 tool_name 的检索源"升级为"工具生态源" —
     list_mcp_tools 动态发现服务器全部工具, mcp_tools_to_langchain
     把 MCP 工具 schema 转成 LangChain BaseTool 供 agent bind_tools
================================================================
"""

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, Field, create_model

# ⚠️ 安全 (P0-04): SSE 模式同样需要 SSRF 防护
#   复用 custom_api_client 的 _validate_url (逻辑相同)
from app.retrieval.custom_api_client import _validate_url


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
        raise RuntimeError("mcp 包未安装, 请运行: pip install mcp") from None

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

    # ⚠️ 安全 (P0-04): URL 必须经 SSRF 校验, 防止内网扫描/云元数据泄露
    _validate_url(url)

    try:
        import httpx
    except ImportError:
        raise RuntimeError("httpx 包未安装") from None

    headers = config.get('headers', {})
    # SSE MCP 协议: POST initialize -> GET sse stream
    # 简化实现: 直接 POST /messages, 用 httpx 流式
    async with httpx.AsyncClient(
        timeout=_http_timeout(config, default_read=DEFAULT_READ_TIMEOUT)
    ) as client:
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


def _parse_content_list(contents: list) -> list[dict]:
    """MCP content 数组 → 统一的检索结果形状。"""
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


def _parse_jsonrpc_result(data: dict) -> list[dict]:
    """JSON-RPC 响应格式: {result: {content: [...]}} 或 error."""
    if 'error' in data:
        raise RuntimeError(f"MCP error: {data['error']}")
    result = data.get('result', {})
    # ⭐ MCP 协议的"工具执行失败"**不是** JSON-RPC error, 而是 result.isError
    #   标志的正常返回(与 stdio 路径的 is_error 同一个语义, 见 call_mcp_tool)。
    #   这里曾经只查传输层 'error' 键 —— 经 SSE 的工具失败被当成功记 EXECUTED,
    #   审计说工单建了、实际没建。只修 stdio 不修 SSE, 是同一类谎报留了一半。
    if isinstance(result, dict) and (result.get('isError') or result.get('is_error')):
        detail = _format_tool_result(_parse_content_list(result.get('content', []) or []))
        raise RuntimeError(f"MCP 工具执行失败: {detail}")
    contents = result.get('content', []) if isinstance(result, dict) else []
    return _parse_content_list(contents)


async def _search_stdio_sync(query: str, config: dict) -> list[dict]:
    """同步入口 (兼容同步 RAG 流程)."""
    return await search_mcp(query, config)


def search_mcp_sync(query: str, config: dict) -> list[dict]:
    """RAG 同步调用入口. 当前线程中跑异步."""
    return asyncio.run(_search_stdio_sync(query, config))


# ============================================================
# 传输超时语义 (P0)
# ============================================================
#
# ⚠️ 原来这里是 `httpx.AsyncClient(timeout=30.0)` 写死。作为**只读检索**的
#   传输, 30s 绰绰有余; 但 Slice 5b 之后 MCP 成了数字员工**唯一的副作用执行
#   通路**, 一次"建工单 + 通知财务"超过 30s 是常态 —— 写死的短超时会在动作
#   执行到一半时把连接掐掉, 而**服务端可能已经把工单建好了**。
#
# 三个超时必须分开:
#   connect —— 目标不可达时要**快速失败**。用 read 的值会让调用方白等 5 分钟
#              才发现服务器根本没起来, 而任务还挂在那儿等结果。
#   read    —— 动作路径远长于检索路径; 可被 config["timeout"] 覆盖。
#   上限    —— 无上限的 timeout 会被一个慢服务器永久挂住, 必须有顶。

#: 只读检索路径的默认读超时(秒)
DEFAULT_READ_TIMEOUT = 30.0
#: 动作执行路径的默认读超时(秒)。一次跨系统动作常需等待下游/异步回调。
DEFAULT_ACTION_TIMEOUT = 300.0
#: 连接超时(秒)。刻意远小于 read —— 快速失败比慢慢等更有用。
DEFAULT_CONNECT_TIMEOUT = 10.0
#: read 超时的上限(秒)。防止一个写错的值把 worker 永久钉住。
MAX_TIMEOUT = 900.0


def _coerce_timeout(value, default: float) -> float:
    """把配置里的超时值转成合法正数。**任何非法输入都回退默认, 永不抛**。

    理由: 这是配置的**旁路**, 不是主流程。timeout 写错(负数/字符串/NaN)
    不该让整条任务链路挂掉 —— 而"让配置错误炸掉一切"正是我们反复在别处
    修的病(缺省宽松 / 校验失败不降级)。这里选**响亮地退回默认**。
    """
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    if num <= 0:
        return default
    return min(num, MAX_TIMEOUT)


def _http_timeout(config: dict, *, default_read: float):
    """按 config 构造 httpx 超时。connect 始终短于 read。"""
    read = _coerce_timeout(config.get('timeout'), default_read)
    connect = _coerce_timeout(config.get('connect_timeout'), DEFAULT_CONNECT_TIMEOUT)
    # 纵使有人把 connect 配得比 read 还大, 也把它压下去 ——
    # "连不上" 与 "连上了但慢" 是两回事, 后者值得等, 前者不值得。
    connect = min(connect, read)
    return httpx.Timeout(connect=connect, read=read, write=connect, pool=connect)


def action_timeout_error(tool_name: str, seconds: float) -> str:
    """动作超时的错误文案。**必须**带"可能已生效 / 勿重试"警告。

    为什么这条文案本身是个安全措施:
      ActionBus 按设计不自动重试失败动作, 因为"超时"不等于"没执行" ——
      服务端可能已落库。若这里只写 "timeout", 操作者看到就会手动重试,
      不可逆动作于是执行两次。警告要出现在**会进审计表的 error 字段**里,
      事后复盘的人才看得到。
    """
    return (
        f"MCP 动作 `{tool_name}` 超过 {seconds:g}s 未返回。"
        "⚠️ 超时**不等于**没有执行 —— 服务端可能已完成该动作。"
        "请先到目标系统核对状态, 勿直接重试(不可逆动作重试会造成重复副作用)。"
    )


# ============================================================
# Phase 2: 工具生态层 — 工具发现 + LangChain 适配
# ============================================================

# MCP inputSchema (JSON Schema) 类型 → Python 类型的映射
_JSON_TYPE_MAP = {
    "string": str,
    "number": float,
    "integer": int,
    "boolean": bool,
}


async def list_mcp_tools(config: dict) -> list[dict]:
    """
    动态发现 MCP 服务器提供的全部工具 (tools/list)

    返回: [{"name", "description", "input_schema"}]
      input_schema 是 JSON Schema (MCP 协议标准: properties/required/type)
    """
    transport = config.get('transport', 'stdio')

    if transport == 'sse':
        url = config.get('url')
        if not url:
            raise ValueError("SSE 模式需要 config.url 字段")
        _validate_url(url)
        headers = config.get('headers', {})
        async with httpx.AsyncClient(
        timeout=_http_timeout(config, default_read=DEFAULT_READ_TIMEOUT)
    ) as client:
            init_resp = await client.post(url, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                           "clientInfo": {"name": "VRstaff", "version": "1.0"}},
            }, headers=headers)
            session_id = init_resp.headers.get('mcp-session-id')
            call_headers = {**headers}
            if session_id:
                call_headers['mcp-session-id'] = session_id
            resp = await client.post(url, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}
            }, headers=call_headers)
            data = resp.json()
            if 'error' in data:
                raise RuntimeError(f"MCP error: {data['error']}")
            tools = (data.get('result') or {}).get('tools', [])
            return [
                {"name": t.get("name", ""),
                 "description": t.get("description", ""),
                 "input_schema": t.get("inputSchema", {})}
                for t in tools
            ]

    # stdio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    cmd = config.get('command')
    if not cmd:
        raise ValueError("stdio 模式需要 config.command 字段")

    params = StdioServerParameters(
        command=cmd, args=config.get('args', []), env=config.get('env'),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return [
                {"name": t.name,
                 "description": t.description or "",
                 "input_schema": _tool_input_schema(t)}
                for t in tools.tools
            ]


def _tool_input_schema(tool: Any) -> dict:
    """读工具的 input schema, 兼容 mcp 1.x / 2.x 的字段名差异。

    ⚠️ 这里曾硬读 `tool.inputSchema`(1.x 字段名), 而环境里装的是 mcp 2.2.0,
    字段已改名为 `input_schema` → **抛 AttributeError**。
    而 list_mcp_tools 的调用方把异常 `except: return []` 掉了, 于是:
      - 工具发现静默返回**空列表**
      - stdio MCP 通路整条不可用
      - 全部相关测试因为都 mock 了 list_mcp_tools 而**全绿**
    所以这不只是版本兼容, 是"错误被降级成'没有工具'"的典型: 失败方向看起来
    像"还没配 server", 于是没人往代码 bug 上想。缺省必须取**空 schema**而不是
    让字段名猜错变成 AttributeError。
    """
    for attr in ("input_schema", "inputSchema"):
        schema = getattr(tool, attr, None)
        if schema:
            return schema
    return {}


async def call_mcp_tool(config: dict, tool_name: str, tool_args: dict) -> list[dict]:
    """按名调用 MCP 服务器上的任意工具 (不再限定 tool_name)

    ⚠️ 这条是**动作执行**路径(Slice 5b 之后), 所以用 DEFAULT_ACTION_TIMEOUT
      而不是检索路径的 30s, 并且超时时抛的错误带"可能已生效 / 勿重试"警告。
    """
    transport = config.get('transport', 'stdio')
    if transport == 'sse':
        url = config.get('url')
        if not url:
            raise ValueError("SSE 模式需要 config.url 字段")
        _validate_url(url)
        headers = config.get('headers', {})
        timeout = _http_timeout(config, default_read=DEFAULT_ACTION_TIMEOUT)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                init_resp = await client.post(url, json={
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                               "clientInfo": {"name": "VRstaff", "version": "1.0"}},
                }, headers=headers)
                session_id = init_resp.headers.get('mcp-session-id')
                call_headers = {**headers}
                if session_id:
                    call_headers['mcp-session-id'] = session_id
                resp = await client.post(url, json={
                    "jsonrpc": "2.0", "id": 2,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": tool_args},
                }, headers=call_headers)
                return _parse_jsonrpc_result(resp.json())
        except httpx.TimeoutException as exc:
            # ⚠️ 换掉 httpx 的原始文案: 裸 "ReadTimeout" 会被操作者当成
            # "没执行" 而直接重试。改写后 ActionBus 落进审计表的 error
            # 里带着"可能已生效 / 勿重试"。
            raise RuntimeError(action_timeout_error(tool_name, timeout.read)) from exc

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=config.get('command'),
        args=config.get('args', []),
        env=config.get('env'),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, tool_args)
            # ⭐ MCP 的"工具执行失败"**不是**异常, 而是 isError 标志的正常返回。
            #   不显式检查的话, ActionBus 会把失败当成功记成 EXECUTED ——
            #   审计里显示工单已建, 实际没建。这与"工具内部 except 掉异常"是
            #   同一类谎报的两个面: 一个把异常吞成文本, 一个把失败吞成成功。
            #   唯一可靠的判据就是协议自带的错误标志。
            #   ⚠️ 字段名跨版本不同: mcp 1.x 是 isError, 2.x 的 pydantic 模型
            #   是 is_error。只查一个会在另一个版本上静默漏判 —— 那正是这里
            #   第一次写成 isError 时的后果(6 条测试里唯一那条红的根因)。
            if getattr(result, "is_error", None) or getattr(result, "isError", None):
                detail = _format_tool_result(_parse_mcp_result(result))
                raise RuntimeError(f"MCP 工具 {tool_name} 执行失败: {detail}")
            return _parse_mcp_result(result)


def _schema_to_args_model(tool_name: str, schema: dict) -> type[BaseModel]:
    """
    MCP 工具的 JSON Schema → pydantic 动态模型 (StructuredTool 的 args_schema)

    JSON Schema 的 properties/required 是工具参数的"协议级"描述 —
    转成 pydantic 模型后, LangChain 的 bind_tools 能把它再转回
    function calling schema, 且 LLM 传入的参数受类型校验。
    """
    props = schema.get("properties", {}) or {}
    required = set(schema.get("required", []) or [])
    fields: dict[str, tuple] = {}
    for name, spec in props.items():
        py_type = _JSON_TYPE_MAP.get((spec or {}).get("type"), str)
        desc = (spec or {}).get("description", None)
        if name in required:
            fields[name] = (py_type, Field(..., description=desc))
        else:
            fields[name] = ((py_type | None), Field(default=None, description=desc))
    if not fields:
        # 无参工具: 给一个显式空参模型 (create_model 不接受空 fields)
        fields["unused"] = (bool, Field(default=False, description="placeholder"))
    safe_name = "".join(c for c in tool_name if c.isalnum() or c == "_") or "McpTool"
    return create_model(f"{safe_name}_Args", **fields)


def _format_tool_result(results: list[dict]) -> str:
    """把 MCP 工具返回的 content 列表聚合成文本 (给 LLM 看)"""
    if not results:
        return "(工具无返回内容)"
    parts = []
    for r in results:
        title = r.get("title") or ""
        text = r.get("content") or ""
        parts.append(f"{title}\n{text}" if title else text)
    return "\n\n".join(parts)


def make_server_executor(config: dict) -> Callable[[str, dict], str]:
    """构造一个 (tool_name, args) -> str 的 MCP 执行器。

    ActionBus 的 executor 形状。工具包装(mcp_tools_to_langchain)与审批恢复
    驱动(actions/resume.py, 按 server_id 反查扩展源后重建执行器)共用这一个
    工厂 —— 执行语义只有一份, 复制一份迟早漂移。
    """

    def _exec(tool_name: str, args: dict) -> str:
        # ⚠️ 不吞异常: 失败让 ActionBus 记 FAILED(渲染成成功文本的那类谎报,
        #   根因都在"执行器边界把异常变成了返回值")。
        return _format_tool_result(asyncio.run(call_mcp_tool(config, tool_name, args)))

    return _exec


def mcp_tools_to_langchain(config: dict, server_label: str = "mcp") -> list:
    """
    把 MCP 服务器的全部工具转为 LangChain BaseTool 列表

    - 同步入口 (内部 asyncio.run), 失败优雅降级为 [] — 单个 MCP 服务器
      掉线不应拖垮整个 agent 的工具注册
    - 产出的是 StructuredTool: args_schema 来自 MCP inputSchema (协议级
      类型信息), LLM 调用时参数受 pydantic 校验
    - 工具命名: mcp_{server}_{tool} — 命名空间隔离, 避免多个服务器的
      同名工具互相覆盖

    ⭐ Slice 5b: 工具的 func **不再直接调 MCP**, 而是转发到 ActionBus。
      风险档位取自 config["risk"]; 未声明时由 risk.normalize_risk 降级为
      DESTRUCTIVE(等审批)。**不再持有任何传输层细节** —— MCP 调用只存在于
      _executor 内部, 而它只能被 ActionBus 调用。
      ⚠️ 无任务上下文(require_action_context 抛错)时宁可失败也不执行:
        否则这个动作在 task_actions 里没有归属, 事后查不出是谁干的。
    """
    try:
        descriptors = asyncio.run(list_mcp_tools(config))
    except Exception:
        return []

    from langchain_core.tools import StructuredTool

    def _executor(tool_name: str, args: dict) -> str:
        """真正的 MCP 执行器。**不吞异常** —— 让 ActionBus 记 FAILED。

        曾经在这里 except 掉并返回错误字符串, 后果是总线把失败的动作记成
        EXECUTED(result 是那句错误文本), 审计里看不出它其实没跑成。
        """
        return make_server_executor(config)(tool_name, args)

    async def _aexecutor(tool_name: str, args: dict) -> str:
        return _format_tool_result(await call_mcp_tool(config, tool_name, args))

    def _build(desc: dict):
        from app.actions.bus import (
            ActionBus,
            ActionRequest,
            render_outcome,
            require_action_context,
        )

        tool_name = desc["name"]
        args_model = _schema_to_args_model(tool_name, desc.get("input_schema") or {})

        def _request(kwargs: dict):
            ctx = require_action_context()
            return ActionRequest(
                task_id=ctx.task_id,
                step_index=ctx.step_index,
                server_id=server_label,
                tool_name=tool_name,
                args=dict(kwargs),
                declared_risk=config.get("risk"),
                requested_by=ctx.requested_by,
                task_status=ctx.task_status,
                approved_by=ctx.approved_by,
            )

        def _render_or_raise(outcome):
            """失败必须以**异常**穿透边界, 不能渲染成文本。

            ⚠️ 这里踩过一次很隐蔽的坑: 直接 `return render_outcome(...)` 时,
               总线已经正确记了 FAILED, 但渲染把它变成了一段"描述失败的
               文本"正常返回 —— 于是总线**自己的调用方**(Agent)看到的是
               "工具成功执行了, 结果是[动作失败]..."。
               审计与实际行为就此分叉: 账本说失败, Agent 以为成功。
               这与 P0 修掉的"工具内部 except 掉异常"是同一类谎报的第三种
               形态 —— 异常被吞成文本、失败被吞成成功、现在又来了"失败被
               渲染成成功文本"。所以判断必须在**渲染之前**。
            """
            if outcome.status == "FAILED":
                raise RuntimeError(outcome.error or outcome.reason)
            return render_outcome(outcome)

        def _call(**kwargs):
            bus = ActionBus(executor=lambda t, a: _executor(t, a))
            return _render_or_raise(bus.invoke(_request(kwargs)))

        async def _acall(**kwargs):
            bus = ActionBus(executor=lambda t, a: _aexecutor(t, a))
            return _render_or_raise(bus.invoke(_request(kwargs)))

        return StructuredTool.from_function(
            func=_call,
            coroutine=_acall,
            name=f"mcp_{server_label}_{tool_name}",
            description=desc.get("description") or f"MCP tool {tool_name}",
            args_schema=args_model,
        )

    return [_build(d) for d in descriptors]
