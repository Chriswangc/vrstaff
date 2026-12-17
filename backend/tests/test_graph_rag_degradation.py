"""
================================================================
模块名: test_graph_rag_degradation.py
作用: 检索降级汇总 —— 区分"故障"与"正常无命中"
级别: L0 单元测试
================================================================

问题: 各路检索各自打一行异常, 但**没有任何汇总**。
空结果有两种完全不同的含义:
  - 抛异常    = 故障。这路已死, 检索质量降级, 必须能被发现
  - 没命中    = 正常。这路本来就没匹配到, 不该告警

只按空列表统计会把故障报成"正常无命中"; 完全不统计则检索悄悄退化成只剩
一两路, 答案质量下降却零信号。两者都比"有汇总"糟。

⚠️ 2026-12-10 (切片 5): 原来守的是 `app/knowledge/retrieval/graph_rag.py::hybrid_retrieve`
   的三路（向量 / BM25 / 图谱）降级汇总 —— 那个模块随 Milvus 一起退役，
   且图谱已从融合里移出（现在是**独立工具**）⇒ 活路径只剩两路文档召回
   （向量 / BM25），改测 `app/agent/kernel/knowledge.py`：
     · `search_documents` —— 故障登记在 `SearchResult.failed_paths`
     · `search_degradations` —— 故障的**唯一**判定口径（内核图路与任务路径共用）
   纪律没变：故障必须被**指名道姓**地报出来，正常无命中不许报成故障。
"""

import logging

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
    """把两路召回 + 重排全换成可控替身，返回一个改配置并执行检索的闭包。"""

    def configure(*, vector="ok", bm25="ok"):
        store, index = wire_retrieval(
            monkeypatch,
            user_rows=[make_row("d1_chunk_0", "文档正文")],
            bm25_hits=[bm25_hit("d2_chunk_0", "关键词正文")],
            vector_fail=(vector == "fail"),
            bm25_fail=(bm25 == "fail"),
        )
        install_reranker(monkeypatch, fake_reranker([1.0]))
        return store, index

    return configure


def _search(permitted=None, question="支付网关有哪些功能？"):
    from app.agent.kernel.knowledge import search_documents

    return search_documents(
        question,
        permitted_doc_ids=permitted,
        top_k=5,
    )


class TestRecallPathNames:
    def test_healthy_result_names_no_failed_path(self, wired):
        """⭐ 健康的检索不许登记任何故障路径（否则告警全是噪音，没人看）。"""
        from app.agent.kernel.knowledge import search_degradations

        wired()
        result = _search()

        assert result.failed_paths == []
        assert search_degradations(result) == []


