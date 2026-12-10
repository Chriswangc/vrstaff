"""
================================================================
模块名: tests/_retrieval_doubles.py
作用: 切片 5 之后**检索层**的替身（pgvector 行式 + BM25）+ 接线小工具
================================================================
为什么需要它:
  切片 5 把向量库从 Milvus/Chroma 的**双层列表**（ids/documents/distances/
  metadatas 四条平行数组）换成 pgvector 的**行式**（每行一个 dict）⇒
  替身必须按**新契约**写。否则用例测的是一个生产代码根本不会返回的形状
  —— 那种用例恒绿，是假绿。

⭐ 替身纪律（沿用旧文件踩过的坑）:
  替身必须**忠实模拟生产契约**，包括"正文可能为空""where 会下推""错误形状
  要炸"这类不舒服的细节。一个什么都返回的宽松替身比没有守卫更糟。

⚠️ 接线必须在**用例体内**做:
  `tests/conftest.py::_reset_app_modules` 每个用例前后把 sys.modules 里的
  app.* 整个清掉 ⇒ 打在 app.* 上的补丁活不过一个用例 ⇒ 本模块的安装函数
  一律在用例里调用（且它们 import 的模块对象就是那一刻的活对象）。
================================================================
"""

from __future__ import annotations

# ============================================================
# 行式结果的构造
# ============================================================


def make_row(
    chunk_id: str,
    document: str = "正文内容",
    distance: float = 0.1,
    doc_id: str | None = None,
    doc_name: str | None = None,
    **extra_meta,
) -> dict:
    """造一条 pgvector **行式**结果。

    ⭐ 行契约（`app/retrieval/vector_store.py::_row_to_vector_row`）：
       `{"id", "document", "distance", "metadata"}`；
       `distance` 是余弦距离（越小越近）⇒ 上层用 `1 - distance` 换算成分数。

    ⚠️ 归属文档默认从 chunk id 反解（`{doc_id}_chunk_{i}`）——
       权限过滤正是按这个归属判定的，写错就等于测了个假绿。
    """
    if doc_id is None:
        doc_id = chunk_id.rsplit("_chunk_", 1)[0] if "_chunk_" in chunk_id else ""
    metadata: dict = {"doc_id": doc_id, "doc_name": doc_name or doc_id}
    metadata.update(extra_meta)
    return {
        "id": chunk_id,
        "document": document,
        "distance": distance,
        "metadata": metadata,
    }


def pack_doc_id(slug: str = "faq") -> str:
    """当前包自带文档的 id（`pkg_{pack_id}_{slug}`）。

    ⭐ 真相源在 `app/packs/docindex.py`；这里取**当前激活包**的 id，
       免得测试里硬编码包名（换包就红）。
    """
    from app.packs.runtime import active_pack_id

    return f"pkg_{active_pack_id()}_{slug}"


# ============================================================
# 向量库替身
# ============================================================


class FakeVectorStore:
    """pgvector 行式替身（**只**返回行，不返回 Milvus 的双层列表）。"""

    def __init__(
        self,
        *,
        pack_rows: list[dict] | None = None,
        user_rows: list[dict] | None = None,
        fail: bool = False,
        ignore_where: bool = False,
    ) -> None:
        from app.packs.storage import (
            PACK_KNOWLEDGE_COLLECTION_BASE,
            USER_DOCUMENTS_COLLECTION_BASE,
        )

        self._by_collection = {
            PACK_KNOWLEDGE_COLLECTION_BASE: list(pack_rows or []),
            USER_DOCUMENTS_COLLECTION_BASE: list(user_rows or []),
        }
        self.fail = fail
        #: ⭐ 模拟"存储层没执行 where 过滤"（权限下推失效时的现场）
        #: ⇒ 用来验证**业务层二次校验**还在生效。
        self.ignore_where = ignore_where
        self.calls: list[dict] = []
        #: 本次实例收到的全部 query（用来守"不得改写用户问题"）。
        self.queries: list[str] = []
        #: 本次实例收到的全部 where（用来守"权限必须下推"）。
        self.wheres: list[dict | None] = []

    def search(
        self,
        pack_id: str,
        collection: str,
        query: str,
        n_results: int = 5,
        where: dict | None = None,
    ) -> list[dict]:
        """语义检索 —— 忠实模拟"where 下推 doc_id 白名单"。"""
        self.calls.append({
            "pack_id": pack_id,
            "collection": collection,
            "query": query,
            "n_results": n_results,
            "where": where,
        })
        self.queries.append(query)
        self.wheres.append(where)
        if self.fail:
            raise RuntimeError("向量库不可用（测试替身）")
        rows = self._by_collection.get(collection, [])
        allowed = None
        if where and "doc_id" in where and "$in" in where["doc_id"]:
            allowed = set(where["doc_id"]["$in"])
        out: list[dict] = []
        for row in rows:
            meta = row.get("metadata") or {}
            if allowed is not None and not self.ignore_where:
                if meta.get("doc_id") not in allowed:
                    continue
            out.append(dict(row))
        return out[:n_results]

    def get_by_ids(self, pack_id: str, collection: str, ids: list[str]) -> list[dict]:
        """按 id 精确取（保持传入顺序）。"""
        rows = self._by_collection.get(collection, [])
        by_id = {str(r.get("id")): r for r in rows}
        return [dict(by_id[i]) for i in ids if i in by_id]


