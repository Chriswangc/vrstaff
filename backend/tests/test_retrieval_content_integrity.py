"""
================================================================
模块名: test_retrieval_content_integrity.py
作用: 检索链路的"内容完整性"守卫 —— 召回到了 ≠ 拿到了正文
级别: L0 单元测试
================================================================

背景 (2026-10-20 浏览器级回归实测):
  浏览器级问答用例的答案是"抱歉, 我目前的知识库中没有找到相关系统文档" +
  转人工, 而不是假 LLM 的回声。后端日志里五路召回的汇总是:
      故障=['bm25','extension'] 正常无命中=['graph','weknora'] 存活=['vector']
  —— vector 路"存活", 却一条都没进最终结果。

根因: `chroma_store.search()` 调 Milvus 的 `collection.search()` 时**没传
  `output_fields`**。pymilvus 3.0.2 的 `Collection.search` 把
  `output_fields=None` **原样**传给服务端 (`conn.search(output_fields=...)`),
  不做默认值填充; Milvus 此时**只返回主键** →
      h.entity.get("document") → None
        → 整条向量路的 content 全空
        → rrf_fuse 把空 content 的条目**全部丢弃** (key 为空则 continue)
        → 融合结果为空
        → 检索判定"没查到相关文档" → 兜底文案 + 转人工

⭐ 这条失效链上**每一层自检都是绿的**:
  · 向量路返回了 20 个 id (看起来活得好好的)
  · 降级汇总把 vector 列为"存活" —— 它只看**列表非空**, 不看 content
  · BM25 路正常
  · 连 LLM 都没被调用 (高风险分支直接给兜底文案)
所以它只能由**守卫**钉住, 靠人看日志是抓不住的。

本文件钉住的三条不变量:
  1. search 必须显式请求正文列 (document/meta_str) —— 改回去就红
  2. "召回到条目但正文全空"必须报成**故障**, 不能报成"正常无命中"或"存活"
  3. Milvus 调用超预算必须降级抛错, 不能把请求挂死

⚠️ 替身纪律: 本文件的 Milvus 替身**忠实模拟"只回 output_fields 点名的列"**。
  用一个"什么都返回"的宽松替身, 即使生产代码忘了传 output_fields, 替身
  也会把正文喂回来 → 用例永远绿 → 守卫是假的。
  **替身比生产更宽容 = 假绿。** (与 test_chroma_store.py 同款纪律)
"""

import inspect
import logging
import time
from unittest.mock import MagicMock

import pytest
from app.retrieval import chroma_store as cs
from app.retrieval import graph_rag as gr

# ============================================================
# Milvus 语义替身
# ============================================================

class _Hit:
    """Milvus hit 的最小形状: id / distance / entity。"""

    def __init__(self, pk, distance, entity):
        self.id = pk
        self.distance = distance
        self.entity = entity


class _MilvusLikeCollection:
    """⭐ 忠实模拟 Milvus: **只回 output_fields 点名的列**, 其余一律没有。"""

    def __init__(self, rows, hang_seconds=0.0):
        self._rows = rows
        self._hang = hang_seconds
        self.calls = []

    def search(self, data=None, anns_field=None, param=None, limit=None,
               expr=None, output_fields=None, **kwargs):
        self.calls.append({
            "output_fields": output_fields,
            "expr": expr,
            "limit": limit,
        })
        if self._hang:
            time.sleep(self._hang)
        wanted = set(output_fields or [])
        hits = []
        for row in self._rows:
            entity = {}
            if "document" in wanted:
                entity["document"] = row["document"]
            if "meta_str" in wanted:
                entity["meta_str"] = row["meta_str"]
            hits.append(_Hit(row["id"], row["distance"], entity))
        return [hits]


def _row(pk="faq-1", document="报销流程正文", meta='{"doc_id": "d1"}', distance=0.11):
    return {"id": pk, "document": document, "meta_str": meta, "distance": distance}


def _store_with(collection, monkeypatch):
    """造一个只依赖替身的 ChromaStore (不碰网络/模型/磁盘)。"""
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    fake._get_or_create_collection = MagicMock(return_value=collection)
    # ⚠️ 嵌入必须打桩: 真调用会去 D: 加载 2GB 权重, 且外接盘坏态时永不返回。
    monkeypatch.setattr(cs.embedding_client, "embed_single", lambda q: [0.0] * 1024)
    return fake


