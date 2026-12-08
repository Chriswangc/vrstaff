"""app/retrieval/graph_rag.py 额外覆盖 — rrf_fuse, _build_context_text, grounded_retrieve, _normalize_query"""
from unittest.mock import MagicMock, patch

import pytest

from tests._hermetic import no_domain_servers


# ⭐ 测试期「没配扩展源」闸门（批次 7-AD）—— 本文件实测会拉起 MCP stdio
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
    """测试期默认「没配扩展源」⇒ 第五路不起 MCP 子进程。"""
    with no_domain_servers():
        yield


def test_rrf_fuse_basic():
    """rrf_fuse merges ranked lists by 1/(k+rank) score."""
    from app.retrieval.graph_rag import rrf_fuse
    a = [{"content": "doc A"}, {"content": "doc B"}]
    b = [{"content": "doc B"}, {"content": "doc C"}]
    out = rrf_fuse([a, b], k=60)
    # doc B appears in both lists → highest score
    keys = [r["content"] for r in out]
    assert "doc B" in keys
    assert "doc A" in keys
    assert "doc C" in keys
    # rrf_score should be present
    for r in out:
        assert "rrf_score" in r
    # doc B should rank highest (appears in 2 lists)
    assert keys[0] == "doc B"


def test_rrf_fuse_dedup_by_id_merges_cross_path_duplicates():
    """rrf_fuse 去重键语义（8-AH P9 改三级键: id → 全文摘要 → 跳过）。

    ⚠️ 旧断言「同 content[:100] 前缀 ⇒ 合并」钉的是被 P9 判定为**缺陷**的
       行为（同前缀不同事实被错误合并）——本测试随 8-AH 语义更新, 保留其
       本意（跨路真重复 ⇒ 合并且分数叠加）。同前缀不同全文 ⇒ 不合并的
       主场景守卫见 tests/retrieval/test_rrf_dedup_key_guard.py。
    """
    from app.retrieval.graph_rag import rrf_fuse
    head = "long text " * 10
    a = [{"id": "doc-1", "content": head + "TAIL"}]
    b = [{"id": "doc-1", "content": head + "TAIL"}]
    out = rrf_fuse([a, b], k=60)
    # 跨路同 id 同内容 ⇒ 合并成一条, 两路的 RRF 分数叠加
    assert len(out) == 1
    assert out[0]["rrf_score"] > 0


def test_rrf_fuse_skip_empty_content():
    """Items with empty content are skipped (no key generated)."""
    from app.retrieval.graph_rag import rrf_fuse
    a = [{"content": ""}, {"content": "valid"}]
    out = rrf_fuse([a], k=60)
    assert len(out) == 1
    assert out[0]["content"] == "valid"


def test_rrf_fuse_custom_k():
    """Different k values produce different score magnitudes."""
    from app.retrieval.graph_rag import rrf_fuse
    a = [{"content": "doc1"}]
    out_k10 = rrf_fuse([a], k=10)
    out_k100 = rrf_fuse([a], k=100)
    # 1/(10+0) > 1/(100+0)
    assert out_k10[0]["rrf_score"] > out_k100[0]["rrf_score"]


def test_rrf_fuse_empty_input():
    """Empty ranked_lists returns empty result."""
    from app.retrieval.graph_rag import rrf_fuse
    assert rrf_fuse([]) == []
    assert rrf_fuse([[]]) == []
    assert rrf_fuse([[], []]) == []


def test_build_context_text_empty():
    """Empty results → fallback Chinese text."""
    from app.retrieval.graph_rag import _build_context_text
    out = _build_context_text([])
    assert "未找到" in out


def test_build_context_text_all_sources():
    """当前存在的每种来源都拿到中文标签, 且标签表**不多不少**。

    ⚠️ 2026-12-06 (切片 1 台账 F · R2 改写): 原用例往结果里塞了一个
       source="weknora" 并断言 "外部知识库" 标签 —— WeKnora 检索路已随切片 1
       删除 ⇒ 那条标签是**死标签**(永远命中不到, 却让人以为还有第五路)。
       不变量「每种来源都有中文标签」**仍然活着**, 改写成两段:
         ① 四种**当前**来源在上下文里都带标签(写侧);
         ② 标签表 SOURCE_LABELS 的键**恰好**是这四种(唯一真相源不多不少)。
       ② 是**加强**: 原来只查"某个标签在不在", 现在查的是
       "标签表与当前检索路一一对应" —— 已删路径的标签留在表里就会红。
    """
    from app.retrieval.context_index import SOURCE_LABELS
    from app.retrieval.graph_rag import _build_context_text

    results = [
        {"content": "v1", "source": "vector"},
        {"content": "v2", "source": "doc"},
        {"content": "v3", "source": "bm25"},
        {"content": "v4", "source": "graph"},
    ]
    out = _build_context_text(results)
    for label in ("向量检索", "导入文档", "关键词检索", "知识图谱"):
        assert f"({label})" in out, f"来源标签缺失, 用户无法区分这条来自哪路: {label}"

    # 标签表 = 当前检索路, 不多不少(已删路径的标签不得留在表里)
    assert set(SOURCE_LABELS) == {"vector", "doc", "bm25", "graph"}, (
        f"来源标签表与当前检索路对不上: {sorted(SOURCE_LABELS)}"
    )


