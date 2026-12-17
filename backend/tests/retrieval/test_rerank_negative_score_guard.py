"""
================================================================
模块名: test_rerank_negative_score_guard.py
作用: 重排的负分语义 —— 精排不得被"未打分项的默认分"顶掉
级别: L0 单元测试
================================================================

缺陷（2026-10-21 审计发现）:

    旧实现里未参与重排的候选拿 **0.0** 当默认分:

        item["rerank_score"] = index_map.get(i, 0.0)
        fused.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)

    而 cross-encoder(bge-reranker-v2-m3) 输出的是 **logit, 可以为负**。
    于是 "负分的真候选" (被判为相关但分数低) 排在 "0.0 的没打分候选"
    (重排器**根本没看过**) 之后 → 精排把最相关的反而推出 top_k。

⭐ 本文件的三条纪律（切片 5 之后改测**活路径**
   `app/agent/kernel/knowledge.py::_rerank`）:
  1. 走**生产路径** `_rerank`，不测抽出来的辅助函数;
  2. 替身只替换**外部依赖**（重排模型），不替换被测逻辑;
  3. 负分是**有效判断**，不是"后端退化" —— 只有"全 0"才是无信号。
     判错这一条会把有效精排误判成故障 (静默降级), 那比原缺陷更糟。

⚠️ 2026-12-10 (切片 5): 原用例守的是 `app/knowledge/retrieval/graph_rag.py` 里
   `hybrid_retrieve` 的 `reranked` 标志与 `_UNSCORED_RERANK_SCORE` 哨兵常量
   —— 那个模块随 Milvus 一起退役 ⇒ 被守的调用方不存在 ⇒ 相关断言删除。
   留下来的不变量（负分候选不被默认分顶掉、全负分是有效判断、没打分就
   不许凭空给分）改写到活路径上，判据没变弱：
     · 活路径里"未打分的候选"**根本不会进结果**（重排器没返回它 ⇒ 丢弃），
       ⇒ "默认 0.0 分"这个坑在结构上就不存在了（用行为断言钉住）；
     · 负分候选**必须留在结果里**且分数为负（原样透传）。
"""

import logging

import pytest


def _candidates(n: int = 6) -> list[dict]:
    """造 n 个融合候选（形状对齐 `knowledge._rrf_fuse` 的产物）。"""
    return [
        {
            "id": f"d1_chunk_{i}",
            "text": f"c{i}",
            "score": 1.0 / (60 + i + 1),
            "doc_id": "d1",
            "title": f"标题{i}",
        }
        for i in range(n)
    ]


def _install_rerank(monkeypatch, rows: list[dict] | None = None, error: Exception | None = None):
    """把重排替身接到活路径上（`app.knowledge.retrieval.reranker.rerank`）。

    ⚠️ 真重排会加载数百 MB 的 cross-encoder 权重 ⇒ 测试期绝不能真跑。
    """
    import app.knowledge.retrieval.reranker as rr

    def _fake(query, documents, top_n=None):
        if error is not None:
            raise error
        return list(rows or [])

    monkeypatch.setattr(rr, "rerank", _fake)


def test_negative_score_candidate_is_kept(monkeypatch):
    """核心: 负分(有效判断)必须**留在结果里**, 且分数原样为负。

    旧实现的坑是"负分被 0.0 默认分反超 ⇒ 被挤出 top_k";
    活路径里负分候选被保留 ⇒ 坑不存在。
    """
    from app.agent.kernel.knowledge import _rerank

    _install_rerank(monkeypatch, [{"index": 0, "relevance_score": -2.0}])

    out = _rerank("q", _candidates(3), 3)

    assert len(out) == 1, f"负分候选被丢掉了: {out}"
    assert out[0]["score"] == -2.0, f"负分被改写成 {out[0]['score']}"
    assert out[0]["text"] == "c0"