class TestDegradationSummary:
    """
    注意前提: "无结果"对一路来说是**正常**的 —— 这路本来就没匹配到。
    所以"全健康"的基线是**两路都有结果**。
    """

    def test_failure_is_reported_as_fault_not_miss(self, wired):
        """
        ⭐ 核心断言: 向量路抛异常时, 汇总必须把它标成**故障**。
        标成"正常无命中"等于把检索质量下降说成正常, 这是最坏的一种报法。
        """
        from app.agent.kernel.knowledge import search_degradations

        wired(vector="fail")
        result = _search()

        assert "vector" in result.failed_paths, (
            f"向量路失败必须登记为故障路径, 实际: {result.failed_paths}"
        )
        degradations = search_degradations(result)
        assert degradations, "向量路失败必须产生降级记录"
        assert "vector" in degradations[0]["reason"]
        assert degradations[0]["stage"] == "retrieval"

    def test_partial_failure_names_the_dead_path(self, wired):
        from app.agent.kernel.knowledge import search_degradations

        wired(bm25="fail")
        result = _search()

        assert "bm25" in result.failed_paths
        assert "bm25" in search_degradations(result)[0]["reason"]

    def test_total_outage_names_both_paths(self, wired):
        """全线降级: 两条路都登记, 且**明确说不可用**, 不许说"未命中"。"""
        from app.agent.kernel.knowledge import format_entries, search_degradations

        wired(vector="fail", bm25="fail")
        result = _search()

        assert set(result.failed_paths) == {"vector", "bm25"}
        assert result.entries == []
        text = format_entries(result)
        assert "[KB_EMPTY]" not in text, (
            "全线不可用 ≠ 知识库未命中 —— 说成未命中会让模型编一个"
            "'没有相关资料'的答案"
        )
        assert "不可用" in text
        assert search_degradations(result), "全线降级必须留下降级记录"

    def test_retrieval_still_returns_results_when_some_paths_die(self, wired):
        """
        降级契约本身不能被改坏: 一路挂了, 其余路的命中仍要正常返回。
        """
        wired(vector="fail")
        result = _search()

        assert [e.source_id for e in result.entries] == ["d2_chunk_0"], (
            f"向量路挂掉后 BM25 的命中仍应返回, 实际: {result.entries!r}"
        )

    def test_permission_filter_still_applies_after_degradation(self, wired):
        """
        ⚠️ 安全不变量: 降级路径绝不能绕过权限过滤。
        向量路挂掉时, BM25 的二次兜底过滤必须仍然生效。
        """
        wired(vector="fail")
        result = _search(permitted=[])

        assert result.entries == [], (
            f"无权限时绝不能有任何用户文档进入结果: {result.entries!r}"
        )

    def test_empty_result_without_fault_is_not_a_degradation(self, wired, monkeypatch):
        """两路都跑通但**没有命中** ⇒ 不是降级（降级记录必须为空）。"""
        from app.agent.kernel.knowledge import search_degradations

        wire_retrieval(monkeypatch, user_rows=[], bm25_hits=[])
        install_reranker(monkeypatch, fake_reranker([1.0]))

        result = _search()

        assert result.entries == []
        assert result.failed_paths == []
        assert search_degradations(result) == [], (
            "正常无命中不许报成降级 —— 否则告警全是噪音"
        )


class TestMissingBm25IndexIsObservable:
    """
    ⭐ BM25 索引文件**不存在**时, `get_bm25()` 不抛异常（它返回空索引并继续跑），
    于是检索层看到的是"这一路没命中" —— 正常无命中。
    但索引没了 = 关键词路彻底失效（错误码/工单号全靠 BM25）⇒ 属于故障。

    ⭐ 活路径的口径: 故障**必须可观测**（bm25 模块打 error 日志），
       而不是被当成"正常无命中"悄悄咽掉。
    """

    def test_missing_index_is_logged_as_error(self, tmp_path, monkeypatch, caplog):
        from app.config import settings

        monkeypatch.setattr(settings, "BM25_INDEX_PATH", str(tmp_path / "不存在.json"))

        with caplog.at_level(logging.ERROR, logger="app.knowledge.retrieval.bm25"):
            from app.knowledge.retrieval.bm25 import get_bm25

            get_bm25()

        assert any("索引文件不存在" in r.getMessage() for r in caplog.records), (
            "BM25 索引缺失必须被报成 error —— 否则这一路彻底失效却零信号"
        )

    def test_missing_index_does_not_break_retrieval(self, tmp_path, monkeypatch):
        """报告故障 ≠ 抛异常 —— 降级契约不能因为多了告警而被破坏。

        ⚠️ 这里**不**替换 BM25（就用真的 `get_bm25` 走"索引缺失"的降级路径），
        只替换向量库 —— 被测的是"索引没了，检索仍然能跑"。
        """
        from app.config import settings

        from tests._retrieval_doubles import FakeVectorStore, install_vector_store

        monkeypatch.setattr(settings, "BM25_INDEX_PATH", str(tmp_path / "不存在.json"))
        install_vector_store(
            monkeypatch,
            FakeVectorStore(user_rows=[make_row("d1_chunk_0", "文档正文")]),
        )
        install_reranker(monkeypatch, fake_reranker([1.0]))

        result = _search()

        assert [e.source_id for e in result.entries] == ["d1_chunk_0"]