class TestSearchRequestsContentColumns:
    """不变量 1: search 必须显式请求正文列。"""

    def test_document_column_is_requested(self, monkeypatch):
        """
        ⚠️ 回归: output_fields 为空时 Milvus **只回主键**。

        实测(pymilvus 3.0.2): `Collection.search` 把 output_fields=None 原样
        传给服务端, 不填默认值; 服务端于是只返回 PK, entity 里没有正文列。
        于是 h.entity.get("document") 恒为 None → 整条向量路的 content 全空
        → rrf_fuse 全部丢弃 → 检索恒空, 而日志还把 vector 报成"存活"。
        """
        coll = _MilvusLikeCollection([_row()])
        fake = _store_with(coll, monkeypatch)

        fake.search("faqs", "报销流程", n_results=3, where=None)

        requested = set(coll.calls[0]["output_fields"] or [])
        assert "document" in requested, (
            "search 必须在 output_fields 里点名 document 列 —— 否则 Milvus 只回"
            "主键, 整条向量路的 content 全空, 检索恒空且日志报成'存活'"
        )

    def test_meta_str_column_is_requested(self, monkeypatch):
        """
        meta_str 是权限字段(doc_id/team_id/...)与引用溯源展示名的唯一来源。
        漏掉它 → 权限下推的二次兜底与"跳转到知识库对应行"同时失效。
        """
        coll = _MilvusLikeCollection([_row()])
        fake = _store_with(coll, monkeypatch)

        fake.search("faqs", "报销流程", n_results=3, where=None)

        requested = set(coll.calls[0]["output_fields"] or [])
        assert "meta_str" in requested, "meta_str 必须一并请求(权限 + 溯源的唯一来源)"

    def test_requested_columns_exist_in_schema(self, monkeypatch):
        """请求的列必须与建表 schema 同源 —— 写错列名 Milvus 会直接报错。"""
        coll = _MilvusLikeCollection([_row()])
        fake = _store_with(coll, monkeypatch)

        fake.search("faqs", "报销流程", n_results=3, where=None)

        requested = set(coll.calls[0]["output_fields"] or [])
        expected = set(fake._expected_field_names())
        assert requested, (
            "search 必须显式请求列 —— Milvus 在 output_fields 为空时**只回主键**, "
            "正文列拿不到, 整条向量路的 content 全空"
        )
        assert requested <= expected, (
            f"search 请求了 schema 里不存在的列 {requested - expected}; "
            f"真实 schema 只有 {expected}"
        )

    def test_documents_are_actually_returned(self, monkeypatch):
        """
        端到端后果守卫: 返回的 documents 必须**真有正文**。

        ⚠️ 这一条才是"用户看到什么"的落点: documents 全是空串时, 融合层
        会把它们全丢掉, 最终用户拿到的是"没找到相关文档"。
        """
        coll = _MilvusLikeCollection([_row(document="报销流程正文")])
        fake = _store_with(coll, monkeypatch)

        out = fake.search("faqs", "报销流程", n_results=3, where=None)

        assert out["documents"] == [["报销流程正文"]]
        assert out["metadatas"] == [[{"doc_id": "d1"}]]


class TestMilvusCallHasBudget:
    """不变量 3: Milvus 调用超预算必须降级, 不能把请求挂死。"""

    def test_slow_milvus_degrades_instead_of_blocking_forever(self, monkeypatch):
        """
        ⚠️ 故障形态: pymilvus 的 gRPC search **没有默认 deadline**。
        Milvus "连得上但不返回"时它会永远阻塞 → 五路召回的线程池
        shutdown(wait=True) 跟着一起等 → 整个检索请求挂死,
        而所有 except 降级分支都成了死代码。

        守卫不能真等 10 秒, 所以把预算压到 0.3s。
        """
        monkeypatch.setattr(cs.settings, "MILVUS_QUERY_BUDGET", 0.3)
        coll = _MilvusLikeCollection([_row()], hang_seconds=30)
        fake = _store_with(coll, monkeypatch)

        started = time.perf_counter()
        with pytest.raises(RuntimeError):
            fake.search("faqs", "报销流程", n_results=3, where=None)
        elapsed = time.perf_counter() - started

        assert elapsed < 5.0, (
            f"超预算的 Milvus 调用拖了 {elapsed:.1f}s 才降级 —— 看门狗没生效, "
            f"检索请求会被挂死"
        )

    def test_budget_is_read_from_settings(self, monkeypatch):
        """预算必须来自 settings(单一真相源), 不能在调用点写死。"""
        assert hasattr(cs.settings, "MILVUS_QUERY_BUDGET")


