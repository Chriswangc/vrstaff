"""
================================================================
模块名: tests/learn_l2/test_l2_02_multi_query.py
作用: L2.02 MultiQueryRetriever 多视角改写测试
级别: L2 单元测试
对应 SPEC: TDD 测试规范 — L2.02 seam

测试目标(red → green):
  - MultiQueryKB 继承 BaseRetriever
  - _get_relevant_documents 返回 list[Document]
  - 调用 LLM 生成多 query,合并去重检索结果
================================================================
"""

import pytest
from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


class TestMultiQueryKB:
    """Seam 1: MultiQueryKB 继承 BaseRetriever"""

    def test_inherits_base_retriever(self):
        """RED → GREEN: 必须继承 BaseRetriever"""
        from app.learn.l2_rag_pipeline.l2_02_multi_query_retriever import (
            MultiQueryKB,
        )

        # 创建一个最小实现测试继承关系
        from langchain_core.vectorstores import VectorStore
        from unittest.mock import MagicMock
        from langchain_core.messages import AIMessage
        from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

        mock_vs = MagicMock(spec=VectorStore)
        mock_vs.similarity_search.return_value = []

        # pydantic 校验要求 BaseChatModel 实例; profile 是实例属性, spec 真实实例
        mock_llm = MagicMock(spec=GenericFakeChatModel(messages=iter([AIMessage(content="q")])))
        mock_llm.invoke.return_value = AIMessage(content="query 改写\n核心支付\n对接微信")

        retriever = MultiQueryKB(vectorstore=mock_vs, llm=mock_llm)
        assert isinstance(retriever, BaseRetriever)

    def test_returns_documents(self, mock_vector_store, mock_llm_for_rag):
        """应返回 Document 列表"""
        from app.learn.l2_rag_pipeline.l2_02_multi_query_retriever import (
            MultiQueryKB,
        )

        retriever = MultiQueryKB(vectorstore=mock_vector_store, llm=mock_llm_for_rag)
        docs = retriever._get_relevant_documents("支付网关", run_manager=None)
        assert isinstance(docs, list)
        assert all(isinstance(d, Document) for d in docs)

    def test_calls_llm_to_generate_queries(self, mock_vector_store, mock_llm_for_rag):
        """应调用 LLM 生成多个 query 改写"""
        from app.learn.l2_rag_pipeline.l2_02_multi_query_retriever import (
            MultiQueryKB,
        )

        retriever = MultiQueryKB(vectorstore=mock_vector_store, llm=mock_llm_for_rag)
        retriever._get_relevant_documents("原始 query", run_manager=None)
        # 验证 LLM 被调用(query 改写)
        assert mock_llm_for_rag.invoke.called