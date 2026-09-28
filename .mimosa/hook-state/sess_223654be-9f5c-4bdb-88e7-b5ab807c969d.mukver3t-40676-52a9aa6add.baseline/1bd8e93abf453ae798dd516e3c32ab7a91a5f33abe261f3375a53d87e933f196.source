"""
================================================================
模块名: tests/learn_l1/test_l1_03_pydantic.py
作用: L1.03 PydanticOutputParser 结构化输出测试
级别: L1 单元测试
对应 SPEC: TDD 测试规范 — L1.03 seam

测试目标(red → green):
  - IntentResult 是 BaseModel 子类,有 intent/confidence/reason 字段
  - parse_intent(text) 调用 LLM 后解析为 IntentResult
  - 解析失败时返回兜底默认结构
================================================================
"""

import pytest
from pydantic import BaseModel


class TestIntentResult:
    """Seam 1: IntentResult Pydantic 模型"""

    def test_is_pydantic_basemodel(self):
        """RED → GREEN: IntentResult 必须是 BaseModel 子类"""
        from app.learn.l1_langchain_basics.l1_03_pydantic_parser import IntentResult

        assert issubclass(IntentResult, BaseModel)

    def test_has_required_fields(self):
        """IntentResult 必须有 intent/confidence/reason 字段"""
        from app.learn.l1_langchain_basics.l1_03_pydantic_parser import IntentResult

        # 直接构造实例,验证字段存在
        instance = IntentResult(
            intent="knowledge", confidence=0.9, reason="测试"
        )
        assert instance.intent == "knowledge"
        assert instance.confidence == 0.9
        assert instance.reason == "测试"


class TestParseIntent:
    """Seam 2: parse_intent(text) -> IntentResult"""

    def test_returns_intent_result_instance(self, mock_llm):
        """RED → GREEN: 应返回 IntentResult 实例"""
        from app.learn.l1_langchain_basics.l1_03_pydantic_parser import (
            parse_intent,
            IntentResult,
        )

        import app.learn.l1_langchain_basics.l1_03_pydantic_parser as module
        module.get_chat_model = lambda: mock_llm

        result = parse_intent("支付网关有什么功能?")
        assert isinstance(result, IntentResult)

    def test_extracts_intent_field(self, mock_llm):
        """应能正确解析 intent 字段"""
        from app.learn.l1_langchain_basics.l1_03_pydantic_parser import (
            parse_intent,
        )

        import app.learn.l1_langchain_basics.l1_03_pydantic_parser as module
        module.get_chat_model = lambda: mock_llm

        result = parse_intent("测试问题")
        # mock_llm 返回 '{"intent": "knowledge", ...}'
        assert result.intent == "knowledge"

    def test_returns_fallback_on_parse_failure(self, mock_llm):
        """LLM 输出无法解析时,应返回兜底 IntentResult"""
        from app.learn.l1_langchain_basics.l1_03_pydantic_parser import (
            parse_intent,
            IntentResult,
        )

        from langchain_core.messages import AIMessage
        mock_llm.invoke.return_value = AIMessage(content="这不是合法 JSON")

        import app.learn.l1_langchain_basics.l1_03_pydantic_parser as module
        module.get_chat_model = lambda: mock_llm

        result = parse_intent("测试问题")
        # 兜底应该仍是 IntentResult(默认 intent='general')
        assert isinstance(result, IntentResult)
        assert result.intent == "general"