"""
================================================================
模块名: tests/learn_l3/conftest.py
作用: L3 测试共享 fixtures(mock tools / mock checkpointer)
级别: L3 测试基础设施
对应 SPEC: TDD 测试规范 — LangGraph 测试 fixtures

设计思路:
  1. mock_tools: 模拟 LangChain 工具(@tool 装饰的函数)
     → 用于测试 ReAct 是否触发工具调用
     → 用于测试 Plan-and-Solve 子任务执行
  2. mock_checkpointer: 简化版 MemorySaver
     → 用于测试 Checkpoint 持久化
  3. mock_llm: 统一的 mock LLM(可控响应序列)
================================================================
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


# ============================================================
# Mock Tools(用于 ReAct / Plan-and-Solve 测试)
# ============================================================

@pytest.fixture
def mock_tool_search_kb():
    """Mock search_kb 工具"""
    from langchain_core.tools import tool

    @tool
    def search_kb(query: str) -> str:
        """搜索企业知识库"""
        return f"Mock 检索结果:关于 {query} 的文档内容"

    return search_kb


@pytest.fixture
def mock_tool_get_ticket():
    """Mock get_ticket 工具"""
    from langchain_core.tools import tool

    @tool
    def get_ticket(ticket_id: str) -> str:
        """查询工单状态"""
        return f"Mock 工单 {ticket_id} 状态:处理中(50%)"

    return get_ticket


@pytest.fixture
def mock_tool_list_duty_roster():
    """Mock 值班表工具"""
    from langchain_core.tools import tool

    @tool
    def list_duty_roster(team: str = "all") -> str:
        """列出值班表"""
        return f"Mock 值班表(团队={team}):张三(主)/李四(副)"

    return list_duty_roster


@pytest.fixture
def all_mock_tools(mock_tool_search_kb, mock_tool_get_ticket, mock_tool_list_duty_roster):
    """所有 mock 工具列表"""
    return [mock_tool_search_kb, mock_tool_get_ticket, mock_tool_list_duty_roster]


# ============================================================
# Mock LLM(可控响应序列)
# ============================================================

@pytest.fixture
def mock_llm_with_responses():
    """Mock LLM,可设置多步响应序列"""
    llm = MagicMock()
    # ReAct 的 think_node 会走 llm.bind_tools(tools).invoke(...),
    # 让 bind_tools 返回自身, 使 .invoke 的 side_effect 对链式调用同样生效
    llm.bind_tools = MagicMock(return_value=llm)
    # 默认响应
    llm.invoke.return_value = AIMessage(content="Mock LLM 回答")
    # 设置响应序列的方法
    llm.set_responses = lambda responses: setattr(
        llm, "_responses", iter(responses)
    )
    llm.invoke = lambda *args, **kwargs: next(
        getattr(llm, "_responses", iter([AIMessage(content="默认回答")])),
        AIMessage(content="默认回答"),
    )
    return llm


@pytest.fixture
def mock_llm_with_tool_call():
    """Mock LLM,首次调用返回 tool_calls,后续返回最终答案"""
    from langchain_core.messages import AIMessage

    llm = MagicMock()
    # bind_tools 链式调用支持(见 mock_llm_with_responses 说明)
    llm.bind_tools = MagicMock(return_value=llm)
    call_count = [0]

    def invoke_side_effect(messages, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            # 第一次:决定调用工具
            return AIMessage(
                content="",
                tool_calls=[{
                    "name": "search_kb",
                    "args": {"query": "支付网关"},
                    "id": "call_1",
                }],
            )
        else:
            # 后续:基于工具结果给出最终答案
            return AIMessage(content="Mock 最终答案")

    llm.invoke.side_effect = invoke_side_effect
    return llm