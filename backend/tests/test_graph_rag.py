"""
================================================================
测试: graph_rag.py — 集成 WeKnora 第 4 路召回
（验证 hybrid_retrieve 在 weknora_results 非空时把它们纳入 RRF 融合）
================================================================
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_hybrid_retrieve_includes_weknora_in_fusion():
    """weknora_results 非空时，应与 vector/bm25 一起参与 RRF 融合"""
    with patch("app.retrieval.graph_rag.get_chroma_store") as mock_chroma, \
         patch("app.retrieval.graph_rag.get_bm25") as mock_bm25, \
         patch("app.retrieval.graph_rag.search_weknora") as mock_weknora, \
         patch("app.retrieval.graph_rag.get_neo4j_driver") as mock_neo4j, \
         patch("app.retrieval.graph_rag.reranker") as mock_reranker:

        # ChromaDB vector: 1 个结果
        mock_chroma_store = MagicMock()
        mock_chroma_store.search.return_value = {
            "ids": [["v1"]],
            "documents": [["本地文档 A"]],
            "distances": [[0.1]],
            "metadatas": [[{}]],
        }
        mock_chroma.return_value = mock_chroma_store

        # BM25: 1 个结果
        mock_bm25_inst = MagicMock()
        mock_bm25_inst.search.return_value = [
            {"id": "b1", "text": "本地文档 B", "score": 0.5},
        ]
        mock_bm25.return_value = mock_bm25_inst

        # WeKnora: 2 个结果
        mock_weknora.return_value = [
            {"source": "weknora", "content": "外部知识 C", "score": 0.9},
            {"source": "weknora", "content": "外部知识 D", "score": 0.7},
        ]

        # Neo4j: 模拟空（避免图谱补充路径出错）
        mock_driver = MagicMock()
        mock_session = MagicMock()
        mock_driver.session.return_value.__enter__.return_value = mock_session
        mock_session.run.return_value = MagicMock()
        mock_neo4j.return_value = mock_driver

        # Reranker: 保持 RRF 顺序（直接返回输入）
        mock_reranker.rerank.return_value = [
            {"index": i, "relevance_score": 0.5} for i in range(10)
        ]

        from app.retrieval.graph_rag import hybrid_retrieve
        result = hybrid_retrieve("test query", linked_entities=[], top_k=5, permitted_doc_ids=None)

    # 三路召回都有结果
    assert "weknora_results" in result
    assert len(result["weknora_results"]) == 2
    # merged 应包含所有来源（向量/BM25/WeKnora）
    sources = {item.get("source") for item in result["merged"]}
    assert "vector" in sources
    assert "bm25" in sources
    assert "weknora" in sources


def test_hybrid_retrieve_empty_weknora_still_works():
    """WeKnora 失败/关闭时，整个检索继续（优雅降级）"""
    with patch("app.retrieval.graph_rag.get_chroma_store") as mock_chroma, \
         patch("app.retrieval.graph_rag.get_bm25") as mock_bm25, \
         patch("app.retrieval.graph_rag.search_weknora") as mock_weknora, \
         patch("app.retrieval.graph_rag.get_neo4j_driver") as mock_neo4j, \
         patch("app.retrieval.graph_rag.reranker") as mock_reranker:

        mock_chroma_store = MagicMock()
        mock_chroma_store.search.return_value = {
            "ids": [["v1"]],
            "documents": [["本地 A"]],
            "distances": [[0.1]],
            "metadatas": [[{}]],
        }
        mock_chroma.return_value = mock_chroma_store
        mock_bm25_inst = MagicMock()
        mock_bm25_inst.search.return_value = [{"id": "b1", "text": "本地 B", "score": 0.5}]
        mock_bm25.return_value = mock_bm25_inst
        # WeKnora 失败/关闭 → 返回空列表
        mock_weknora.return_value = []

        mock_driver = MagicMock()
        mock_session = MagicMock()
        mock_driver.session.return_value.__enter__.return_value = mock_session
        mock_neo4j.return_value = mock_driver
        mock_reranker.rerank.return_value = [
            {"index": i, "relevance_score": 0.5} for i in range(10)
        ]

        from app.retrieval.graph_rag import hybrid_retrieve
        result = hybrid_retrieve("test query", linked_entities=[], top_k=5, permitted_doc_ids=None)

    # 检索继续，merged 不包含 weknora 来源
    assert result["weknora_results"] == []
    sources = {item.get("source") for item in result["merged"]}
    assert "weknora" not in sources
    # 但 vector + bm25 还在
    assert "vector" in sources
    assert "bm25" in sources


def test_build_context_text_labels_weknora():
    """_build_context_text 应给 weknora 来源打上 '外部知识库' 标签（用户能区分来源）"""
    from app.retrieval.graph_rag import _build_context_text

    results = [
        {"source": "vector", "content": "本地知识 A"},
        {"source": "weknora", "content": "外部知识 B"},
    ]
    text = _build_context_text(results)

    assert "(向量检索)" in text
    assert "(外部知识库)" in text
    assert "本地知识 A" in text
    assert "外部知识 B" in text
