"""
================================================================
模块名: tests/learn_l1/test_l1_01_chatmodel.py
作用: L1.01 ChatModel + ChatPromptTemplate 测试
级别: L1 单元测试
对应 SPEC: TDD 测试规范 — L1.01 seam

测试目标(red → green):
  - build_chat_prompt() 返回 ChatPromptTemplate,可以用 .invoke() / .format_messages()
  - invoke_simple_chain(messages) 调用 LLM 并返回字符串
  - 模板变量填充正确
================================================================
"""

import pytest
from langchain_core.prompts import ChatPromptTemplate


class TestBuildChatPrompt:
    """Seam 1: build_chat_prompt() -> ChatPromptTemplate"""

    def test_returns_chat_prompt_template_instance(self):
        """RED → GREEN: 函数应返回 ChatPromptTemplate 实例"""
        from app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt import (
            build_chat_prompt,
        )

        prompt = build_chat_prompt()
        assert isinstance(prompt, ChatPromptTemplate)

    def test_template_contains_role_and_human_messages(self):
        """模板应包含 system 和 human 两种角色消息"""
        from app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt import (
            build_chat_prompt,
        )

        prompt = build_chat_prompt()
        messages = prompt.format_messages(question="支付网关有什么功能?")
        # 至少有一个 system 消息和一个 human 消息
        roles = [m.type for m in messages]
        assert "system" in roles
        assert "human" in roles

    def test_template_variable_substitution(self):
        """模板变量 {question} 应被正确填充"""
        from app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt import (
            build_chat_prompt,
        )

        prompt = build_chat_prompt()
        messages = prompt.format_messages(question="退款多久到账?")
        human_content = next(m.content for m in messages if m.type == "human")
        assert "退款多久到账?" in human_content


class TestInvokeSimpleChain:
    """Seam 2: invoke_simple_chain(messages) -> str"""

    def test_returns_string(self, mock_llm_with_text_response):
        """RED → GREEN: 应返回字符串"""
        from app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt import (
            invoke_simple_chain,
        )

        # 替换函数内的 get_llm 为 mock(需兼容 temperature 等 kwargs)
        import app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt as module
        original = getattr(module, "get_llm", None)
        module.get_llm = lambda *a, **kw: mock_llm_with_text_response
        try:
            result = invoke_simple_chain(["支付网关是什么?"])
            assert isinstance(result, str)
            assert len(result) > 0
        finally:
            if original:
                module.get_llm = original

    def test_uses_chat_model_invoke(self, mock_llm_with_text_response):
        """应调用 ChatModel 的 invoke 方法"""
        from app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt import (
            invoke_simple_chain,
        )

        import app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt as module
        module.get_llm = lambda *a, **kw: mock_llm_with_text_response
        invoke_simple_chain(["测试问题"])
        assert mock_llm_with_text_response.invoke.called