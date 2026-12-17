"""
================================================================
测试: 检索融合（向量 + BM25 → RRF → 重排）—— 活路径 = app/agent/kernel/knowledge.py
================================================================

⚠️ 2026-12-10 (切片 5): 本文件原来测 `app/knowledge/retrieval/graph_rag.py` 的
   三路召回（向量 / BM25 / 图谱）。那个模块随 Milvus 一起退役 ⇒ 全部改测
   **活路径** `app/agent/kernel/knowledge.py::search_documents`：
     · 两路（向量 / BM25）的命中必须**一起**参与融合；
     · 返回结构里不得再出现**已删路径**的键（图谱已是独立工具，不再是召回路）；
     · 每条结果都要带**可区分的标题**（用户能认出这条来自哪份资料）。
"""

import pytest

from tests._retrieval_doubles import (
    bm25_hit,
    fake_reranker,
    install_reranker,
    make_row,
    wire_retrieval,
)


@pytest.fixture
def wired(monkeypatch):
    """两路召回 + 重排全替身（绝不碰 PG / 模型）。"""
    store, index = wire_retrieval(
        monkeypatch,
        user_rows=[make_row("v1_chunk_0", "向量命中", doc_name="向量文档")],
        bm25_hits=[bm25_hit("b1_chunk_0", "关键词命中", name="关键词文档")],
    )
    install_reranker(monkeypatch, fake_reranker([1.0, 1.0]))
    return store, index


def test_fusion_keeps_both_recall_paths(wired):
    """向量与 BM25 两路的结果应一起参与融合（少一路 = 检索质量悄悄下降）。"""
    from app.agent.kernel.knowledge import search_documents

    result = search_documents("test query", permitted_doc_ids=None, top_k=5)

    ids = {e.source_id for e in result.entries}
    assert "v1_chunk_0" in ids, f"向量路的命中没进结果: {ids}"
    assert "b1_chunk_0" in ids, f"BM25 路的命中没进结果: {ids}"


def test_result_shape_has_no_removed_path_keys(wired):
    """⭐ 返回结构里只许有**当前**的键。

    为什么值得钉住: 已删路径的键**曾经**被下游(stub 字典、SSE 载荷、前端)
    读过 —— 留着会让"键还在但恒为空"变成新的静默契约, 而真正的
    "这条路没了"必须体现在返回值的形状上。
    """
    from app.agent.kernel.knowledge import search_documents

    result = search_documents("test query", permitted_doc_ids=None, top_k=5)
    payload = result.to_dict()

    assert set(payload) == {"entries", "failed_paths", "total_candidates", "ontology"}, (
        f"检索结果的键集合变了: {sorted(payload)}"
    )
    for gone in ("weknora_results", "extension_results", "graph_results", "merged"):
        assert gone not in payload, f"已删路径的键还在: {gone}"


def test_every_entry_carries_a_readable_title(wired):
    """⭐ 每条结果都要带**人类可读的标题**（用户能认出这条来自哪份资料）。

    ⚠️ 没有标题时，来源面板只能显示技术标签（"bm25"/"vector"）⇒
       等于没有溯源 —— 用户点不开、也认不出。
    """
    from app.agent.kernel.knowledge import format_entries, search_documents

    result = search_documents("test query", permitted_doc_ids=None, top_k=5)
    text = format_entries(result)

    for entry in result.entries:
        assert entry.title, f"条目 {entry.source_id} 没有标题"
        assert f"({entry.title})" in text, f"渲染文本里没有标题: {entry.title}"
