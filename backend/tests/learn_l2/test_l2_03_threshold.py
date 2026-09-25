"""
================================================================
模块名: tests/learn_l2/test_l2_03_threshold.py
作用: L2.03 阈值过滤 Retriever 测试
级别: L2 单元测试
对应 SPEC: TDD 测试规范 — L2.03 seam

测试目标(red → green):
  - ThresholdRetriever 继承 BaseRetriever
  - 相似度 < threshold 的文档被过滤
  - 初始化 inner_retriever + threshold 参数
================================================================
"""

import pytest
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


class FakeRetriever(BaseRetriever):
    """用于测试的 fake retriever,返回固定 Document 列表"""

    score: float = 0.5

    def _get_relevant_documents(self, query, *, run_manager=None):
        return [
            Document(page_content=f"doc1 (score {self.score})", metadata={"score": self.score}),
            Document(page_content=f"doc2 (score {self.score})", metadata={"score": self.score}),
        ]


class TestThresholdRetriever:
    """Seam 1: ThresholdRetriever"""

    def test_inherits_base_retriever(self):
        """RED → GREEN: 必须继承 BaseRetriever"""
        from app.learn.l2_rag_pipeline.l2_03_threshold_retriever import (
            ThresholdRetriever,
        )

        inner = FakeRetriever(score=0.5)
        retriever = ThresholdRetriever(inner=inner, threshold=0.7)
        assert isinstance(retriever, BaseRetriever)

    def test_filters_low_score_documents(self):
        """应过滤掉相似度 < threshold 的文档"""
        from app.learn.l2_rag_pipeline.l2_03_threshold_retriever import (
            ThresholdRetriever,
        )

        # 模拟 mock 检索器,根据阈值过滤
        from unittest.mock import MagicMock
        inner = MagicMock(spec=BaseRetriever)
        inner._get_relevant_documents.return_value = [
            Document(page_content="high score", metadata={"score": 0.9}),
            Document(page_content="low score", metadata={"score": 0.3}),
            Document(page_content="medium score", metadata={"score": 0.7}),
        ]

        retriever = ThresholdRetriever(inner=inner, threshold=0.7)
        docs = retriever._get_relevant_documents("test", run_manager=None)
        # 只有 score >= 0.7 的文档应保留
        assert len(docs) == 2
        for d in docs:
            assert d.metadata["score"] >= 0.7

    def test_returns_empty_when_all_below_threshold(self):
        """所有文档都低于阈值时返回空列表"""
        from app.learn.l2_rag_pipeline.l2_03_threshold_retriever import (
            ThresholdRetriever,
        )

        from unittest.mock import MagicMock
        inner = MagicMock(spec=BaseRetriever)
        inner._get_relevant_documents.return_value = [
            Document(page_content="low1", metadata={"score": 0.3}),
            Document(page_content="low2", metadata={"score": 0.4}),
        ]

        retriever = ThresholdRetriever(inner=inner, threshold=0.7)
        docs = retriever._get_relevant_documents("test", run_manager=None)
        assert docs == []