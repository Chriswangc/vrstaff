"""
================================================================
模块名: tests/learn_l3/test_l3_05_tools.py
作用: L3.05 工具工程化测试
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.05 seam

测试目标(red → green):
  - search_kb_tool 是 Tool 实例
  - get_ticket_tool 有 Pydantic args_schema
  - build_tool_registry() 返回 list[Tool]
================================================================
"""

import pytest
from langchain_core.tools import BaseTool, Tool


class TestBuildToolRegistry:
    """Seam: build_tool_registry()"""

    def test_returns_list_of_tools(self):
        """RED → GREEN: 应返回 Tool 列表(@tool 装饰器产出 BaseTool 子类)"""
        from app.learn.l3_single_agent.l3_05_tool_engineering import (
            build_tool_registry,
        )

        tools = build_tool_registry()
        assert isinstance(tools, list)
        assert all(isinstance(t, BaseTool) for t in tools)
        assert len(tools) >= 2

    def test_tools_have_names(self):
        """每个工具应有 name 属性"""
        from app.learn.l3_single_agent.l3_05_tool_engineering import (
            build_tool_registry,
        )

        tools = build_tool_registry()
        names = [t.name for t in tools]
        assert "search_kb" in names
        assert "get_ticket" in names