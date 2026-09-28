"""
================================================================
模块名: tests/learn_l2/test_l2_05_rerank.py
作用: L2.05 Rerank 链路集成测试
级别: L2 单元测试
对应 SPEC: TDD 测试规范 — L2.05 seam

测试目标(red → green):
  - RerankedKB 继承 BaseRetriever
  - 调用 Rerank 服务对检索结果精排
  - 返回按 rerank_score 降序的 Documents
================================================================
"""

import pytest
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


class TestRerankedKB:
    """Seam 1: RerankedKB"""

    def test_inherits_base_retriever(self):
        """RED → GREEN: 必须继承 BaseRetriever"""
        from app.learn.l2_rag_pipeline.l2_05_rerank_integration import (
            RerankedKB,
        )

        from unittest.mock import MagicMock
        inner = MagicMock(spec=BaseRetriever)
        inner._get_relevant_documents.return_value = []

        mock_reranker = MagicMock()
        mock_reranker.return_value = []

        retriever = RerankedKB(inner=inner, reranker=mock_reranker)
        assert isinstance(retriever, BaseRetriever)

    def test_returns_reranked_documents(self):
        """应返回按 rerank 分数降序的 Documents"""
        from app.learn.l2_rag_pipeline.l2_05_rerank_integration import (
            RerankedKB,
        )

        from unittest.mock import MagicMock
        inner = MagicMock(spec=BaseRetriever)
        inner._get_relevant_documents.return_value = [
            Document(page_content="doc1", metadata={"score": 0.5}),
            Document(page_content="doc2", metadata={"score": 0.7}),
            Document(page_content="doc3", metadata={"score": 0.6}),
        ]

        # mock reranker:给每个文档打分
        mock_reranker = MagicMock()
        mock_reranker.return_value = [
            {"index": 0, "relevance_score": 0.3},
            {"index": 1, "relevance_score": 0.9},
            {"index": 2, "relevance_score": 0.6},
        ]

        retriever = RerankedKB(inner=inner, reranker=mock_reranker)
        docs = retriever._get_relevant_documents("test", run_manager=None)
        # 应按 rerank_score 降序: doc2 (0.9) > doc3 (0.6) > doc1 (0.3)
        assert docs[0].page_content == "doc2"
        assert docs[1].page_content == "doc3"
        assert docs[2].page_content == "doc1"
        assert docs[0].metadata["rerank_score"] == 0.9