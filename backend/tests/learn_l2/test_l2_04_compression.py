"""
================================================================
模块名: tests/learn_l2/test_l2_04_compression.py
作用: L2.04 上下文压缩测试
级别: L2 单元测试
对应 SPEC: TDD 测试规范 — L2.04 seam

测试目标(red → green):
  - CompressedKB 继承 BaseRetriever
  - _get_relevant_documents 返回 list[Document](压缩后)
  - 内部用 LLM 抽取与 query 相关的片段
================================================================
"""

import pytest
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


class TestCompressedKB:
    """Seam 1: CompressedKB"""

    def test_inherits_base_retriever(self):
        """RED → GREEN: 必须继承 BaseRetriever"""
        from app.learn.l2_rag_pipeline.l2_04_contextual_compression import (
            CompressedKB,
        )

        from unittest.mock import MagicMock
        from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
        from langchain_core.messages import AIMessage

        inner = MagicMock(spec=BaseRetriever)
        inner._get_relevant_documents.return_value = []

        # profile 是实例属性, spec 真实实例才能通过 pydantic 的 _set_model_profile
        mock_llm = MagicMock(spec=GenericFakeChatModel(messages=iter([AIMessage(content="x")])))

        retriever = CompressedKB(inner=inner, llm=mock_llm)
        assert isinstance(retriever, BaseRetriever)

    def test_returns_documents(self, mock_llm_for_rag):
        """应返回压缩后的 Document 列表"""
        from app.learn.l2_rag_pipeline.l2_04_contextual_compression import (
            CompressedKB,
        )

        from unittest.mock import MagicMock
        inner = MagicMock(spec=BaseRetriever)
        inner._get_relevant_documents.return_value = [
            Document(page_content="原始长文本片段,与 query 相关", metadata={"score": 0.8}),
        ]

        retriever = CompressedKB(inner=inner, llm=mock_llm_for_rag)
        docs = retriever._get_relevant_documents("test", run_manager=None)
        assert isinstance(docs, list)

    def test_calls_llm_for_extraction(self, mock_llm_for_rag):
        """应调用 LLM 做抽取/压缩"""
        from app.learn.l2_rag_pipeline.l2_04_contextual_compression import (
            CompressedKB,
        )

        from unittest.mock import MagicMock
        inner = MagicMock(spec=BaseRetriever)
        inner._get_relevant_documents.return_value = [
            Document(page_content="长文本", metadata={"score": 0.8}),
        ]

        retriever = CompressedKB(inner=inner, llm=mock_llm_for_rag)
        retriever._get_relevant_documents("test", run_manager=None)
        assert mock_llm_for_rag.invoke.called