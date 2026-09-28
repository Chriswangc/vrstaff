"""
================================================================
模块名: tests/learn_l1/test_l1_02_lcel.py
作用: L1.02 LCEL 链式测试
级别: L1 单元测试
对应 SPEC: TDD 测试规范 — L1.02 seam

测试目标(red → green):
  - build_lcel_chain() 返回 Runnable 实例
  - run_chain() 支持 sync 模式返回字符串
  - run_chain() 支持 stream 模式返回迭代器
  - LCEL 表达式 prompt | model | parser 工作正常
================================================================
"""

import pytest


class TestBuildLCELChain:
    """Seam 1: build_lcel_chain() -> Runnable[dict, str]"""

    def test_returns_runnable_instance(self):
        """RED → GREEN: 应返回 Runnable 实例"""
        from app.learn.l1_langchain_basics.l1_02_lcel_basics import build_lcel_chain

        chain = build_lcel_chain()
        # Runnable 协议: 有 invoke/stream/ainvoke 方法
        assert hasattr(chain, "invoke")
        assert hasattr(chain, "stream")
        assert hasattr(chain, "ainvoke")

    def test_chain_invoke_returns_string(self, mock_llm_with_text_response):
        """LCEL 链 invoke 应该返回字符串"""
        from app.learn.l1_langchain_basics.l1_02_lcel_basics import (
            build_lcel_chain,
        )

        import app.learn.l1_langchain_basics.l1_02_lcel_basics as module
        module.get_chat_model = lambda: mock_llm_with_text_response

        chain = build_lcel_chain()
        result = chain.invoke({"question": "支付网关"})
        assert isinstance(result, str)


class TestRunChain:
    """Seam 2: run_chain(input_dict, *, mode) -> str | AsyncIterator[str]"""

    def test_sync_mode_returns_string(self, mock_llm_with_text_response):
        """sync 模式应该返回字符串"""
        from app.learn.l1_langchain_basics.l1_02_lcel_basics import run_chain

        import app.learn.l1_langchain_basics.l1_02_lcel_basics as module
        module.get_chat_model = lambda: mock_llm_with_text_response

        result = run_chain({"question": "测试"}, mode="sync")
        assert isinstance(result, str)

    def test_stream_mode_returns_iterator(self, mock_llm_with_text_response):
        """stream 模式应该返回迭代器"""
        from app.learn.l1_langchain_basics.l1_02_lcel_basics import run_chain

        import app.learn.l1_langchain_basics.l1_02_lcel_basics as module
        module.get_chat_model = lambda: mock_llm_with_text_response

        result = run_chain({"question": "测试"}, mode="stream")
        # stream 模式应返回可迭代对象
        assert hasattr(result, "__iter__")

        chunks = list(result)
        assert len(chunks) > 0
        # 拼接后应是非空字符串
        combined = "".join(str(c) for c in chunks)
        assert len(combined) > 0

    def test_invalid_mode_raises(self):
        """未支持的 mode 应抛出 ValueError"""
        from app.learn.l1_langchain_basics.l1_02_lcel_basics import run_chain

        with pytest.raises(ValueError):
            run_chain({"question": "测试"}, mode="unknown")