# ============================================================
# BM25 替身
# ============================================================


class FakeBM25:
    """BM25 索引替身（命中项形状 = 生产 `BM25Index.search` 的形状）。"""

    def __init__(
        self,
        hits: list[dict] | None = None,
        *,
        ids: list[str] | None = None,
        names: list[str] | None = None,
        fail: bool = False,
    ) -> None:
        self.ids = list(ids) if ids is not None else ["b0"]
        self.names = list(names or [])
        self._hits = list(hits or [])
        self.fail = fail
        self.queries: list[str] = []

    def search(self, query: str, top_k: int = 20) -> list[dict]:
        self.queries.append(query)
        if self.fail:
            raise RuntimeError("BM25 不可用（测试替身）")
        return [dict(h) for h in self._hits[:top_k]]


def bm25_hit(chunk_id: str, text: str = "命中内容", score: float = 0.5, name: str = "") -> dict:
    """造一条 BM25 命中（形状对齐生产 `BM25Index.search` 的返回）。"""
    return {"id": chunk_id, "text": text, "score": score, "name": name}


# ============================================================
# 接线
# ============================================================


def install_vector_store(monkeypatch, store: FakeVectorStore) -> FakeVectorStore:
    """把向量库替身接到活路径上（`app.retrieval.vector_store.get_vector_store`）。"""
    import app.retrieval.vector_store as vs

    monkeypatch.setattr(vs, "get_vector_store", lambda: store)
    return store


def install_bm25(monkeypatch, index: FakeBM25) -> FakeBM25:
    """把 BM25 替身接到活路径上（`app.retrieval.bm25.get_bm25`）。"""
    import app.retrieval.bm25 as bm

    monkeypatch.setattr(bm, "get_bm25", lambda: index)
    return index


def wire_retrieval(
    monkeypatch,
    *,
    pack_rows: list[dict] | None = None,
    user_rows: list[dict] | None = None,
    bm25_hits: list[dict] | None = None,
    vector_fail: bool = False,
    bm25_fail: bool = False,
) -> tuple[FakeVectorStore, FakeBM25]:
    """一次装好两路召回的替身（返回 (向量库, BM25) 便于断言收到的 query）。"""
    store = install_vector_store(
        monkeypatch,
        FakeVectorStore(pack_rows=pack_rows, user_rows=user_rows, fail=vector_fail),
    )
    index = install_bm25(monkeypatch, FakeBM25(bm25_hits, fail=bm25_fail))
    return store, index


def fake_reranker(scores: list[float]):
    """造一个重排替身：按给定分数给候选打分（**不加载真模型**）。

    ⚠️ 真重排会加载数百 MB 的 cross-encoder 权重 ⇒ 测试期绝不能真跑。
    """

    def _rerank(query, documents, top_n=None):
        picked = list(documents)[: top_n or len(documents)]
        return [
            {"index": i, "relevance_score": scores[i] if i < len(scores) else 0.0}
            for i in range(len(picked))
        ]

    return _rerank


def install_reranker(monkeypatch, rerank) -> None:
    """把重排替身接到活路径上（`app.retrieval.reranker.rerank`）。

    ⚠️ `app/kernel/knowledge.py::_rerank` 是在**函数体内** import 重排器的
       ⇒ 补丁打在模块属性上才拦得住。
    """
    import app.retrieval.reranker as rr

    monkeypatch.setattr(rr, "rerank", rerank)
