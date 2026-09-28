"""
================================================================
模块名: tests/learn_l1/test_l1_04_passthrough.py
作用: L1.04 RunnablePassthrough 数据注入测试
级别: L1 单元测试
对应 SPEC: TDD 测试规范 — L1.04 seam

测试目标(red → green):
  - build_passthrough_chain() 返回 Runnable 实例
  - run_with_injected_context(query, context) 调用链后返回 dict
  - 注入的 context 字段出现在 chain 中间结果中
================================================================
"""

import pytest


class TestBuildPassthroughChain:
    """Seam 1: build_passthrough_chain() -> Runnable"""

    def test_returns_runnable(self):
        """RED → GREEN: 应返回 Runnable 实例"""
        from app.learn.l1_langchain_basics.l1_04_runnable_passthrough import (
            build_passthrough_chain,
        )

        chain = build_passthrough_chain()
        assert hasattr(chain, "invoke")


class TestRunWithInjectedContext:
    """Seam 2: run_with_injected_context(query, context) -> dict"""

    def test_returns_dict_with_answer(self, mock_llm_with_text_response):
        """RED → GREEN: 应返回包含 answer 字段的 dict"""
        from app.learn.l1_langchain_basics.l1_04_runnable_passthrough import (
            run_with_injected_context,
        )

        import app.learn.l1_langchain_basics.l1_04_runnable_passthrough as module
        module.get_chat_model = lambda: mock_llm_with_text_response

        result = run_with_injected_context(
            query="支付网关有什么功能?",
            context="支付网关是公司核心支付通道",
        )
        assert isinstance(result, dict)
        assert "answer" in result

    def test_context_passed_through_to_answer(self, mock_llm_with_text_response):
        """注入的 context 应能影响 LLM 输出(mock 验证 invoke 被调用)"""
        from app.learn.l1_langchain_basics.l1_04_runnable_passthrough import (
            run_with_injected_context,
        )

        import app.learn.l1_langchain_basics.l1_04_runnable_passthrough as module
        module.get_chat_model = lambda: mock_llm_with_text_response

        run_with_injected_context(query="Q", context="测试 context")
        # LLM 收到了包含 context 的 prompt
        assert mock_llm_with_text_response.invoke.called
        # 检查 invoke 调用时传入的 messages 包含 context
        call_args = mock_llm_with_text_response.invoke.call_args
        messages = call_args[0][0]
        full_text = " ".join(str(getattr(m, "content", m)) for m in messages)
        assert "测试 context" in full_text