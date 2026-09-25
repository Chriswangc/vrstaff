"""
================================================================
模块名: tests/learn_l2/test_l2_01_chunking.py
作用: L2.01 多级切片策略测试
级别: L2 单元测试
对应 SPEC: TDD 测试规范 — L2.01 seam

测试目标(red → green):
  - chunk_by_recursive 返回 list[str],切片大小合理,有重叠
  - chunk_by_markdown_headers 保留 header 作为前缀/边界
  - chunk_semantic 用 embedder 切分(最少实现)
================================================================
"""

import pytest
from unittest.mock import MagicMock


class TestChunkByRecursive:
    """Seam 1: chunk_by_recursive"""

    def test_returns_list_of_strings(self, sample_long_text):
        """RED → GREEN: 应返回字符串列表"""
        from app.learn.l2_rag_pipeline.l2_01_chunking_strategies import (
            chunk_by_recursive,
        )

        chunks = chunk_by_recursive(sample_long_text, chunk_size=200, overlap=50)
        assert isinstance(chunks, list)
        assert all(isinstance(c, str) for c in chunks)
        assert len(chunks) > 1

    def test_chunks_respect_max_size(self, sample_long_text):
        """每块大小应不超过 chunk_size(允许 ±10% 边界容差)"""
        from app.learn.l2_rag_pipeline.l2_01_chunking_strategies import (
            chunk_by_recursive,
        )

        chunk_size = 200
        chunks = chunk_by_recursive(sample_long_text, chunk_size=chunk_size, overlap=50)
        for c in chunks:
            # 允许 +50 字符边界容差(段落优先策略可能略大)
            assert len(c) <= chunk_size + 50, f"Chunk too long: {len(c)} > {chunk_size + 50}"

    def test_empty_text_returns_empty_list(self):
        """空文本应返回空列表"""
        from app.learn.l2_rag_pipeline.l2_01_chunking_strategies import (
            chunk_by_recursive,
        )

        chunks = chunk_by_recursive("", chunk_size=100, overlap=20)
        assert chunks == []


class TestChunkByMarkdownHeaders:
    """Seam 2: chunk_by_markdown_headers"""

    def test_returns_list_of_strings(self, sample_long_text):
        """RED → GREEN: 应返回字符串列表"""
        from app.learn.l2_rag_pipeline.l2_01_chunking_strategies import (
            chunk_by_markdown_headers,
        )

        chunks = chunk_by_markdown_headers(sample_long_text)
        assert isinstance(chunks, list)
        assert len(chunks) > 0
        assert all(isinstance(c, str) for c in chunks)

    def test_chunks_include_header_context(self, sample_long_text):
        """切片应保留 markdown header 信息"""
        from app.learn.l2_rag_pipeline.l2_01_chunking_strategies import (
            chunk_by_markdown_headers,
        )

        chunks = chunk_by_markdown_headers(sample_long_text)
        # 至少一个切片应该包含 "##" 或 "# " (header marker)
        has_header = any("#" in c for c in chunks)
        assert has_header


class TestChunkSemantic:
    """Seam 3: chunk_semantic(text, embedder)"""

    def test_returns_list_of_strings(self, sample_long_text, mock_llm_for_rag):
        """RED → GREEN: 应返回字符串列表"""
        from app.learn.l2_rag_pipeline.l2_01_chunking_strategies import (
            chunk_semantic,
        )

        # 用 mock_llm_for_rag 充当 embedder(返回固定长度向量)
        mock_llm_for_rag.embed_documents = MagicMock(
            return_value=[[0.1] * 768 for _ in range(len(sample_long_text) // 100 + 1)]
        )

        chunks = chunk_semantic(sample_long_text, embedder=mock_llm_for_rag)
        assert isinstance(chunks, list)
        assert len(chunks) > 0