# ============================================================
# 检索层: "召回到但正文全空" 必须报故障
# ============================================================

class _BlankContentStore:
    """
    向量路"活着但正文全空" —— Milvus 忘传 output_fields 的现场。

    ⚠️ ids 非空(看起来有命中), 但 documents 全是空串。
    """

    def search(self, **kwargs):
        return {
            "ids": [["faq-1", "faq-2"]],
            "distances": [[0.11, 0.22]],
            "documents": [["", ""]],
            "metadatas": [[{}, {}]],
        }


class _HealthyStore:
    """向量路正常: 有 id 也有正文。"""

    def search(self, **kwargs):
        return {
            "ids": [["faq-1"]],
            "distances": [[0.11]],
            "documents": [["支付网关支持哪些核心功能?"]],
            "metadatas": [[{"doc_id": "d1"}]],
        }


class _BM25:
    """⚠️ 必须带 `ids` 属性: 生产 BM25Index 用它判断"索引是否为空"。"""

    def __init__(self, n=2):
        self.ids = [f"doc{i}_chunk_0" for i in range(n)]

    def search(self, q, top_k=20):
        return [{"id": f"doc{i}_chunk_0", "text": f"t{i}", "score": 0.5}
                for i in range(len(self.ids))]


def _hit(source, n=2):
    return [{"source": source, "id": f"{source}-{i}", "content": f"c{i}", "score": 0.5}
            for i in range(n)]


@pytest.fixture
def wired(monkeypatch):
    """五路全部换成可控替身。vector_blank=True 时向量路"活着但正文全空"。"""
    def configure(*, vector_blank=False):
        monkeypatch.setattr(
            gr, "get_chroma_store",
            lambda: _BlankContentStore() if vector_blank else _HealthyStore(),
        )
        monkeypatch.setattr(gr, "get_bm25", lambda: _BM25(n=2))
        monkeypatch.setattr(gr, "search_weknora", lambda q: _hit("weknora"))
        monkeypatch.setattr(gr, "get_neo4j_driver", lambda: object())
        monkeypatch.setattr(
            gr, "get_entity_neighbors_batch",
            lambda *a, **k: {"N": [{"node": {"name": "N", "description": "d"},
                                    "relationship": "R"}]},
        )
        monkeypatch.setattr(gr, "reranker", type("R", (), {
            "rerank": lambda self, q, docs, top_n: [
                {"index": i, "relevance_score": 1.0} for i in range(len(docs))]
        })())
        # 扩展源读真实 SQLite 里的用户配置 —— 必须隔离, 否则测试结果随开发机
        # 上加了什么扩展源而变, 而"扩展源故障"正是本文件要断言的对象。
        import app.api.extensions as ext_mod

        monkeypatch.setattr(ext_mod, "list_enabled", lambda: [])
        monkeypatch.setattr(ext_mod, "dispatch_query", lambda ext, q: _hit("ext"))
    return configure