def test_all_negative_scores_still_rank_by_score(monkeypatch):
    """全负分 = 模型在工作且判定"都不相关" → **有效判断**, 不许当故障降级。

    若把"全负"误判成"后端没给信号", 就会静默丢掉精排 —— 那比原缺陷更糟。
    """
    from app.agent.kernel.knowledge import _rerank

    # 真实重排器按分数降序返回: c5(-1) 最前, c0(-6) 最后
    rows = [
        {"index": 5, "relevance_score": -1.0},
        {"index": 4, "relevance_score": -2.0},
        {"index": 3, "relevance_score": -3.0},
        {"index": 2, "relevance_score": -4.0},
        {"index": 1, "relevance_score": -5.0},
        {"index": 0, "relevance_score": -6.0},
    ]
    _install_rerank(monkeypatch, rows)

    out = _rerank("q", _candidates(6), 6)

    assert [c["text"] for c in out] == ["c5", "c4", "c3", "c2", "c1", "c0"], (
        f"负分必须真的参与排序, 实际顺序: {[c['text'] for c in out]}"
    )
    assert all(c["score"] < 0 for c in out), "负分被改写成了非负分"


def test_unscored_candidates_are_never_given_a_default_score(monkeypatch):
    """没参与重排的候选**不许**凭空拿到一个 0.0 默认分。

    ⭐ 活路径的口径比旧实现更硬：重排器没返回的候选**直接不进结果**
       （不是"带着 0 分留在结果里"）⇒ "负分被 0 分反超"在结构上不可能。
    """
    from app.agent.kernel.knowledge import _rerank

    _install_rerank(monkeypatch, [{"index": 0, "relevance_score": -2.0}])

    out = _rerank("q", _candidates(6), 6)

    assert [c["text"] for c in out] == ["c0"], (
        f"未打分的候选混进了结果: {[c['text'] for c in out]}"
    )
    for item in out:
        assert item["score"] == -2.0, "分数必须来自重排器, 不是默认分"


def test_backend_failure_degrades_to_rrf_order(monkeypatch, caplog):
    """重排后端不可用 ⇒ **保序降级**（RRF 原序）+ 留下可观测的日志。

    ⭐ 这是活路径唯一的降级形态：`knowledge._rerank` 捕获异常后返回
       `candidates[:top_k]`（原序），并打一行日志 ——
       降级**不许**静默（否则"精排整层缺失"这件事永远查不出来）。
    """
    from app.agent.kernel.knowledge import _rerank

    _install_rerank(monkeypatch, error=RuntimeError("重排后端不可用"))

    with caplog.at_level(logging.INFO, logger="app.agent.kernel.knowledge"):
        out = _rerank("q", _candidates(6), 3)

    assert [c["text"] for c in out] == ["c0", "c1", "c2"], (
        f"降级必须保 RRF 原序, 实际: {[c['text'] for c in out]}"
    )
    assert any("重排不可用" in r.getMessage() for r in caplog.records), (
        "精排降级必须留日志 —— 静默降级比不降级更难查"
    )


def test_empty_candidates_short_circuit(monkeypatch):
    """没有候选时不该去调重排器（空跑一趟模型）。"""
    from app.agent.kernel.knowledge import _rerank

    called = {"n": 0}

    def _fake(query, documents, top_n=None):
        called["n"] += 1
        return []

    import app.knowledge.retrieval.reranker as rr

    monkeypatch.setattr(rr, "rerank", _fake)

    assert _rerank("q", [], 5) == []
    assert called["n"] == 0, "空候选时不该调用重排器"


@pytest.mark.parametrize("top_k", [1, 3, 5])
def test_rerank_respects_the_result_budget(monkeypatch, top_k):
    """重排只对**进入结果预算**的候选打分（性能预算不许被绕过）。"""
    from app.agent.kernel.knowledge import _rerank

    seen: dict = {}

    def _fake(query, documents, top_n=None):
        # ⚠️ 真实重排器只返回 top_n 条（top_n 就是它的算力预算）
        seen["top_n"] = top_n
        seen["n"] = len(documents)
        picked = min(len(documents), top_n or len(documents))
        return [{"index": i, "relevance_score": 1.0 - i * 0.1} for i in range(picked)]

    import app.knowledge.retrieval.reranker as rr

    monkeypatch.setattr(rr, "rerank", _fake)

    out = _rerank("q", _candidates(10), top_k)

    assert seen["top_n"] == top_k, f"重排预算应取结果预算 top_k={top_k}, 实际 {seen['top_n']}"
    assert len(out) == top_k
