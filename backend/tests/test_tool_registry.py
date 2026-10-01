"""
================================================================
测试: Phase 2 工具生态层 — registry 合并 + MCP 适配
对应: app/agents/tools/registry.py + app/retrieval/mcp_client.py (Phase 2 段)
================================================================
"""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: registry — builtin 工具与去重
# ============================================================

def test_registry_contains_builtin_tools():
    """registry 必须包含诊断 8 件套 + search_knowledge_tool"""
    from app.agents.tools.registry import get_registry

    tools = get_registry(include_mcp=False)
    names = {t.name for t in tools}
    assert "search_knowledge_tool" in names
    assert "search_kb_tool" in names
    assert "query_db_tool" in names
    assert "conclude_tool" in names
    assert len(tools) >= 9


def test_registry_builtin_wins_on_name_conflict():
    """同名工具: builtin 优先, MCP 工具不覆盖本地实现"""
    from unittest.mock import MagicMock

    from app.agents.tools.registry import get_registry

    fake_mcp_tool = MagicMock()
    fake_mcp_tool.name = "search_kb_tool"  # 与 builtin 同名
    fake_mcp_tool.description = "mcp fake"

    with patch("app.agents.tools.registry.mcp_tools", return_value=[fake_mcp_tool]):
        tools = get_registry(include_mcp=True)

    by_name = {t.name: t for t in tools}
    assert by_name["search_kb_tool"].description != "mcp fake"


def test_search_knowledge_tool_formats_results():
    """search_knowledge_tool 应把 hybrid_retrieve 的 merged 格式化为文本"""
    from app.agents.tools.registry import search_knowledge_tool

    fake = {
        "merged": [
            {"content": "支付网关配置说明", "source": "kb://docs/gateway", "score": 0.9},
            {"content": "回调地址设置", "source": "kb://docs/callback", "score": 0.8},
        ],
    }
    with patch("app.retrieval.graph_rag.hybrid_retrieve", return_value=fake):
        out = search_knowledge_tool.invoke({"query": "支付网关"})

    assert "支付网关配置说明" in out
    assert "kb://docs/gateway" in out
    assert "[1]" in out and "[2]" in out


def test_search_knowledge_tool_empty_kb():
    """检索为空 → 返回 KB_EMPTY 标记 (agent 可识别的信号)"""
    from app.agents.tools.registry import search_knowledge_tool

    with patch("app.retrieval.graph_rag.hybrid_retrieve", return_value={"merged": []}):
        out = search_knowledge_tool.invoke({"query": "不存在的东西"})

    assert "[KB_EMPTY]" in out


def test_search_knowledge_tool_error_degrades():
    """检索链路异常 → 返回错误标记而非抛异常 (工具永不炸)"""
    from app.agents.tools.registry import search_knowledge_tool

    with patch("app.retrieval.graph_rag.hybrid_retrieve", side_effect=RuntimeError("db down")):
        out = search_knowledge_tool.invoke({"query": "x"})

    assert "[检索错误]" in out
    assert "RuntimeError" in out


# ============================================================
# T2: MCP JSON Schema → pydantic args_model
# ============================================================

def test_schema_to_args_model_types_and_required():
    """JSON Schema 的类型映射 + required/optional 语义"""
    from app.retrieval.mcp_client import _schema_to_args_model

    schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "查询词"},
            "limit": {"type": "integer", "description": "条数"},
            "threshold": {"type": "number"},
            "verbose": {"type": "boolean"},
        },
        "required": ["query"],
    }
    model = _schema_to_args_model("search", schema)

    # required 字段缺失 → 校验失败
    with pytest.raises(Exception):  # noqa: B017 — pydantic 校验异常类型随版本变化, 故意宽匹配
        model(limit=5)
    # 合法参数 → 实例化成功
    inst = model(query="支付网关", limit=5)
    assert inst.query == "支付网关"
    assert inst.limit == 5
    # optional 字段默认 None
    assert inst.threshold is None
    assert inst.verbose is None