class TestBlankContentIsAFault:
    """不变量 2: 有条目但正文全空 = 故障, 不是"无命中"、更不是"存活"。"""

    def test_blank_content_path_is_reported_as_fault(self, wired, caplog):
        wired(vector_blank=True)
        with caplog.at_level(logging.WARNING, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("报销流程是怎样的?", [], permitted_doc_ids=None)

        summary = [r for r in caplog.records if "路无结果" in r.message]
        assert summary, "向量路正文全空必须产生降级汇总"
        msg = summary[0].message
        assert "故障=['vector']" in msg, (
            f"召回到条目但正文全空必须报成**故障**(字段在传输链路上丢了), "
            f"实际: {msg}"
        )
        assert "正常无命中=['vector']" not in msg, (
            f"正文全空不是'没命中', 不能报成正常无命中: {msg}"
        )
        live_part = msg.split("存活=")[-1]
        assert "vector" not in live_part, (
            f"正文全空的一路不能被列为存活: {msg}"
        )

    def test_blank_content_emits_an_explicit_error(self, wired, caplog):
        """
        故障必须**指名道姓**地说出原因, 否则运维会去查"是不是没有相关文档",
        而真因在检索层的字段传递上 —— 查错方向, 永远查不出来。
        """
        wired(vector_blank=True)
        with caplog.at_level(logging.WARNING, logger="app.retrieval.graph_rag"):
            gr.hybrid_retrieve("报销流程是怎样的?", [], permitted_doc_ids=None)

        assert any("正文全空" in r.getMessage() for r in caplog.records), (
            "必须有一条明确指出'正文全空'的错误日志"
        )

    def test_healthy_path_is_not_reported_as_fault(self, wired, caplog):
        """
        反向守卫: 有正文的路径**不能**被误报成故障。
        没有这条, 上面两条会靠"把所有路都判成故障"来变红 —— 守卫自己就成了噪音源。
        """
        wired(vector_blank=False)
        with caplog.at_level(logging.WARNING, logger="app.retrieval.graph_rag"):
            out = gr.hybrid_retrieve("报销流程是怎样的?", [], permitted_doc_ids=None)

        assert not [r for r in caplog.records if "正文全空" in r.getMessage()], (
            "正常路径被误报成故障 —— 守卫会变成噪音源"
        )
        summary = [r for r in caplog.records if "路无结果" in r.message]
        assert summary, "汇总行仍然应该存在(其余路无命中属正常)"
        assert "故障=['vector']" not in summary[0].message
        assert out["merged"], "有正文的路径必须能产出融合结果"

    def test_blank_content_never_reaches_the_prompt(self, wired):
        """
        内容完整性的底线: 正文全空的条目**不能**进 context_text。
        (rrf_fuse 已经会丢弃, 这里钉住这条契约不被绕过)
        """
        wired(vector_blank=True)
        out = gr.hybrid_retrieve("报销流程是怎样的?", [], permitted_doc_ids=None)
        assert "支付网关支持哪些核心功能?" not in out["context_text"]


class TestEntityLinkerNoLongerSearchesTheVectorStore:
    """
    ⭐ 2026-10-20: 本文件原来还有一条 "TestEntityLinkerWithRealSearchSemantics",
    它是 `search()` 的**第二个调用方** —— 用真实 search 语义证明
    "实体名能活着穿过 output_fields 往返"。

    那条链路**整体被删掉了**: Milvus 的 `entities` 集合从来没有写入方
    (只有 faqs / documents / diagnostic_memory 三个集合有写入方), 所以向量
    那一步恒"无命中", 实体链接一直走的是 Neo4j 模糊搜索。

    留着那条用例等于**守着一条不存在的链路** —— 它会让人以为向量实体检索
    还在生效。所以这里换成一条**反向**守卫: 实体链接不得再是 `search()` 的
    调用方(契约见 tests/test_entity_linker_degradation.py)。
    """

    def test_entity_linker_is_not_a_search_caller(self):
        from app.retrieval import entity_linker as el

        src = inspect.getsource(el)
        assert ".search(" not in src, (
            "entity_linker 又开始调 search() 了 —— entities 集合从来没有写入方, "
            "那一步恒无命中, 且会建出一个永远为空的集合"
        )


class TestUsableItems:
    """_usable_items 是降级汇总的判据本身, 单测钉住它的边界。"""

    def test_blank_and_none_content_are_not_usable(self):
        from app.retrieval.graph_rag import _usable_items
        items = [
            {"content": "有效"},
            {"content": ""},
            {"content": "   "},
            {"content": None},
            {},
        ]
        assert _usable_items(items) == [{"content": "有效"}]

    def test_empty_list(self):
        from app.retrieval.graph_rag import _usable_items
        assert _usable_items([]) == []
