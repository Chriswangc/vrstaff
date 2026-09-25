"""
================================================================
模块名: tests/learn_l1/test_l1_05_branch.py
作用: L1.05 RunnableBranch 条件分支测试
级别: L1 单元测试
对应 SPEC: TDD 测试规范 — L1.05 seam

测试目标(red → green):
  - build_branch_chain() 返回 Runnable 实例
  - classify_and_route(query) 根据 query 长度/关键词路由
  - 长 query 走 'complex',短 query 走 'simple'
================================================================
"""

import pytest


class TestBuildBranchChain:
    """Seam 1: build_branch_chain() -> Runnable"""

    def test_returns_runnable(self):
        """RED → GREEN: 应返回 Runnable 实例"""
        from app.learn.l1_langchain_basics.l1_05_runnable_branch import (
            build_branch_chain,
        )

        chain = build_branch_chain()
        assert hasattr(chain, "invoke")


class TestClassifyAndRoute:
    """Seam 2: classify_and_route(query) -> str"""

    def test_short_query_routes_to_simple(self, mock_llm):
        """短 query 应该走 simple 分支"""
        from app.learn.l1_langchain_basics.l1_05_runnable_branch import (
            classify_and_route,
        )

        import app.learn.l1_langchain_basics.l1_05_runnable_branch as module
        module.get_chat_model = lambda: mock_llm

        result = classify_and_route("退款")
        assert result == "simple"

    def test_long_query_routes_to_complex(self, mock_llm):
        """长 query(> 30 字符)应该走 complex 分支"""
        from app.learn.l1_langchain_basics.l1_05_runnable_branch import (
            classify_and_route,
        )

        import app.learn.l1_langchain_basics.l1_05_runnable_branch as module
        module.get_chat_model = lambda: mock_llm

        long_query = "我想了解一下支付网关的接入流程以及回调机制,还有退款处理逻辑和手续费计算规则"
        result = classify_and_route(long_query)
        assert result == "complex"

    def test_returns_string(self, mock_llm):
        """结果必须是字符串"""
        from app.learn.l1_langchain_basics.l1_05_runnable_branch import (
            classify_and_route,
        )

        import app.learn.l1_langchain_basics.l1_05_runnable_branch as module
        module.get_chat_model = lambda: mock_llm

        result = classify_and_route("支付网关有什么功能?")
        assert isinstance(result, str)