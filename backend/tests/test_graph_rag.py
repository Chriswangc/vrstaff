"""
================================================================
测试: graph_rag.py — 三路召回(向量 + BM25 + 图谱)的融合与降级
================================================================

⚠️ 切片 1 之后: WeKnora 第 4 路与扩展源第 5 路都已被删除,
   召回只剩**三路**。原来本文件守的是"weknora_results 非空时也要进 RRF",
   那个对象已不存在 ⇒ 守卫随功能同生共死(规约决策 70), 改写成
   "三路的融合 + 返回值里不再有已删路径的键"。
"""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

from tests._hermetic import no_domain_servers

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ⭐ 测试期「没配扩展源」闸门(批次 7-AD)—— 本文件实测会拉起 MCP stdio
#   子进程: 第五路(扩展源召回) 逐个真跑内置 demo MCP server
#   ⇒ 每个拉起一个 stdio 子进程(2026-10-24 全量审计: 整个 backend/tests
#   共 108 次, 其中 70 次是「意外」)。
#   本文件测的不是扩展源 ⇒ 清单置空(语义 = "没配扩展源")。
#   ⭐ 为什么闸门在**文件里**不在 conftest 里: conftest 的
#   `_reset_app_modules` 每个用例前后把 sys.modules 里的 app.* 整个清掉
#   ⇒ conftest 级 autouse 装在 app.* 上的补丁**活不过一个用例**
#   (实测: 补丁装上了, 下一个用例模块对象被换掉, 补丁随旧对象被丢弃)。
#   文件级 fixture 晚于它 ⇒ 补丁打在**活着的**模块对象上。
#   详见 tests/test_mcp_spawn_guard.py。
@pytest.fixture(autouse=True)
def _no_extension_sources():
    """测试期默认「没配扩展源」⇒ 不起 MCP 子进程。"""
    with no_domain_servers():
        yield


def test_hybrid_retrieve_fuses_vector_and_bm25():
    """向量与 BM25 两路的结果应一起参与 RRF 融合。"""
    with patch("app.retrieval.graph_rag.get_chroma_store") as mock_chroma, \
         patch("app.retrieval.graph_rag.get_bm25") as mock_bm25, \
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

        # Neo4j: 模拟空(避免图谱补充路径出错)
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

    # merged 应包含向量与 BM25 两个来源
    sources = {item.get("source") for item in result["merged"]}
    assert "vector" in sources
    assert "bm25" in sources


def test_hybrid_retrieve_result_has_no_removed_path_keys():
    """⭐ 切片 1: 返回值里不再有 `weknora_results` / 扩展源相关的键。

    为什么值得钉住: 这些键**曾经**被下游(stub 字典、SSE 载荷、前端)
    读过 —— 留着会让"键还在但恒为空"变成新的静默契约, 而真正的
    "这条路没了"必须体现在返回值的形状上。
    """
    with patch("app.retrieval.graph_rag.get_chroma_store") as mock_chroma, \
         patch("app.retrieval.graph_rag.get_bm25") as mock_bm25, \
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
        mock_driver = MagicMock()
        mock_session = MagicMock()
        mock_driver.session.return_value.__enter__.return_value = mock_session
        mock_neo4j.return_value = mock_driver
        mock_reranker.rerank.return_value = [
            {"index": i, "relevance_score": 0.5} for i in range(10)
        ]

        from app.retrieval.graph_rag import hybrid_retrieve
        result = hybrid_retrieve("test query", linked_entities=[], top_k=5, permitted_doc_ids=None)

    assert "weknora_results" not in result
    assert "extension_results" not in result
    # 三路的结果键仍在
    assert "vector_results" in result
    assert "bm25_results" in result
    assert "graph_results" in result


def test_build_context_text_labels_every_current_source():
    """_build_context_text 应给**当前存在的四种来源**各打一个中文标签（用户能区分来源）。

    ⚠️ 2026-12-06 (切片 1 台账 F · R2 改写): 原用例守的是 WeKnora 路(第 4 路)
       的 "外部知识库" 标签 —— 该路已随切片 1 删除, 标签随之没了。
       不变量「每条检索结果都带**可区分来源**的中文标签」**仍然活着**,
       只是标签集合从五种变成四种(向量检索 / 导入文档 / 关键词检索 / 知识图谱)。
       ⇒ 不是弱化: 断言的是「四种来源**逐一**有标签」, 比原来只查两种更全。
    """
    from app.retrieval.graph_rag import _build_context_text

    results = [
        {"source": "vector", "content": "向量知识 A"},
        {"source": "doc", "content": "导入知识 B"},
        {"source": "bm25", "content": "关键词知识 C"},
        {"source": "graph", "content": "图谱知识 D"},
    ]
    text = _build_context_text(results)

    for label in ("向量检索", "导入文档", "关键词检索", "知识图谱"):
        assert f"({label})" in text, f"来源标签缺失, 用户无法区分这条来自哪路: {label}"
    for content in ("向量知识 A", "导入知识 B", "关键词知识 C", "图谱知识 D"):
        assert content in text, f"正文丢了: {content}"
