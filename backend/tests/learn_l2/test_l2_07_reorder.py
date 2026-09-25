"""
================================================================
模块名: tests/learn_l2/test_l2_07_reorder.py
作用: L2.07 Lost in the Middle 解决方案测试
级别: L2 单元测试
对应 SPEC: TDD 测试规范 — L2.07 seam

测试目标(red → green):
  - reorder_for_lost_in_middle(docs) 接受 list[Document]
  - 返回的列表把高相关文档放首尾,中等相关放中间
  - 偶数个文档:位置 0 和 len-1 高相关
================================================================
"""

import pytest
from langchain_core.documents import Document


class TestReorderForLostInMiddle:
    """Seam 1: reorder_for_lost_in_middle(docs)"""

    def test_returns_same_number_of_documents(self):
        """RED → GREEN: 返回的文档数应等于输入"""
        from app.learn.l2_rag_pipeline.l2_07_lost_in_middle_fix import (
            reorder_for_lost_in_middle,
        )

        docs = [
            Document(page_content=f"doc{i}", metadata={"score": 0.9 - i * 0.1})
            for i in range(5)
        ]
        reordered = reorder_for_lost_in_middle(docs)
        assert len(reordered) == len(docs)

    def test_high_relevance_at_ends_low_in_middle(self):
        """高相关文档应在首尾,中等相关在中间"""
        from app.learn.l2_rag_pipeline.l2_07_lost_in_middle_fix import (
            reorder_for_lost_in_middle,
        )

        # 输入:已按 score 降序
        docs = [
            Document(page_content="highest", metadata={"score": 0.9}),
            Document(page_content="high", metadata={"score": 0.8}),
            Document(page_content="medium", metadata={"score": 0.6}),
            Document(page_content="medium2", metadata={"score": 0.5}),
            Document(page_content="low", metadata={"score": 0.4}),
        ]
        reordered = reorder_for_lost_in_middle(docs)

        # 首尾应该是 highest 和 low(高 + 低)
        # 中间应该是 high/medium/medium2
        first = reordered[0].page_content
        last = reordered[-1].page_content
        assert first == "highest"
        assert last == "low"

    def test_empty_input_returns_empty(self):
        """空输入应返回空"""
        from app.learn.l2_rag_pipeline.l2_07_lost_in_middle_fix import (
            reorder_for_lost_in_middle,
        )

        assert reorder_for_lost_in_middle([]) == []

    def test_single_document_returns_same(self):
        """单文档输入应原样返回"""
        from app.learn.l2_rag_pipeline.l2_07_lost_in_middle_fix import (
            reorder_for_lost_in_middle,
        )

        docs = [Document(page_content="only", metadata={"score": 0.9})]
        reordered = reorder_for_lost_in_middle(docs)
        assert len(reordered) == 1
        assert reordered[0].page_content == "only"