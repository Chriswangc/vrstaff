"""
================================================================
模块名: tests/learn_l3/test_l3_02_react.py
作用: L3.02 ReAct 智能体测试
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.02 seam

测试目标(red → green):
  - build_react_graph() 返回 CompiledStateGraph
  - run_react(query) 返回 {trace, final_answer} dict
  - mock tool 被调用
================================================================
"""

import pytest


class TestBuildReactGraph:
    """Seam 1: build_react_graph()"""

    def test_returns_compiled_graph(self, all_mock_tools, mock_llm_with_tool_call):
        """RED → GREEN: 应返回编译后的图"""
        from app.learn.l3_single_agent.l3_02_react_agent import (
            build_react_graph,
        )

        # monkeypatch get_llm to return mock
        import app.learn.l3_single_agent.l3_02_react_agent as module
        module.get_llm = lambda *a, **kw: mock_llm_with_tool_call

        graph = build_react_graph(tools=all_mock_tools)
        assert hasattr(graph, "invoke")


class TestRunReact:
    """Seam 2: run_react(query) -> dict"""

    def test_returns_dict_with_final_answer(self, all_mock_tools, mock_llm_with_tool_call):
        """应返回包含 final_answer 的 dict"""
        from app.learn.l3_single_agent.l3_02_react_agent import (
            run_react,
        )

        import app.learn.l3_single_agent.l3_02_react_agent as module
        module.get_llm = lambda *a, **kw: mock_llm_with_tool_call

        result = run_react("支付网关", tools=all_mock_tools)
        assert isinstance(result, dict)
        assert "final_answer" in result

    def test_has_trace_field(self, all_mock_tools, mock_llm_with_tool_call):
        """应包含 trace 字段(思考/工具调用日志)"""
        from app.learn.l3_single_agent.l3_02_react_agent import (
            run_react,
        )

        import app.learn.l3_single_agent.l3_02_react_agent as module
        module.get_llm = lambda *a, **kw: mock_llm_with_tool_call

        result = run_react("支付网关", tools=all_mock_tools)
        assert "trace" in result
        assert isinstance(result["trace"], list)