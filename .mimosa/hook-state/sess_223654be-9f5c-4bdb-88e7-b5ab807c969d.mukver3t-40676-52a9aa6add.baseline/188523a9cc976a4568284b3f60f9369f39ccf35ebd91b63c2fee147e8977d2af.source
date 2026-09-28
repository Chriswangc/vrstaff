"""
================================================================
模块名: tests/learn_l3/test_l3_03_plan_solve.py
作用: L3.03 Plan-and-Solve 测试
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.03 seam

测试目标(red → green):
  - build_plan_solve_graph() 返回 CompiledStateGraph
  - run_plan_solve(task) 返回 dict(plan + verify_status)
  - plan 至少 2 步
================================================================
"""

import pytest


class TestBuildPlanSolveGraph:
    """Seam 1: build_plan_solve_graph()"""

    def test_returns_compiled_graph(self):
        """RED → GREEN: 应返回编译后的图"""
        from app.learn.l3_single_agent.l3_03_plan_and_solve import (
            build_plan_solve_graph,
        )

        graph = build_plan_solve_graph()
        assert hasattr(graph, "invoke")


class TestRunPlanSolve:
    """Seam 2: run_plan_solve(task) -> dict"""

    def test_returns_dict_with_plan_and_verify(self):
        """应返回包含 plan 和 verify_status 的 dict"""
        from app.learn.l3_single_agent.l3_03_plan_and_solve import (
            run_plan_solve,
        )

        result = run_plan_solve("申请生产数据库查询权限")
        assert isinstance(result, dict)
        assert "plan" in result
        assert "verify_status" in result

    def test_plan_has_multiple_steps(self):
        """plan 应至少 2 步"""
        from app.learn.l3_single_agent.l3_03_plan_and_solve import (
            run_plan_solve,
        )

        result = run_plan_solve("申请生产数据库查询权限")
        plan = result["plan"]
        assert isinstance(plan, list)
        assert len(plan) >= 2