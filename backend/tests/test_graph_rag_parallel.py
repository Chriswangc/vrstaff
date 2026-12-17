"""
================================================================
测试: 检索层的**故障隔离**与**权限三态**（活路径 = app/agent/kernel/knowledge.py）
================================================================

⚠️ 2026-12-10 (切片 5): 本文件原来测 `app/knowledge/retrieval/graph_rag.py` 的
   **三路并发化**（向量 / BM25 / 图谱 用线程池并发，总耗时 ≈ 最慢单路）。
   那个模块随 Milvus 一起退役，图谱也移出了融合（现在是**独立工具**）⇒
   活路径只剩两路文档召回（向量 / BM25）。

   ⇒ 原用例逐条改写：
   · 「慢路不拖快路（并发）」—— 活路径 `search_documents` 是**串行**两路
     （向量 → BM25），该性质已不成立 ⇒ **删除**，并在交付报告里登记为
     一处性能性质回退（TTFT 会被最慢的一路拖住）；
   · 「单路抛异常 → 其余路照常融合」→ 保留（活路径仍然成立）；
   · 「权限三态语义不变」→ 保留（活路径仍然成立）；
   · 「返回结构稳定」→ 保留（改测 `SearchResult.to_dict()`）。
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

    def configure(*, vector_fail=False, bm25_fail=False, user_rows=None, bm25_hits=None):
        store, index = wire_retrieval(
            monkeypatch,
            user_rows=user_rows if user_rows is not None
            else [make_row("d1_chunk_0", "文档内容")],
            bm25_hits=bm25_hits if bm25_hits is not None
            else [bm25_hit("d1_chunk_1", "wk 命中")],
            vector_fail=vector_fail,
            bm25_fail=bm25_fail,
        )
        install_reranker(monkeypatch, fake_reranker([1.0, 1.0]))
        return store, index

    return configure


def _search(permitted=None):
    from app.agent.kernel.knowledge import search_documents

    return search_documents("q", permitted_doc_ids=permitted, top_k=10)


def test_path_failure_registers_and_other_paths_still_merge(wired):
    """向量路抛异常 → 登记故障, 其余路结果照常融合 (约定 #14)"""
    wired(vector_fail=True)

    result = _search(permitted=["d1"])

    # 其他路结果照常融合
    assert any("wk" in (e.content or "") for e in result.entries), (
        f"向量路挂掉不应拖垮其余路, entries: {result.entries!r}"
    )
    # 故障登记: 汇总里必须把 vector 列为故障
    assert "vector" in result.failed_paths, (
        f"向量路故障必须出现在 failed_paths 里, 实际: {result.failed_paths}"
    )


def test_permitted_filtering_still_applies(wired):
    """权限三态语义不变: [] 全过滤用户文档 / 白名单只放行 / None 不过滤"""
    wired(
        user_rows=[make_row("d1_chunk_0", "文档内容")],
        bm25_hits=[bm25_hit("d1_chunk_1", "关键词内容")],
    )

    scoped = _search(permitted=["d1"])
    empty = _search(permitted=[])
    unscoped = _search(permitted=None)

    assert any("d1" in (e.source_id or "") for e in scoped.entries), (
        f"白名单内的 chunk 应可见: {scoped.entries!r}"
    )
    # [] = 过滤全部用户文档
    assert not any("d1" in (e.source_id or "") for e in empty.entries), (
        f"零权限用户不得看到文档 chunk: {empty.entries!r}"
    )
    # None = 显式不过滤（内部调用）
    assert any("d1" in (e.source_id or "") for e in unscoped.entries), (
        f"permitted=None 时不过滤: {unscoped.entries!r}"
    )


def test_return_shape_is_stable(wired):
    """返回结构与旧实现一致 (下游 /api/traces 与 chat 都读这些键)"""
    wired()

    result = _search(permitted=["d1"])
    payload = result.to_dict()

    for key in ("entries", "failed_paths", "total_candidates"):
        assert key in payload, f"返回值缺键: {key}"

    # ⭐ 已删的路不许再出现在返回值里
    for gone in ("weknora_results", "extension_results", "graph_results", "merged"):
        assert gone not in payload, f"已删路径的键还在: {gone}"


def test_a_broken_path_never_breaks_the_whole_retrieval(wired):
    """⭐ 一路故障**不得**让整条检索抛异常（降级契约）。"""
    wired(vector_fail=True, bm25_fail=True)

    result = _search(permitted=["d1"])

    assert set(result.failed_paths) == {"vector", "bm25"}
    assert result.entries == []


@pytest.mark.parametrize("permitted", [None, [], ["d1"]])
def test_search_never_raises_for_any_scope(wired, permitted):
    """任何检索范围都不得让检索层抛异常。"""
    wired()

    result = _search(permitted=permitted)

    assert isinstance(result.entries, list)
