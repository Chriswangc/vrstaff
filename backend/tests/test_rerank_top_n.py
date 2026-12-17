"""
================================================================
测试: 重排预算（活路径 = app/agent/kernel/knowledge.py::_rerank）
================================================================
背景:
  旧的 `hybrid_retrieve` 对 RRF 融合后的全部 20 个候选跑 CPU cross-encoder
  重排 (1-4s, 全部发生在答案 LLM 开始之前, 直接计入 TTFT) ⇒ 重排 top_n
  收紧到 10: 精排只对进入 prompt 的头部候选有意义, 尾部候选本来就会被
  top_k 截掉。

不变量:
  1. 重排的预算 = **结果预算**（top_k）—— 不许拿候选总数去跑 cross-encoder;
  2. 更小的预算 ⇒ 只对头部候选打分, 结果仍按重排分排序;
  3. 结果条数 = 预算（不许超出）。

⚠️ 2026-12-10 (切片 5): 原来本文件守的是 `settings.RERANK_TOP_N`
   （默认 10）被 `graph_rag.hybrid_retrieve` 读取 —— 那个模块随 Milvus 一起
   退役 ⇒ 活路径 `knowledge._rerank` 的 top_n 取自**调用方的结果预算**
   （`search_documents(top_k=...)`）。

   ⇒ `settings.RERANK_TOP_N` **现在没有任何生产调用方**（它成了未接线的配置，
     已登记在交付报告里）。本文件改守活路径真正成立的那条不变量：
     **重排预算 = 结果预算**。
"""

import pytest


@pytest.fixture
def wired(monkeypatch):
    """把重排替身接到活路径上（真重排会加载数百 MB 权重，绝不能真跑）。"""
    import app.knowledge.retrieval.reranker as rr

    seen: dict = {}

    def _spy(query, documents, top_n=None):
        seen["query"] = query
        seen["n_texts"] = len(documents)
        seen["top_n"] = top_n
        # 真实重排器只返回 top_n 条（top_n 就是它的算力预算）
        picked = min(len(documents), top_n or len(documents))
        return [
            {"index": i, "relevance_score": 1.0 - i * 0.001}
            for i in range(picked)
        ]

    monkeypatch.setattr(rr, "rerank", _spy)
    return seen


def _candidates(n: int) -> list[dict]:
    return [
        {"id": f"d1_chunk_{i}", "text": f"c{i}", "score": 0.1, "doc_id": "d1", "title": "t"}
        for i in range(n)
    ]


@pytest.mark.parametrize("top_k", [1, 3, 5])
def test_rerank_budget_equals_the_result_budget(wired, top_k):
    """⭐ 重排的 top_n 必须取**结果预算**，不是候选总数。

    为什么: 候选有 20 条、结果只要 5 条 ⇒ 拿 20 当预算就是白烧 4 倍算力，
    而这段算力**全部计入 TTFT**（答案 LLM 开始之前）。
    """
    from app.agent.kernel.knowledge import _rerank

    out = _rerank("q", _candidates(15), top_k)

    assert wired["top_n"] == top_k, (
        f"重排 top_n 应取结果预算 top_k={top_k}, 实际 {wired['top_n']}"
    )
    assert wired["n_texts"] > top_k, (
        "测试前提不成立: 候选数应大于预算, 否则断言无区分度"
    )
    assert len(out) == top_k, f"结果条数应等于预算 {top_k}, 实际 {len(out)}"


def test_search_documents_passes_its_result_budget(wired, monkeypatch):
    """端到端: `search_documents(top_k=5)` ⇒ 重排只打分 5 条。

    ⭐ 这条守的是"预算真的从入口传到重排"（中间任何一环改用别的数都会红）。
    """
    from app.agent.kernel.knowledge import search_documents

    from tests._retrieval_doubles import bm25_hit, make_row, wire_retrieval

    wire_retrieval(
        monkeypatch,
        user_rows=[make_row(f"d1_chunk_{i}", f"正文{i}") for i in range(12)],
        bm25_hits=[bm25_hit(f"b1_chunk_{i}", f"关键词{i}") for i in range(12)],
    )

    result = search_documents("q", permitted_doc_ids=None, top_k=5)

    assert wired["top_n"] == 5, (
        f"重排预算应取入口的结果预算 5, 实际 {wired['top_n']}"
    )
    assert len(result.entries) == 5, (
        f"结果条数应等于预算 5, 实际 {len(result.entries)}"
    )
