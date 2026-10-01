"""
================================================================
模块名: test_graph_rag_degradation.py
作用: 五路混合检索的降级汇总 —— 区分"故障"与"正常无命中"
级别: L0 单元测试
对应 SPEC: AGENTS.md #14 静默降级纪律的另一半
================================================================

问题: 五路检索各自 print 一行异常, 但**没有任何汇总**。
空结果有两种完全不同的含义:
  - 抛异常    = 故障。这路已死, 检索质量降级, 必须能被发现
  - 没命中    = 正常。这路本来就没匹配到, 不该告警

只按空列表统计会把故障报成"正常无命中"; 完全不统计则检索悄悄退化成只剩
一两路, 答案质量下降却零信号。两者都比"有汇总"糟。
"""

import logging

import pytest
from app.retrieval import graph_rag as gr


def _hit(source, n=2):
    return [{"source": source, "id": f"{source}-{i}", "content": f"c{i}", "score": 0.5}
            for i in range(n)]


class _Store:
    def __init__(self, hits=True, fail=False):
        self._hits, self._fail = hits, fail

    def search(self, **kwargs):
        if self._fail:
            raise RuntimeError("milvus down")
        if not self._hits:
            return {"ids": [], "distances": [], "documents": [], "metadatas": []}
        return {"ids": [["v1"]], "distances": [[0.1]],
                "documents": [["向量命中"]], "metadatas": [[{"doc_id": "d1"}]]}


class _BM25:
    """
    id 用真实的 "{doc_id}_chunk_{i}" 格式 —— 权限过滤的二次兜底是按这个
    格式 rsplit 出 owner 再比对的。用 "b0" 这种裸 id 测, 会因为压根没进
    过滤分支而假绿。

    ⚠️ 必须带 `ids` 属性: 生产 BM25Index 用它判断"索引是否为空",
    缺了会被 graph_rag 误判成空索引 → 每个用例都变成"故障"。
    """

    def __init__(self, fail=False, n=2):
        self._fail, self._n = fail, n
        self.ids = [f"doc{i}_chunk_0" for i in range(n)]

    def search(self, q, top_k=20):
        if self._fail:
            raise RuntimeError("bm25 down")
        return [{"id": f"doc{i}_chunk_0", "text": f"t{i}", "score": 0.5}
                for i in range(self._n)]


@pytest.fixture
def wired(monkeypatch):
    """把五路全部换成可控替身, 返回一个改配置并执行 retrieval 的闭包"""
    state = {}

    def configure(*, vector="ok", bm25="ok", weknora="ok", graph="ok"):
        monkeypatch.setattr(
            gr, "get_chroma_store",
            lambda: _Store(fail=vector == "fail", hits=vector == "ok"))
        monkeypatch.setattr(
            gr, "get_bm25", lambda: _BM25(fail=bm25 == "fail", n=2 if bm25 == "ok" else 0))
        monkeypatch.setattr(
            gr, "search_weknora",
            lambda q: (_ for _ in ()).throw(RuntimeError("down")) if weknora == "fail"
            else _hit("weknora"))
        monkeypatch.setattr(gr, "get_neo4j_driver", lambda: object())
        monkeypatch.setattr(
            gr, "get_entity_neighbors_batch",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")) if graph == "fail"
            else {"N": [{"node": {"name": "N", "description": "d"}, "relationship": "R"}]})
        monkeypatch.setattr(gr, "reranker", type("R", (), {
            "rerank": lambda self, q, docs, top_n: [
                {"index": i, "relevance_score": 1.0} for i in range(len(docs))]
        })())
        # 扩展源读的是真实 SQLite 里的用户配置。不隔离的话, 测试结果会随
        # 开发机上加了什么扩展源而变 —— 而"扩展源故障"正是本文件要断言的对象。
        #
        # ⚠️ 必须先 import 再打补丁: conftest 的 _reset_app_modules 每个测试前后
        # 清空 sys.modules 里的 app.*, 字符串路径 "app.api.extensions.list_enabled"
        # 解析到的可能是另一个模块对象, 补丁静默失效 (本文件踩过)。
        import app.api.extensions as ext_mod

        monkeypatch.setattr(ext_mod, "list_enabled", lambda: [])
        monkeypatch.setattr(ext_mod, "dispatch_query", lambda ext, q: _hit("ext"))
        state.update(vector=vector, bm25=bm25, weknora=weknora, graph=graph)

    return configure


class TestRecallPathNames:
    def test_paths_match_five_recall_lists(self):
        """
        RECALL_PATHS 靠**位置**与 recall_lists 对齐。改一处忘另一处,
        降级告警就会指向错误的路径 —— 比没有告警更误导人。
        """
        assert len(gr.RECALL_PATHS) == 5
        assert gr.RECALL_PATHS == ("vector", "bm25", "weknora", "graph", "extension")


