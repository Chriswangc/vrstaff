"""
================================================================
测试: RERANK_TOP_N 配置化 (性能深度包 TDD)
================================================================
背景:
  hybrid_retrieve 对 RRF 融合后的全部 20 个候选跑 CPU cross-encoder
  重排 (1-4s, 全部发生在答案 LLM 开始之前, 直接计入 TTFT)。
  重排 top_n 收紧到可配置的 10: 精排只对进入 prompt 的头部候选有意义,
  尾部候选本来就会被 top_k 截掉。

不变量:
  1. settings.RERANK_TOP_N 存在且默认 10 (config 是唯一可调面)
  2. hybrid_retrieve 的重排调用读取该配置 (不再是 len(fused))
  3. 传更小的值时只重排头部候选, 结果仍按重排分排序
================================================================
"""

import os
import sys
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_settings_have_rerank_top_n_default():
    from app.config import settings

    assert settings.RERANK_TOP_N == 10, (
        "RERANK_TOP_N 必须存在且默认 10 (重排只对进入 prompt 的头部候选有意义)"
    )


def _fake_store(n_chunks):
    from unittest.mock import MagicMock

    store = MagicMock()
    store.search.side_effect = lambda collection_name="documents", query="", n_results=20, where=None: {
        "ids": [[f"d1_chunk_{i}" for i in range(n_chunks)]],
        "distances": [[0.1 + i * 0.01 for i in range(n_chunks)]],
        "documents": [[f"文档内容{i}" for i in range(n_chunks)]],
        "metadatas": [[{"doc_id": "d1", "doc_name": "测试文档"} for _ in range(n_chunks)]],
    } if collection_name == "documents" else {
        "ids": [[]], "distances": [[]], "documents": [[]], "metadatas": [[]],
    }
    return store


def test_hybrid_retrieve_uses_configured_top_n(monkeypatch):
    """重排调用的 top_n 必须来自 settings.RERANK_TOP_N (不再是 len(fused))"""
    from app.config import settings
    from app.retrieval import graph_rag

    captured = {}

    def _spy_rerank(q, texts, top_n=0):
        captured["top_n"] = top_n
        captured["n_texts"] = len(texts)
        return [{"index": i, "relevance_score": 1.0 - i * 0.001} for i in range(len(texts))]

    monkeypatch.setattr(graph_rag, "get_chroma_store", lambda: _fake_store(15))
    monkeypatch.setattr(graph_rag, "get_bm25", lambda: MagicMock(search=lambda q, top_k=20: []))
    monkeypatch.setattr(graph_rag, "search_weknora", lambda q: [])
    monkeypatch.setattr(graph_rag, "get_neo4j_driver", lambda: MagicMock())
    monkeypatch.setattr(graph_rag, "get_entity_neighbors_batch", lambda *a, **k: {})
    monkeypatch.setattr(graph_rag.reranker, "rerank", _spy_rerank)
    monkeypatch.setattr("app.api.extensions.list_enabled", lambda: [])

    out = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=["d1"])

    assert captured["n_texts"] > settings.RERANK_TOP_N, (
        f"测试前提: 融合候选数 ({captured['n_texts']}) 应大于 top_n "
        f"({settings.RERANK_TOP_N}), 否则断言无区分度"
    )
    assert captured["top_n"] == settings.RERANK_TOP_N, (
        f"重排 top_n 应取 settings.RERANK_TOP_N={settings.RERANK_TOP_N}, "
        f"实际 {captured['top_n']} (旧实现传 len(fused)={captured['n_texts']})"
    )
    assert out["reranked"] is True