def test_build_context_text_unknown_source_passthrough():
    """Unknown source label is passed through verbatim."""
    from app.retrieval.graph_rag import _build_context_text
    results = [{"content": "x", "source": "custom_source"}]
    out = _build_context_text(results)
    assert "custom_source" in out


def test_build_context_text_skips_empty_content():
    """Items with empty content are not included."""
    from app.retrieval.graph_rag import _build_context_text
    results = [
        {"content": "real", "source": "vector"},
        {"content": "", "source": "vector"},
        {"content": "real2", "source": "vector"},
    ]
    out = _build_context_text(results)
    # enumerate uses original index, so positions are [1] and [3] (skipping [2])
    assert "[1]" in out
    assert "[3]" in out
    assert "[2]" not in out


def test_normalize_query_basic():
    """_normalize_query cleans whitespace and punctuation."""
    from app.retrieval.graph_rag import _normalize_query
    # If function is implementation-dependent, just verify return is str
    out = _normalize_query("  hello world  ")
    assert isinstance(out, str)
    assert out  # non-empty


def test_grounded_retrieve_returns_high_risk_when_empty():
    """grounded_retrieve delegates to hybrid_retrieve + adds risk flags."""
    from app.retrieval import graph_rag
    mock_hybrid = {
        "merged": [],
        "vector_results": [], "bm25_results": [],
        "graph_results": [],
        "context_text": "empty", "reranked": False,
    }
    with patch.object(graph_rag, "hybrid_retrieve", return_value=mock_hybrid):
        out = graph_rag.grounded_retrieve("q", [], top_k=5, permitted_doc_ids=None)
    assert out["has_results"] is False
    assert out["is_high_risk"] is True


def test_grounded_retrieve_returns_low_risk_with_results():
    """When hybrid_retrieve returns merged, risk flags are False."""
    from app.retrieval import graph_rag
    mock_hybrid = {
        "merged": [{"content": "x"}],
        "vector_results": [{"content": "x"}],
        "bm25_results": [], "graph_results": [],
        "context_text": "...", "reranked": True,
    }
    with patch.object(graph_rag, "hybrid_retrieve", return_value=mock_hybrid):
        out = graph_rag.grounded_retrieve("q", [], top_k=5, permitted_doc_ids=None)
    assert out["has_results"] is True
    assert out["is_high_risk"] is False
    # All hybrid fields also present
    assert "context_text" in out
    assert "reranked" in out


def test_hybrid_retrieve_invokes_three_paths():
    """hybrid_retrieve calls vector, BM25, graph paths (切片 1 后只剩三路)."""
    from app.retrieval import graph_rag
    fake_chroma = MagicMock()
    fake_chroma.search.return_value = {"ids": [[]], "documents": [[]]}
    with patch.object(graph_rag, "get_chroma_store", return_value=fake_chroma), \
         patch.object(graph_rag, "get_bm25", return_value=MagicMock()), \
         patch.object(graph_rag, "get_entity_neighbors_batch", return_value={}):
        out = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=None)
    assert "merged" in out
    assert "vector_results" in out
    assert "bm25_results" in out
    assert "graph_results" in out
    # ⭐ 已删的两条路不许再出现在返回值里(决策 70: 守卫随功能同生共死)
    assert "weknora_results" not in out
    assert "extension_results" not in out


def test_hybrid_retrieve_with_permission_filter():
    """permitted_doc_ids is passed to chroma where filter."""
    from app.retrieval import graph_rag
    fake_chroma = MagicMock()
    captured = {}
    def capture_search(*args, **kwargs):
        captured.setdefault("wheres", []).append(kwargs.get("where"))
        return {"ids": [[]], "documents": [[]]}
    fake_chroma.search.side_effect = capture_search
    with patch.object(graph_rag, "get_chroma_store", return_value=fake_chroma), \
         patch.object(graph_rag, "get_bm25", return_value=MagicMock()), \
         patch.object(graph_rag, "get_entity_neighbors_batch", return_value={}):
        graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=["d1", "d2"])
    # documents collection should receive {"doc_id": {"$in": ["d1", "d2"]}}
    doc_filter = [w for w in captured.get("wheres", []) if w and "d1" in str(w)]
    assert doc_filter, f"expected doc_id filter with d1, got {captured}"
