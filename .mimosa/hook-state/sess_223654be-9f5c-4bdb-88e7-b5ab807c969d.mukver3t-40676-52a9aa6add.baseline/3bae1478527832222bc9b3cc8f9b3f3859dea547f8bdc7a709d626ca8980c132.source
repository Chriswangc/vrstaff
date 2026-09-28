"""
================================================================
模块名: tests/learn_l4/test_l4_04_caching.py
作用: L4.04 缓存层测试
级别: L4 单元测试
对应 SPEC: TDD 测试规范 — L4.04 seam
================================================================
"""

import pytest


class TestCachedRetriever:
    """Seam 1: CachedRetriever"""

    def test_caches_results(self):
        """RED → GREEN: 重复 query 第二次应命中缓存"""
        from app.learn.l4_advanced.l4_04_caching_layer import (
            CachedRetriever,
        )
        from langchain_core.documents import Document
        from langchain_core.retrievers import BaseRetriever
        from unittest.mock import MagicMock

        inner = MagicMock(spec=BaseRetriever)
        inner.invoke.return_value = [Document(page_content="x", metadata={})]

        cached = CachedRetriever(inner=inner)
        # 第一次调用
        cached.invoke("test")
        # 第二次调用(应命中缓存)
        cached.invoke("test")

        # inner 只被调用 1 次
        assert inner.invoke.call_count == 1


class TestCachedLLM:
    """Seam 1: CachedLLM"""

    def test_caches_responses(self):
        """重复相同 prompt 第二次应命中"""
        from app.learn.l4_advanced.l4_04_caching_layer import (
            CachedLLM,
        )

        from unittest.mock import MagicMock
        inner = MagicMock()
        from langchain_core.messages import AIMessage
        inner.invoke.return_value = AIMessage(content="相同答案")

        cached = CachedLLM(inner=inner)
        cached.invoke("相同 prompt")
        cached.invoke("相同 prompt")
        assert inner.invoke.call_count == 1


class TestGetCacheStats:
    """Seam 2: get_cache_stats()"""

    def test_returns_dict_with_hit_rate(self):
        """应返回 hits / misses / hit_rate"""
        from app.learn.l4_advanced.l4_04_caching_layer import (
            get_cache_stats,
        )

        stats = get_cache_stats()
        assert "hits" in stats
        assert "misses" in stats
        assert "hit_rate" in stats