class TestDegradationSummary:
    """
    注意前提: "无结果"对 graph / extension 两路是**正常**的 ——
    图谱路只从 linked_entities 取输入, 没链接实体时本就没有可查的;
    扩展源没配置时同理。所以"全健康"的基线是这三路有结果 + 那两路无结果。
    """

    def test_no_degradation_noise_when_healthy(self, wired, caplog):
        """
        有结果的路径不能产生降级噪音 —— 否则日常的"某路本来就没命中"
        会把真故障的告警淹掉, 告警也就没人看了。
        """
        wired()
        with caplog.at_level(logging.WARNING, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("支付网关有哪些功能？", [], permitted_doc_ids=None)
        assert [r for r in caplog.records if "故障=[" in r.message
                and "故障=无" not in r.message] == []
        assert not [r for r in caplog.records if "完全降级" in r.message]

    def test_failure_is_reported_as_fault_not_miss(self, wired, caplog):
        """
        ⭐ 核心断言: 向量路抛异常时, 汇总必须把它标成**故障**。
        标成"正常无命中"等于把检索质量下降说成正常, 这是最坏的一种报法。
        """
        wired(vector="fail")
        with caplog.at_level(logging.WARNING, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("支付网关有哪些功能？", [], permitted_doc_ids=None)
        hit = [r for r in caplog.records if "召回路径" in r.message]
        assert hit, "向量路失败必须产生降级汇总"
        assert "故障=['vector']" in hit[0].message, (
            f"向量路失败必须标为故障, 实际: {hit[0].message}")

    def test_partial_failure_names_the_dead_path(self, wired, caplog):
        wired(bm25="fail")
        with caplog.at_level(logging.WARNING, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("支付网关有哪些功能？", [], permitted_doc_ids=None)
        hit = [r for r in caplog.records if "召回路径" in r.message]
        assert hit and "故障=['bm25']" in hit[0].message

    def test_total_outage_is_error_level(self, wired, caplog):
        """
        ⭐ 全线降级是 ERROR 不是 WARNING —— 检索已经完全不可用,
        答案全靠 LLM 兜, 属于必须被立刻发现的故障。
        """
        wired(vector="fail", bm25="fail", weknora="fail", graph="fail")
        with caplog.at_level(logging.ERROR, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("支付网关有哪些功能？", [], permitted_doc_ids=None)
        assert [r for r in caplog.records if "完全降级" in r.message]

    def test_retrieval_still_returns_results_when_some_paths_die(self, wired):
        """
        降级契约本身不能被改坏: 一路挂了, 其余路的命中仍要正常返回。
        """
        wired(vector="fail")
        out = gr.hybrid_retrieve("支付网关有哪些功能？", [], permitted_doc_ids=None)
        assert out["bm25_results"], "BM25 路仍应返回结果"
        assert out["vector_results"] == []
        assert out["merged"], "融合结果不应为空"

    def test_permission_filter_still_applies_after_degradation(self, wired):
        """
        ⚠️ 安全不变量: 降级路径绝不能绕过权限过滤。
        向量路挂掉时, BM25 的二次兜底过滤必须仍然生效。

        过滤**只作用于用户文档**(faqs 是公开知识, WeKnora 有自己的鉴权,
        不走 permitted_doc_ids)。所以断言只看 vector/bm25 两路。
        """
        wired(vector="fail")
        out = gr.hybrid_retrieve("支付网关", [], permitted_doc_ids=[])
        assert out["bm25_results"] == [], "空 permitted_doc_ids 必须过滤掉 BM25 文档命中"
        assert out["vector_results"] == []
        assert all(item.get("source") != "doc" for item in out["merged"]), \
            "无权限时绝不能有任何用户文档进入结果"


class TestEmptyIndexIsFaultNotMiss:
    """
    ⭐ BM25 索引**存在但为空**时, get_bm25() 不报错也不打日志 (文件读到了),
    于是这路表现为"正常无命中"。但空索引 = 关键词路彻底失效
    (错误码/工单号全靠 BM25), 属于故障。必须能在检索层识别出来。
    """

    def test_empty_index_reported_as_fault(self, wired, monkeypatch, caplog):
        wired()
        monkeypatch.setattr(gr, "get_bm25", lambda: _BM25(n=0))
        with caplog.at_level(logging.ERROR, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("ERR-SYS5001 怎么处理？", [], permitted_doc_ids=None)
        assert any("BM25 索引为空" in r.getMessage() for r in caplog.records), \
            "空索引必须被报成故障, 不能归为正常无命中"

    def test_populated_index_is_not_flagged(self, wired, caplog):
        wired()
        with caplog.at_level(logging.ERROR, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("支付网关有哪些功能？", [], permitted_doc_ids=None)
        assert not [r for r in caplog.records if "BM25 索引为空" in r.getMessage()]


class TestEmptyIndexStillReturnsWithoutCrashing:
    def test_fault_reporting_does_not_break_retrieval(self, wired, monkeypatch):
        """报告故障 ≠ 抛异常 —— 降级契约不能因为多了告警而被破坏"""
        wired()
        monkeypatch.setattr(gr, "get_bm25", lambda: _BM25(n=0))
        out = gr.hybrid_retrieve("支付网关有哪些功能？", [], permitted_doc_ids=None)
        assert out["bm25_results"] == []
        assert isinstance(out["merged"], list)
