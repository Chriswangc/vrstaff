"""
================================================================
模块名: tests/learn_l3/test_l3_01_state_graph.py
作用: L3.01 StateGraph 基础测试
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.01 seam

测试目标(red → green):
  - build_greeting_graph() 返回 CompiledStateGraph
  - run_greeting(name) 返回字符串问候语
  - 节点/边/END 正确连接
================================================================
"""

import pytest
from langgraph.graph import StateGraph
from typing import TypedDict


class GreetingState(TypedDict):
    """问候图的状态(测试用)"""
    name: str
    greeting: str


class TestBuildGreetingGraph:
    """Seam 1: build_greeting_graph()"""

    def test_returns_compiled_graph(self):
        """RED → GREEN: 应返回编译后的图"""
        from app.learn.l3_single_agent.l3_01_state_graph_basics import (
            build_greeting_graph,
        )

        graph = build_greeting_graph()
        # CompiledStateGraph 有 invoke 方法
        assert hasattr(graph, "invoke")
        assert hasattr(graph, "stream")


class TestRunGreeting:
    """Seam 2: run_greeting(name) -> str"""

    def test_returns_greeting_string(self):
        """RED → GREEN: 应返回问候字符串"""
        from app.learn.l3_single_agent.l3_01_state_graph_basics import (
            run_greeting,
        )

        result = run_greeting("张三")
        assert isinstance(result, str)
        assert "张三" in result or "你好" in result

    def test_greets_different_names(self):
        """不同 name 应该有不同的问候"""
        from app.learn.l3_single_agent.l3_01_state_graph_basics import (
            run_greeting,
        )

        r1 = run_greeting("Alice")
        r2 = run_greeting("Bob")
        # 两次输出应该至少有一个不同(包含不同 name)
        assert r1 != r2