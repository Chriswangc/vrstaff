"""
================================================================
模块名: tests/learn_l3/test_l3_04_self_reflect.py
作用: L3.04 Self-Reflect 范式测试
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.04 seam

测试目标(red → green):
  - run_self_reflect(question) 返回 {draft, reflections, final}
  - draft 至少有 v1(初始生成);反思后可生成 v2
================================================================
"""

import pytest


class TestRunSelfReflect:
    """Seam: run_self_reflect(question, max_revisions)"""

    def test_returns_dict_with_draft_and_reflections(self):
        """RED → GREEN: 应返回 draft/reflections/final"""
        from app.learn.l3_single_agent.l3_04_self_reflect import (
            run_self_reflect,
        )

        result = run_self_reflect("测试问题", max_revisions=2)
        assert isinstance(result, dict)
        assert "draft" in result
        assert "reflections" in result
        assert "final" in result

    def test_has_at_least_one_draft(self):
        """draft 至少有一版(v1)"""
        from app.learn.l3_single_agent.l3_04_self_reflect import (
            run_self_reflect,
        )

        result = run_self_reflect("测试问题")
        draft = result["draft"]
        assert isinstance(draft, list)
        assert len(draft) >= 1