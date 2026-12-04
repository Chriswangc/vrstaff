"""
================================================================
模块名: test_rerank_negative_score_guard.py
作用: 重排的负分语义 —— 精排不得被"未打分项的默认分"顶掉
级别: L0 单元测试
对应 SPEC: AGENTS.md #14.1.2「召回到了 ≠ 拿到了正文」的同族 —— 「打分�� ≠ 打好了分」
================================================================

缺陷（2026-10-21 审计发现，已复核到源码行）:

    graph_rag.py 里未参与重排的候选拿 **0.0** 当默认分:

        item["rerank_score"] = index_map.get(i, 0.0)
        fused.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)

    而 cross-encoder(bge-reranker-v2-m3) 输出的是 **logit, 可以为负**。
    于是 "负分的真候选" (被判为相关但分数低) 排在 "0.0 的没打分候选"
    (重排器**根本没看过**) 之后 → 精排把最相关的反而推出 top_k,
    而 reranked 仍对外报 True —— 对外谎报"精排已生效"。

⭐ 本文件的三条纪律:
  1. 走**生产路径** hybrid_retrieve, 不测抽出来的辅助函数;
  2. 替身只替换**外部依赖**(向量库/BM25/重排模型), 不替换被测逻辑;
  3. 负分是**有效判断**, 不是"后端退化" —— 只有"全 0"才是无信号。
     判错这一条会把有效精排误判成故障 (静默降级), 那比原缺陷更糟。
"""

import pytest
from app.retrieval import graph_rag as gr


class _VectorStore:
    """返回 N 条向量命中 —— ids/distances/documents/metadatas 都是 [[...]] 结构。"""

    def __init__(self, n: int):
        self._n = n

    def search(self, **kwargs):
        ids = [f"v{i}" for i in range(self._n)]
        return {
            "ids": [ids],
            "distances": [[0.1 * (i + 1) for i in range(self._n)]],
            "documents": [[f"c{i}" for i in range(self._n)]],
            "metadatas": [[{"doc_id": "d1"} for _ in range(self._n)]],
        }


class _FailBM25:
    """BM25 故障(不是无命中) —— 不往融合结果里塞任何条目。"""

    ids = ["x"]

    def search(self, q, top_k=20):
        raise RuntimeError("bm25 down")


@pytest.fixture
def wired(monkeypatch):
    """五路全部接线: 只让向量路有内容, 其余可控地空/故障。"""

    def configure(rerank_result, n=6):
        monkeypatch.setattr(gr, "get_chroma_store", lambda: _VectorStore(n))
        monkeypatch.setattr(gr, "get_bm25", lambda: _FailBM25())
        monkeypatch.setattr(gr, "search_weknora", lambda q: [])
        monkeypatch.setattr(gr, "get_neo4j_driver", lambda: object())
        monkeypatch.setattr(gr, "get_entity_neighbors_batch", lambda *a, **k: {})
        monkeypatch.setattr(
            gr, "reranker",
            type("R", (), {"rerank": lambda self, q, docs, top_n: rerank_result})(),
        )
        # 扩展源读真实 SQLite 的用户配置 → 必须隔离, 否则结果随开发机配置漂移
        import app.api.extensions as ext_mod

        monkeypatch.setattr(ext_mod, "list_enabled", lambda: [])

    return configure


def _run():
    return gr.hybrid_retrieve(
        question="q",
        linked_entities=[],
        top_k=6,
        permitted_doc_ids=None,  # 无权限上下文的内部调用 → 显式不过滤
    )


def test_negative_score_item_beats_unscored_item(wired):
    """核心: 负分(有效判断)必须排在"没被打分"之前。

    旧实现: 未打分项默认 0.0 → 负分真候选被反超 → merged[0] 是重排器
    从没看过的 c2。
    """
    wired([{"index": 0, "relevance_score": -2.0}, {"index": 1, "relevance_score": -3.0}])
    merged = _run()["merged"]
    contents = [m.get("content") for m in merged]

    assert contents[:2] == ["c0", "c1"], (
        f"负分候选必须排在未打分候选之前, 实际顺序: {contents}"
    )
    assert contents[2:] == ["c2", "c3", "c4", "c5"], (
        f"未打分候选之间应保持 RRF 原序, 实际顺序: {contents}"
    )


def test_unscored_items_do_not_carry_rerank_score(wired):
    """未参与重排的候选**不带** rerank_score —— 避免 0.0 默认分流到 JSON/前端。"""
    wired([{"index": 0, "relevance_score": -2.0}])
    merged = _run()["merged"]

    unscored = [m for m in merged if m.get("content") in {"c1", "c2", "c3", "c4", "c5"}]
    assert unscored, "测试前提不成立: 没有未打分候选"
    for item in unscored:
        assert "rerank_score" not in item, (
            f"未打分候选不该带 rerank_score: {item.get('content')}"
        )
    scored = [m for m in merged if m.get("content") == "c0"]
    assert scored and scored[0]["rerank_score"] == -2.0


def test_all_negative_scores_still_rank_by_score(wired):
    """全负分 = 模型在工作且判定"都不相关" → **有效判断**, 不许当故障降级。

    若把"全负"误判成"后端没给信号", 就会静默丢掉精排 —— 那比原缺陷更糟
    (对外还谎报"精排未生效", 而实际是模型给出了判断)。
    """
    # index i 打分 -(6-i) → c0 最低(-6), c5 最高(-1)
    wired([{"index": i, "relevance_score": float(-(6 - i))} for i in range(6)])
    result = _run()

    assert result["reranked"] is True, "全负分是有效判断, 不该退化成'精排未生效'"
    contents = [m.get("content") for m in result["merged"]]
    assert contents[0] == "c5", f"负分必须真的参与排序, 实际首位: {contents[0]}"
    assert contents == ["c5", "c4", "c3", "c2", "c1", "c0"]


def test_all_zero_scores_degrade_to_rrf_order(wired):
    """全 0 分 = 后端没给出任何区分度 → 降级保 RRF 序, 且**不谎报**已精排。"""
    wired([{"index": i, "relevance_score": 0.0} for i in range(6)])
    result = _run()

    assert result["reranked"] is False, "全 0 分必须走降级(保 RRF 序), 不能报已精排"
    contents = [m.get("content") for m in result["merged"]]
    assert contents == ["c0", "c1", "c2", "c3", "c4", "c5"]
    for item in result["merged"]:
        assert "rerank_score" not in item, "降级后不该残留 rerank_score"


def test_source_does_not_reintroduce_zero_default():
    """结构守卫: 源码里不许再出现 `index_map.get(i, 0.0)` 这种默认分。

    ⭐ 行为守卫已经覆盖了后果, 这条守的是**形态** —— 防止有人用别的写法
    (比如 `or 0.0`) 把同一个坑再挖一遍。
    """
    import inspect

    src = inspect.getsource(gr)
    assert "index_map.get(i, 0.0)" not in src, (
        "未打分候选又拿回 0.0 默认分了 —— 负分候选会被反超"
    )
    assert "_UNSCORED_RERANK_SCORE" in src, "哨兵常量被删了"
