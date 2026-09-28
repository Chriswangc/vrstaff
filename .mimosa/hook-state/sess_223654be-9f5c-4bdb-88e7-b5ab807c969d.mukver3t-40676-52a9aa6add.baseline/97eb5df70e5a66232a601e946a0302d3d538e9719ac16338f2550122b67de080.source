"""
================================================================
模块名: tests/learn_l4/test_l4_02_multi_hop.py
作用: L4.02 多跳检索测试
级别: L4 单元测试
对应 SPEC: TDD 测试规范 — L4.02 seam
================================================================
"""

import pytest


class TestDecomposeQuery:
    """Seam 1: decompose_query(query) -> list[str]"""

    def test_returns_list_of_sub_questions(self):
        """RED → GREEN: 应返回子问题列表"""
        from app.learn.l4_advanced.l4_02_multi_hop_retrieval import (
            decompose_query,
        )

        subs = decompose_query("支付网关和订单中心在退款场景的责任分工")
        assert isinstance(subs, list)
        assert len(subs) >= 2


class TestRunMultiHop:
    """Seam 2: run_multi_hop(query) -> dict"""

    def test_returns_dict_with_sub_answers(self):
        """应返回 sub_questions + sub_answers + merged"""
        from app.learn.l4_advanced.l4_02_multi_hop_retrieval import (
            run_multi_hop,
        )

        result = run_multi_hop("对比支付网关和订单中心")
        assert "sub_questions" in result
        assert "sub_answers" in result
        assert "merged" in result