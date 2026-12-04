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
import hashlib
import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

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
      url: str (SSE 模式必填, e.g. http://localhost:3100/sse)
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
    assert isinstance(cmd, str), "command 必须是字符串 (config 脏数据)"

    params = StdioServerParameters(
        command=cmd,
        args=config.get('args', []),
        env=config.get('env'),
    )
    # ⭐⭐ stdio 检索路径也要有**客户端超时**（2026-12-04 P0）: 本分支原来
    #   **一个上限都没有** ⇒ 一个挂死的 MCP server 会让**检索**这一段也挂到永远
    #   (SSE 分支有 httpx 的 30s 上限)。只读调用 ⇒ 文案用 `_read_timeout_error`
    #   (没有"可能已生效 / 勿重试"那句, 只读调用本来就没副作用)。
    timeout_s = _stdio_timeout(config, default=DEFAULT_READ_TIMEOUT)
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                try:
                    await asyncio.wait_for(session.initialize(), timeout=timeout_s)
                except TimeoutError as exc:
                    raise RuntimeError(_read_timeout_error("initialize", timeout_s)) from exc
                tool_name = config.get('tool_name', 'search')
                tool_args = config.get('tool_args') or {'query': query}
                try:
                    result = await asyncio.wait_for(
                        session.call_tool(tool_name, tool_args),
                        timeout=timeout_s,
                    )
                except TimeoutError as exc:
                    raise RuntimeError(_read_timeout_error(tool_name, timeout_s)) from exc
                # ⚠️⭐ 失败标志必须在这里查(与 call_mcp_tool / SSE 路径同款)。
                #   MCP 的"工具执行失败"**不是**异常, 而是 is_error/isError 标志的
                #   正常返回 —— 不查就等于把失败当成功返回。
                #   本次实测: 内置 demo server 根本没有 search 工具, server 返回
                #   is_error("Unknown tool: search"), 而这条路径**原样当成 1 条
                #   检索结果**返回 → 拓展页「测试」显示"成功, 1 条结果", 真相是失败;
                #   更糟的是它进了第五路召回的 RRF 融合, 把一句错误文本当知识喂给 LLM。
                #   查不到就抛, 让调用方按"该源失败"降级(第五路有 per-source 异常兜底)。
                _raise_if_tool_failed(result, tool_name)
                return _parse_mcp_result(result)
    except ExceptionGroup as eg:
        # ⚠️ MCP SDK 的 stdio_client 把整段会话包在 TaskGroup 里, 于是**任何**
        #   异常(含上面那句"工具执行失败")在离开 async with 时都会被重包成
        #   ExceptionGroup —— 上层看到的 str(exc) 是
        #   "unhandled errors in a TaskGroup (1 sub-exception)", 真因在叶子上。
        #   第五路召回的告警与审计表的 error 字段都会写这串天书, 排障时
        #   既看不出"是工具失败"也看不出"是 server 没起来"。这里摊平一次。
        _reraise_flattened(eg)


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
    contents = (
        getattr(result, 'content', None)
        or (result.get('content') if isinstance(result, dict) else [])
        or []
    )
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


def _raise_if_tool_failed(result: Any, tool_name: str) -> None:
    """MCP 工具执行失败 → 抛异常(不返回"假结果")。

    ⭐ MCP 协议的"工具执行失败"**不是** JSON-RPC error, 也不是 Python 异常,
      而是 result 上的 isError(1.x) / is_error(2.x) 标志的**正常返回**。
      不显式检查的后果有两层:
        - 动作路径: ActionBus 把失败记成 EXECUTED —— 审计说工单建了, 实际没建;
        - 检索路径: 失败文本被当成一条检索结果, 进 RRF 融合后当知识喂给 LLM。

    ⚠️ 字段名跨版本不同(1.x=isError, 2.x=is_error), **两个都要查** ——
      只查一个会在另一个版本上静默漏判。
    ⚠️ 失败判定必须在任何"渲染/解析成成功结果"**之前**做: 先解析再判断,
      失败内容已经被当成正常内容处理过了。
    """
    if getattr(result, "is_error", None) or getattr(result, "isError", None):
        # ⚠️ 只取**正文**, 不带 _parse_mcp_result 合成出来的 "Result 1" 标题 ——
        #   那是给检索结果用的占位标题, 混进错误文案就成了噪声
        #   ("MCP 工具 search 执行失败: Result 1\nUnknown tool: search")。
        #   错误文案要能直接读: "Unknown tool: search"。
        texts = [
            (item.get("content") or "").strip()
            for item in _parse_mcp_result(result)
        ]
        texts = [t for t in texts if t]
        detail = " / ".join(texts) or "(工具无返回内容)"
        raise RuntimeError(f"MCP 工具 {tool_name} 执行失败: {detail}")


# ============================================================
# ⭐ 能力探测: 这个 MCP server 到底是不是"检索源"?
# ============================================================
#
# 背景 (2026-10-20 浏览器级回归实测):
#   第五路召回 (扩展源) 每次检索都会给**每个** MCP server 调一次
#   `search` 工具。而内置的 6 个业务型 server (hr/finance/sales/ops/
#   workspace/shell) 根本没有 `search` 这个工具 —— 它们提供的是
#   `query_employee_profile` / `submit_reimbursement` / `bash` 这类
#   **行动**工具。实测每次检索白跑 6 个子进程(每个 ~1.2s, 合计 ~7s),
#   成功率恒 0, 而且每次都返回 "Unknown tool: search"。
#
# ⭐ 关键的成本认知 (实测, 别猜):
#   tools/list ≈ 1.2s/server, 直接调不存在的工具 ≈ 1.2s/server ——
#   **两者几乎一样**。也就是说成本全在"**拉起子进程**"这一层, 不在
#   失败的工具调用上。所以"在同一个 session 里先 list 再 call"**省不了时间**,
#   只有**缓存**能省 —— 于是工具列表必须缓存, 且要被"注册中心发现"与
#   "第五路能力探测"**共享同一份**。
#
# 判据必须是**通用**的: 将来新加一个 server 不该改代码。

#: 工具名/描述里出现这些词 → 语义上"像检索"
_RETRIEVAL_NAME_HINTS = (
    "search", "query", "retrieve", "lookup", "find", "grep",
    "搜索", "检索", "查询", "查找",
)

#: 入参里出现这些名字的形参 → 它接受一段**自由文本**查询
_QUERY_PARAM_HINTS = (
    "query", "q", "keyword", "keywords", "text", "question", "search",
    "搜索词", "关键词", "查询",
)


def _looks_like_retrieval(name: str, description: str) -> bool:
    """工具名/描述带不带检索语义。"""
    text = f"{name or ''} {description or ''}".lower()
    return any(hint in text for hint in _RETRIEVAL_NAME_HINTS)


def _has_text_query_param(schema: dict) -> bool:
    """入参里有没有一个**自由文本查询**参数。"""
    props = (schema or {}).get("properties") or {}
    if not isinstance(props, dict):
        return False
    for pname in props:
        low = str(pname).lower()
        if any(hint == low or hint in low for hint in _QUERY_PARAM_HINTS):
            return True
    return False


def is_retrieval_tool(descriptor: dict) -> bool:
    """这个工具能不能当"检索源"用?

    判据两条, **缺一不可**:

    1. 名字/描述带检索语义 (search / query / retrieve / lookup / find /
       grep / 搜索 / 检索 / 查询 / 查找)
    2. 入参里有一个**自由文本查询参数** (query / q / keyword / text /
       question / 搜索词 …) —— 因为第五路永远是用
       ``{"query": <用户问题>}`` 去调的。

    ⭐ 为什么第 2 条不能省: 只看名字会把 ``query_employee_profile(name)`` /
       ``query_kpi(month, metric)`` 这类**业务参数化查询**误判成检索工具 ——
       它们名字里带 query, 但要的是一个姓名/月份, 不是一段自然语言问题。
       调过去必然参数不匹配, 于是"能力探测"反而制造了新的失败。
       (实测 6 个内置 server 全部带 query 字样, 却没有一个是检索源。)
    """
    if not _looks_like_retrieval(
        descriptor.get("name", ""), descriptor.get("description", "")
    ):
        return False
    return _has_text_query_param(descriptor.get("input_schema") or {})


def pick_retrieval_tool(descriptors: list[dict]) -> str | None:
    """从 server 暴露的工具里挑出**检索工具**; 没有就返回 None(= 它不是检索源)。

    ⭐ 这里只管**自动识别**。"操作者显式配了 tool_name" 那条路不走这里 ——
      显式配置是**声明**, 它的对错该由真正的调用去报(服务器会回
      "Unknown tool: xxx"), 而不是在这里被悄悄降级成"不是检索源" ——
      那会把配置错误藏起来, 操作者只会看到"搜不到"。
      (策略层在 `app/api/extensions._resolve_retrieval_tool`。)
    """
    for d in descriptors or []:
        if is_retrieval_tool(d):
            return d.get("name", "")
    return None


# ============================================================
# 工具列表缓存 (tools/list 会拉起子进程, 必须缓存)
# ============================================================

_TOOL_LIST_CACHE: dict[str, tuple[float, list[dict]]] = {}
_TOOL_LIST_CACHE_LOCK = threading.Lock()


def _tool_list_cache_key(config: dict) -> str:
    """缓存键 = **连接参数**的指纹。

    只用连接参数(不把 risk/employee_id 之类算进去): 工具列表只取决于
    "连到哪个 server", 与"这条扩展源绑给谁、风险档多少"无关。
    """
    payload = json.dumps(
        {
            "transport": (config or {}).get("transport", "stdio"),
            "command": (config or {}).get("command"),
            "args": (config or {}).get("args") or [],
            "url": (config or {}).get("url"),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def clear_tool_list_cache() -> None:
    """清空工具列表缓存(测试隔离 / 配置变更后显式失效)。"""
    with _TOOL_LIST_CACHE_LOCK:
        _TOOL_LIST_CACHE.clear()


async def list_mcp_tools_cached(config: dict, ttl: float | None = None) -> list[dict]:
    """带缓存的 tools/list。

    ⚠️ 为什么必须有缓存: 能力探测本身就要 tools/list, 而 stdio 的
      tools/list 会**拉起一个子进程**(实测 ~1.2s/server)。不缓存的话
      "探测"和"直接调"花的时间一样多 —— 探测就没有意义了(实测数据:
      两者都是 ~1.2s)。

    缓存由"注册中心发现"(:func:`mcp_tools_to_langchain`)与"第五路能力探测"
    **共享** —— 一次发现, 两处用, 于是每轮对话的 6 次子进程拉起也一并省掉。

    拓展页的「测试」按钮走 :func:`probe_mcp_server` 的**不缓存**路径 ——
    用户点它就是要看此刻的真实状态, 不能拿 5 分钟前的缓存糊弄。
    """
    if ttl is None:
        from app.config import settings
        ttl = float(settings.MCP_TOOL_DISCOVERY_TTL)
    key = _tool_list_cache_key(config)
    now = time.monotonic()
    with _TOOL_LIST_CACHE_LOCK:
        hit = _TOOL_LIST_CACHE.get(key)
        if hit is not None and (now - hit[0]) < ttl:
            return hit[1]
    descriptors = await list_mcp_tools(config)
    with _TOOL_LIST_CACHE_LOCK:
        _TOOL_LIST_CACHE[key] = (time.monotonic(), descriptors)
    return descriptors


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
#: ⭐⭐ stdio 传输的**动作**超时(秒) —— 2026-12-04 P0 补上。
#:   ⚠️ SSE/HTTP 分支那个 300s **不适用到 stdio**: 300s 是 httpx 的客户端
#:     超时; stdio 分支原来**一个上限都没有** ⇒ 一个挂死的 MCP server 会让
#:     这条请求挂到永远(生产内置的 6 个 MCP server 全是 stdio)。
#:   取 60s 的依据(可复算):
#:       规则 = clamp(实测写操作 p99 × 3, 下限 = 单轮预算 30s, 上限 = 总预算 60s)
#:       本地 demo stdio|WRITE p99 = 2.037s ⇒ ×3 = 6.1s < 下界 30s ⇒ 取上界 60s
#:   ⚠️ 60s 是「从没有上限改成有上限」的**保守值**, **不是**数据最优值 ——
#:     生产写操作 p99 目前**未采到样本**。别把它写成「实测证明 60s 够用」。
#:   ⚠️ 失效条件: 生产写操作 p99 > 20s 时这条规则不可行 ⇒ 届时总预算本身要重评。
DEFAULT_STDIO_ACTION_TIMEOUT: float = 60.0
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


def _stdio_timeout(config: dict, *, default: float) -> float:
    """stdio 传输的读超时。语义与 `_http_timeout` 的 read **同款**:
    `config["timeout"]` 可覆盖, 非法值回退默认, 上限 `MAX_TIMEOUT`。

    ⚠️ 为什么单独一个函数(而不是直接 `_coerce_timeout(config.get('timeout'), default)`):
      stdio 有**三个**调用点(动作 / 检索 / 工具发现), 各自的默认不同
      (60s / 30s / 30s) ⇒ 默认值必须由调用点**显式**给出, 不能藏进一个常量里
      —— 否则"哪个调用点用哪个上限"这件事就没人看得见了。
    """
    return _coerce_timeout(config.get('timeout'), default)


def _read_timeout_error(tool_name: str, seconds: float) -> str:
    """stdio **只读**调用超时的文案(检索 / 工具发现)。

    ⚠️ 与 `action_timeout_error` **刻意不同**: 只读调用没有副作用 ⇒
      不需要"可能已生效 / 勿重试"那句警告(那句话放在只读调用上会误导操作者)。
      动作路径**必须**用 `action_timeout_error` —— 两条传输同语义。
    """
    return (
        f"MCP 只读调用 `{tool_name}` 超过 {seconds:g}s 未返回"
        "(只读调用, 未产生副作用)"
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
    assert isinstance(cmd, str), "command 必须是字符串 (config 脏数据)"

    params = StdioServerParameters(
        command=cmd, args=config.get('args', []), env=config.get('env'),
    )
    # ⚠️ 工具发现(stdio)也要有上限（2026-12-04 P0）: 原来**一个上限都没有** ——
    #   一个"起得来但不回话"的 server 会让**工具装配**挂到永远
    #   (SSE 分支有 httpx 的 30s 上限)。只读枚举 ⇒ 用 `_read_timeout_error`。
    timeout_s = _stdio_timeout(config, default=DEFAULT_READ_TIMEOUT)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            try:
                await asyncio.wait_for(session.initialize(), timeout=timeout_s)
                tools = await asyncio.wait_for(session.list_tools(), timeout=timeout_s)
            except TimeoutError as exc:
                raise RuntimeError(_read_timeout_error("tools/list", timeout_s)) from exc
            return [
                {"name": t.name,
                 "description": t.description or "",
                 "input_schema": _tool_input_schema(t)}
                for t in tools.tools
            ]


def _leaf_exceptions(exc: BaseException) -> list[BaseException]:
    """摊平 ExceptionGroup, 返回叶子异常列表(按出现顺序, 不去重)。"""
    if isinstance(exc, BaseExceptionGroup):
        out: list[BaseException] = []
        for sub in exc.exceptions:
            out.extend(_leaf_exceptions(sub))
        return out
    return [exc]


def _describe_error(exc: BaseException) -> str:
    """把异常摊平成**人话**: ExceptionGroup 取叶子, 其余取类型+消息。

    ⭐ 为什么需要: MCP SDK 的 stdio_client 把子进程启动/通信失败包成
    ExceptionGroup(ExceptionGroup(MCPError: Connection closed))。直接 str(exc)
    出来的是 "unhandled errors in a TaskGroup (1 sub-exception)" ——
    用户在拓展页看到这句, 既不知道是路径错了还是 server 崩了, 也没法处置。
    真因永远在叶子上, 所以取叶子。
    """
    leaves = _leaf_exceptions(exc)
    uniq = list(dict.fromkeys(f"{type(e).__name__}: {e}" for e in leaves))
    return "; ".join(uniq)


def _reraise_flattened(exc: BaseException) -> NoReturn:  # 恒抛: mypy 才知道 except 分支不返回
    """把 TaskGroup 包装的异常按"人话"重新抛出。

    - 只有一个叶子 → **原样抛那个叶子**: 它已经带着
      "MCP 工具 X 执行失败: <真因>"这种成型文案, 再包一层只会变成
      "RuntimeError: RuntimeError: ..."(双重前缀, 更难读)。
    - 多个叶子 → 合成一条 RuntimeError(各叶子的类型+消息)。
    """
    leaves = _leaf_exceptions(exc)
    if len(leaves) == 1:
        raise leaves[0] from exc
    raise RuntimeError(_describe_error(exc)) from exc


def _stdio_script_missing(config: dict) -> str | None:
    """stdio 模式: 脚本文件不存在时给出**具体**原因, 而不是"Connection closed"。

    返回缺失的路径, 存在(或不是脚本路径)时返回 None。
    ⚠️ 只在 args[0] 明确是 .py/.js 这类脚本文件时判断 ——
       裸命令(如 "npx")没有可校验的路径, 不能瞎猜。
    """
    if config.get("transport", "stdio") != "stdio":
        return None
    args = config.get("args") or []
    if not args:
        return None
    first = str(args[0])
    if not first.lower().endswith((".py", ".js", ".mjs", ".cjs")):
        return None
    if Path(first).exists():
        return None
    return first


async def probe_mcp_server(config: dict) -> dict:
    """MCP server 探活: 只发 tools/list, **不发任何副作用**。

    ⭐ 为什么探活要走 tools/list 而不是"调一个工具试试":
      拓展页的「测试」按钮如果真去调工具, 调到的可能是 `submit_reimbursement`
      这种**会写业务数据**的工具 —— 一个"看看这个源通不通"的动作,
      绝不能有副作用。tools/list 是协议自带的只读枚举, 正好够回答
      "这个 server 活着吗? 它到底提供哪些工具?"。

    返回: {"ok": bool, "tools": [name, ...], "error": str | None}
      - ok=False 时 error 是**人话**(含异常类型), 不是空串 ——
        拓展页要把它显示出来, 空串等于没探。
    """
    missing = _stdio_script_missing(config)
    if missing:
        return {
            "ok": False,
            "tools": [],
            "error": f"脚本不存在: {missing}",
        }
    try:
        descriptors = await list_mcp_tools(config)
    except Exception as exc:  # noqa: BLE001 - 探活失败是结论, 不是异常
        return {
            "ok": False,
            "tools": [],
            "error": _describe_error(exc),
        }
    return {
        "ok": True,
        "tools": [d.get("name", "") for d in descriptors],
        "error": None,
    }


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

    _cmd = config.get('command')
    assert isinstance(_cmd, str), "stdio 模式需要字符串 command 字段 (config 脏数据)"
    params = StdioServerParameters(
        command=_cmd,
        args=config.get('args', []),
        env=config.get('env'),
    )
    # ⭐⭐ stdio 传输的**客户端超时**（2026-12-04 P0）: 本分支原来**一个上限都没有**
    #   ⇒ 一个挂死的 MCP server 会让这条请求挂到永远(SSE 分支有 httpx 超时)。
    #   ⚠️ 语义与 SSE 分支**同款**: 超时抛 action_timeout_error
    #     (可能已生效 / 勿重试) —— 两条传输的这句话必须一致。
    timeout_s = _stdio_timeout(config, default=DEFAULT_STDIO_ACTION_TIMEOUT)
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                # 握手也要有上限: server 起来了却不回 initialize, 同样是挂死。
                try:
                    await asyncio.wait_for(session.initialize(), timeout=timeout_s)
                except TimeoutError as exc:
                    raise RuntimeError(action_timeout_error(tool_name, timeout_s)) from exc
                try:
                    result = await asyncio.wait_for(
                        session.call_tool(tool_name, tool_args),
                        timeout=timeout_s,
                    )
                except TimeoutError as exc:
                    # ⚠️ 换掉裸 TimeoutError: 操作者看到"超时"会当成"没执行"
                    #   而直接重试 ⇒ 不可逆动作于是执行两次(server 可能已落库)。
                    raise RuntimeError(action_timeout_error(tool_name, timeout_s)) from exc
                # ⭐ MCP 的"工具执行失败"**不是**异常, 而是 isError 标志的正常返回。
                #   不显式检查的话, ActionBus 会把失败当成功记成 EXECUTED ——
                #   审计里显示工单已建, 实际没建。这与"工具内部 except 掉异常"是
                #   同一类谎报的两个面: 一个把异常吞成文本, 一个把失败吞成成功。
                #   唯一可靠的判据就是协议自带的错误标志。
                #   ⚠️ 字段名跨版本不同: mcp 1.x 是 isError, 2.x 的 pydantic 模型
                #   是 is_error。只查一个会在另一个版本上静默漏判 —— 那正是这里
                #   第一次写成 isError 时的后果(6 条测试里唯一那条红的根因)。
                #   ⚠️ 判定收敛到 _raise_if_tool_failed: 检索路径与动作路径必须
                #   **同一份**语义 —— 两处各写一遍, 迟早有一处漏改(本次实测: 检索
                #   路径就漏了, 于是失败被当成"1 条成功结果")。
                _raise_if_tool_failed(result, tool_name)
                return _parse_mcp_result(result)
    except ExceptionGroup as eg:
        # ⚠️ 同 _search_stdio: SDK 把会话包在 TaskGroup 里, 异常会被重包成
        #   ExceptionGroup, 审计表的 error 字段会存成
        #   "unhandled errors in a TaskGroup (1 sub-exception)" —— 事后复盘的人
        #   既看不出是工具失败还是 server 没起来, 也没法判断该不该重试。
        #   ⚠️ 这里**不**改写已成型的错误语义: 上面 SSE 分支的
        #   action_timeout_error("可能已生效 / 勿重试") 不走这里(那是 httpx 超时,
        #   不是 TaskGroup 包装), 不会被摊平掉警告。
        _reraise_flattened(eg)


def _schema_to_args_model(tool_name: str, schema: dict) -> type[BaseModel]:
    """
    MCP 工具的 JSON Schema → pydantic 动态模型 (StructuredTool 的 args_schema)

    JSON Schema 的 properties/required 是工具参数的"协议级"描述 —
    转成 pydantic 模型后, LangChain 的 bind_tools 能把它再转回
    function calling schema, 且 LLM 传入的参数受类型校验。
    """
    props = schema.get("properties", {}) or {}
    required = set(schema.get("required", []) or [])
    # ⭐ 值类型 Any: create_model 的 **fields 是动态 kwargs 签名
    fields: dict[str, Any] = {}
    for name, spec in props.items():
        py_type = _JSON_TYPE_MAP.get((spec or {}).get("type") or "", str)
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
        # ⭐ 用**带缓存**的发现: tools/list 会拉起子进程(实测 ~1.2s/server),
        #   6 个内置 server ≈ 7s/次。注册中心每轮对话都要发现一次, 而
        #   第五路的能力探测也要发现 —— 共用同一份缓存, 一次发现两处用。
        descriptors = asyncio.run(list_mcp_tools_cached(config))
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

        def _await_coro_in_new_loop(coro):
            """把协程**跑完**并返回结果 —— 给同步总线当执行器用。

            ⭐⭐ 真 bug 修复 (2026-11-06, mypy [return-value] 揪出):
              `_acall` 曾把 `_aexecutor(t, a)` 这个**未 await 的协程对象**直接
              当 executor 返回值交给同步总线 ⇒ outcome.result 是 coroutine,
              渲染层把它字符串化 ⇒ 异步工具路径(StructuredTool.coroutine,
              即 LangGraph ainvoke 下的工具调用)拿到的是"<coroutine ...>"
              一类的垃圾, 而总线账本记 EXECUTED —— 审计与实际再次分叉。
              既有测试全是同步路径(func=_call), 这个洞从未被跑到。

              为什么不直接 asyncio.run: 工具调用发生在 LangGraph 的**运行中
              事件循环**上, asyncio.run 会炸 "loop already running" ⇒
              协程投递到**独立线程的新循环**里执行 (与 graph_rag 第五路
              跑在 worker 线程独立 loop 是同一族手法)。总线全部闸门/幂等/
              审计照走同步路径, 唯一收口点不变。
            """
            import concurrent.futures

            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return asyncio.run(coro)  # 宿主无循环: 直接跑
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, coro).result()

        async def _acall(**kwargs):
            bus = ActionBus(executor=lambda t, a: _await_coro_in_new_loop(_aexecutor(t, a)))
            return _render_or_raise(bus.invoke(_request(kwargs)))

        return StructuredTool.from_function(
            func=_call,
            coroutine=_acall,
            name=f"mcp_{server_label}_{tool_name}",
            description=desc.get("description") or f"MCP tool {tool_name}",
            args_schema=args_model,
        )

    return [_build(d) for d in descriptors]