def test_schema_to_args_model_empty_schema():
    """无参工具 → 生成占位字段的空参模型 (不崩)"""
    from app.retrieval.mcp_client import _schema_to_args_model

    model = _schema_to_args_model("ping", {})
    inst = model()
    assert inst is not None


# ============================================================
# T3: mcp_tools_to_langchain — 发现/命名空间/降级
# ============================================================

def _fake_descriptors():
    return [
        {
            "name": "search",
            "description": "搜索外部知识库",
            "input_schema": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "查询词"}},
                "required": ["query"],
            },
        },
        {
            "name": "get_ticket",
            "description": "查询工单",
            "input_schema": {
                "type": "object",
                "properties": {"ticket_id": {"type": "string"}},
                "required": ["ticket_id"],
            },
        },
    ]


def test_mcp_tools_namespaced_and_typed():
    """MCP 工具 → StructuredTool: 命名空间隔离 + args_schema 生效"""
    from app.retrieval import mcp_client

    async def fake_list(config):
        return _fake_descriptors()

    with patch.object(mcp_client, "list_mcp_tools", fake_list):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_1"
        )

    assert len(tools) == 2
    names = {t.name for t in tools}
    assert names == {"mcp_ext_1_search", "mcp_ext_1_get_ticket"}

    search_tool = next(t for t in tools if t.name == "mcp_ext_1_search")
    assert "搜索外部知识库" in (search_tool.description or "")


def test_mcp_tool_invoke_calls_server():
    """调用 MCP 工具 → call_mcp_tool 被按名调用, 文本聚合输出"""
    from app.retrieval import mcp_client

    async def fake_list(config):
        return _fake_descriptors()[:1]

    async def fake_call(config, tool_name, tool_args):
        assert tool_name == "search"
        assert tool_args == {"query": "网关"}
        return [{"title": "KB1", "content": "网关配置内容"}]

    with patch.object(mcp_client, "list_mcp_tools", fake_list), \
         patch.object(mcp_client, "call_mcp_tool", fake_call):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_1"
        )
        out = tools[0].invoke({"query": "网关"})

    assert "网关配置内容" in out
    assert "KB1" in out


def test_mcp_tools_server_down_degrades_to_empty():
    """MCP 服务器不可达 → 返回空列表 (优雅降级, 不抛异常)"""
    from app.retrieval import mcp_client

    async def boom(config):
        raise RuntimeError("connection refused")

    with patch.object(mcp_client, "list_mcp_tools", boom):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_down"
        )

    assert tools == []


def test_mcp_tool_runtime_error_returns_marker_not_raise():
    """工具执行期错误 → 返回 [MCP 工具错误] 文本 (LLM 可读, 不中断)"""
    from app.retrieval import mcp_client

    async def fake_list(config):
        return _fake_descriptors()[:1]

    async def boom(config, name, args):
        raise TimeoutError("server timeout")

    with patch.object(mcp_client, "list_mcp_tools", fake_list), \
         patch.object(mcp_client, "call_mcp_tool", boom):
        tools = mcp_client.mcp_tools_to_langchain(
            {"transport": "stdio", "command": "fake"}, server_label="ext_1"
        )
        out = tools[0].invoke({"query": "x"})

    assert "[MCP 工具错误]" in out
    assert "TimeoutError" in out


def test_registry_merges_mcp_tools():
    """get_registry 应把 MCP 工具合并进注册中心 (dedupe 后)"""
    from app.agents.tools import registry as reg

    fake_tool = MagicMock()
    fake_tool.name = "mcp_ext_1_search"
    fake_tool.description = "mcp tool"

    with patch.object(reg, "mcp_tools", return_value=[fake_tool]):
        tools = reg.get_registry(include_mcp=True)

    names = {t.name for t in tools}
    assert "mcp_ext_1_search" in names
    assert "search_kb_tool" in names
