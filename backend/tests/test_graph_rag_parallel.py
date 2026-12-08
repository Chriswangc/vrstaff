"""
================================================================
测试: graph_rag — 三路召回并发化 (性能深度包 TDD)
================================================================
背景:
  召回路径逐个串行 try 块执行, 总检索耗时 = 各路之和。任一路变慢
  (Neo4j 卡 / BM25 索引慢) 都直接叠加进 TTFT。

⚠️ 切片 1 之后: WeKnora 路与扩展源路已删, 召回只剩**三路**
   (向量 / BM25 / 图谱)。并发化本身没变, 只是参与并发的路少了。

不变量 (并发化后必须原样保留):
  1. 慢路不拖快路: 总耗时 ≈ 最慢单路, 而非各路之和
  2. 单路抛异常 → failed_paths 登记 + 其余路结果照常融合 (约定 #14)
  3. 权限三态语义不变: permitted 过滤仍然生效 (向量/BM25/图谱)
  4. scope_exempt_paths 仍出现在返回值 (豁免可观测; 当前恒为空列表)
  5. 返回结构不变 (vector/bm25/graph/merged/context_text/reranked)
================================================================
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

_DELAY = 0.4


class _FakeStore:
    """向量路替身: documents 集合返回 3 个 d1 的 chunk, faqs 返回 1 条"""

    def search(self, collection_name="documents", query="", n_results=20, where=None):
        if collection_name == "faqs":
            return {
                "ids": [["faq-0"]],
                "distances": [[0.1]],
                "documents": [["FAQ 答案内容"]],
                "metadatas": [[{"doc_name": "faq"}]],
            }
        return {
            "ids": [[f"d1_chunk_{i}" for i in range(3)]],
            "distances": [[0.2, 0.3, 0.4]],
            "documents": [[f"文档内容{i}" for i in range(3)]],
            "metadatas": [[{"doc_id": "d1", "doc_name": "测试文档"} for _ in range(3)]],
        }


class _FakeBM25:
    """BM25 路替身: 索引非空(否则会被判"空索引=故障"), 命中为空"""

    ids = ["b0"]

    def search(self, query, top_k=20):
        return []


class _FakeDriver:
    def session(self):
        raise RuntimeError("graph path not exercised in this test")


def _patch_common(monkeypatch, graph_neighbors=None, store=None, bm25=None):
    """三路全 mock (绝不打真实模型/网络), 可按路注入延时与故障"""
    from app.retrieval import graph_rag

    monkeypatch.setattr(graph_rag, "get_chroma_store", lambda: store or _FakeStore())
    monkeypatch.setattr(graph_rag, "get_bm25", lambda: bm25 or _FakeBM25())
    monkeypatch.setattr(graph_rag, "get_neo4j_driver", lambda: _FakeDriver())
    monkeypatch.setattr(
        graph_rag, "get_entity_neighbors_batch",
        graph_neighbors if graph_neighbors is not None else (lambda *a, **k: {}),
    )
    # ⭐ reranker 必须 mock: 它会加载真的 bge-reranker 模型 (数百 MB)
    monkeypatch.setattr(
        graph_rag.reranker, "rerank",
        lambda q, texts, top_n=0: [
            {"index": i, "relevance_score": 1.0} for i in range(len(texts))
        ],
    )
    return graph_rag


class _SlowBM25:
    """BM25 替身: search 睡 _DELAY 秒后返回空命中"""

    ids = ["b0"]

    def __init__(self, delay=_DELAY):
        self._delay = delay

    def search(self, query, top_k=20):
        time.sleep(self._delay)
        return []


def test_slow_paths_do_not_drag_fast_paths(monkeypatch):
    """两条慢路 (BM25 + 图谱 各 0.4s) 并发后总耗时 ≈0.45s, 串行则 ≥0.85s"""
    def _slow_graph(*a, **k):
        time.sleep(_DELAY)
        return {}

    graph_rag = _patch_common(
        monkeypatch, graph_neighbors=_slow_graph, bm25=_SlowBM25(),
    )

    # ⭐ 必须给一条已链接实体, 否则图谱路整个不执行, 计时测试没有区分度
    linked = [{"canonical": "VPN网关", "label": "Product", "linked": True}]

    t0 = time.perf_counter()
    out = graph_rag.hybrid_retrieve("q", linked, permitted_doc_ids=["d1"])
    elapsed = time.perf_counter() - t0

    assert elapsed < 0.7, (
        f"三路应并发执行 (≈最慢单路 {_DELAY}s), 串行为各路之和 ≥0.85s, 实际 {elapsed:.2f}s"
    )
    assert out["merged"] is not None


def test_path_failure_registers_and_other_paths_still_merge(monkeypatch, caplog):
    """向量路抛异常 → 登记故障, 其余路结果照常融合 (约定 #14)"""
    import logging

    class _BrokenStore:
        def search(self, **kw):
            raise ConnectionError("Milvus 挂了(模拟)")

    class _HitBM25:
        ids = ["b1"]

        def search(self, query, top_k=20):
            return [{"id": "b1", "text": "wk 命中", "score": 0.9}]

    graph_rag = _patch_common(monkeypatch, store=_BrokenStore(), bm25=_HitBM25())

    with caplog.at_level(logging.WARNING, logger="app.retrieval.graph_rag"):
        out = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=["d1"])

    # 其他路结果照常融合
    assert any("wk" in (m.get("content") or "") for m in out["merged"]), (
        f"向量路挂掉不应拖垮其余路, merged: {out['merged']!r}"
    )
    # 故障登记: 汇总告警里必须把 vector 列为故障
    summary = [r.message for r in caplog.records if "召回路径" in r.message]
    assert summary and "'vector'" in summary[0], (
        f"向量路故障必须出现在汇总告警里, 实际: {[r.message for r in caplog.records]}"
    )


def test_permitted_filtering_still_applies_after_parallelization(monkeypatch):
    """权限三态语义不变: [] 全过滤 / 白名单只放行 (并发化不得放宽权限)"""
    graph_rag = _patch_common(monkeypatch)

    scoped = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=["d1"])
    empty = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=[])
    unscoped = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=None)

    assert any("d1" in (m.get("id") or "") for m in scoped["merged"]), (
        f"白名单内的 chunk 应可见: {scoped['merged']!r}"
    )
    # [] = 过滤全部用户文档; faq 豁免仍在 → 只有 faq 留存
    assert not any("d1" in (m.get("id") or "") for m in empty["merged"]), (
        f"零权限用户不得看到文档 chunk: {empty['merged']!r}"
    )
    assert "scope_exempt_paths" in scoped and "scope_exempt_paths" in unscoped


def test_return_shape_is_stable(monkeypatch):
    """返回结构与并发化前一致 (下游 /api/traces 与 chat 都读这些键)"""
    graph_rag = _patch_common(monkeypatch)

    out = graph_rag.hybrid_retrieve("q", [], permitted_doc_ids=["d1"])

    for key in ("vector_results", "bm25_results", "graph_results",
                "merged", "context_text", "reranked", "scope_exempt_paths",
                "judgment_gate_stats"):
        assert key in out, f"返回值缺键: {key}"

    # ⭐ 切片 1: 已删的两条路不许再出现在返回值里
    assert "weknora_results" not in out
    assert "extension_results" not in out
