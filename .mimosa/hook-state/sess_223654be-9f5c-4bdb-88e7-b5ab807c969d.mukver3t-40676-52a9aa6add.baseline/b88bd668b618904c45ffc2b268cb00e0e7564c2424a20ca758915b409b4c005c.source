"""
================================================================
模块名: tests/learn_l4/test_l4_03_supervisor.py
作用: L4.03 Multi-Agent Supervisor 测试
级别: L4 单元测试
对应 SPEC: TDD 测试规范 — L4.03 seam
================================================================
"""

import pytest


class TestBuildSupervisorGraph:
    """Seam 1: build_supervisor_graph()"""

    def test_returns_compiled_graph(self):
        """RED → GREEN: 应返回编译后的图"""
        from app.learn.l4_advanced.l4_03_multi_agent_supervisor import (
            build_supervisor_graph,
        )

        graph = build_supervisor_graph()
        assert hasattr(graph, "invoke")


class TestRunSupervisor:
    """Seam 2: run_supervisor(task) -> dict"""

    def test_returns_dict_with_supervisor_decision(self):
        """应返回 supervisor_decision 字段"""
        from app.learn.l4_advanced.l4_03_multi_agent_supervisor import (
            run_supervisor,
        )

        result = run_supervisor("解析 SOP 文档并入库")
        assert "supervisor_decision" in result