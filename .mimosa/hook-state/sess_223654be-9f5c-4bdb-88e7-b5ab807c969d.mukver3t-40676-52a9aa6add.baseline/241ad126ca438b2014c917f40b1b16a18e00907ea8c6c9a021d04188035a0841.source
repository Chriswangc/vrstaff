"""
================================================================
模块名: tests/learn_l2/test_l2_06_ensemble.py
作用: L2.06 EnsembleRetriever 混合检索测试
级别: L2 单元测试
对应 SPEC: TDD 测试规范 — L2.06 seam

测试目标(red → green):
  - HybridRRFRetriever 继承 BaseRetriever
  - 多路检索 → RRF 融合 → 返回去重后的列表
  - 同一文档出现在多路时,RRF 分数累加
================================================================
"""

import pytest
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


class TestHybridRRFRetriever:
    """Seam 1: HybridRRFRetriever"""

    def test_inherits_base_retriever(self):
        """RED → GREEN: 必须继承 BaseRetriever"""
        from app.learn.l2_rag_pipeline.l2_06_ensemble_hybrid import (
            HybridRRFRetriever,
        )

        from unittest.mock import MagicMock
        r1 = MagicMock(spec=BaseRetriever)
        r1._get_relevant_documents.return_value = []
        r2 = MagicMock(spec=BaseRetriever)
        r2._get_relevant_documents.return_value = []

        retriever = HybridRRFRetriever(retrievers=[r1, r2])
        assert isinstance(retriever, BaseRetriever)

    def test_rrf_fusion_dedupes_and_scores(self):
        """同一文档出现在多路时,RRF 分数累加;按 RRF 分数降序"""
        from app.learn.l2_rag_pipeline.l2_06_ensemble_hybrid import (
            HybridRRFRetriever,
        )

        from unittest.mock import MagicMock
        # 第一路:doc1, doc2
        r1 = MagicMock(spec=BaseRetriever)
        r1._get_relevant_documents.return_value = [
            Document(page_content="doc1 content", metadata={"source": "r1"}),
            Document(page_content="doc2 content", metadata={"source": "r1"}),
        ]
        # 第二路:doc1(重复), doc3
        r2 = MagicMock(spec=BaseRetriever)
        r2._get_relevant_documents.return_value = [
            Document(page_content="doc1 content", metadata={"source": "r2"}),
            Document(page_content="doc3 content", metadata={"source": "r2"}),
        ]

        retriever = HybridRRFRetriever(retrievers=[r1, r2], k=60)
        docs = retriever._get_relevant_documents("test", run_manager=None)

        # doc1 出现在两路 → RRF 分数最高
        # doc2, doc3 各出现一次 → 分数较低
        assert docs[0].page_content == "doc1 content"
        # 总数应该去重后是 3 个不同文档
        unique_keys = {d.page_content for d in docs}
        assert len(unique_keys) == 3

    def test_empty_inputs_returns_empty(self):
        """所有路返回空时,结果应为空"""
        from app.learn.l2_rag_pipeline.l2_06_ensemble_hybrid import (
            HybridRRFRetriever,
        )

        from unittest.mock import MagicMock
        r1 = MagicMock(spec=BaseRetriever)
        r1._get_relevant_documents.return_value = []
        r2 = MagicMock(spec=BaseRetriever)
        r2._get_relevant_documents.return_value = []

        retriever = HybridRRFRetriever(retrievers=[r1, r2])
        docs = retriever._get_relevant_documents("test", run_manager=None)
        assert docs == []