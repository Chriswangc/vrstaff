"""
================================================================
模块名: tests/_vector_store_fake.py
作用: **pgvector 向量端口的替身**（切片 5.5 退役 Milvus 后的新契约替身）
级别: L0 测试辅助
对应 SPEC: 切片 5.2（向量迁 pgvector）/ 切片 5.5（退役 Milvus 资产）
设计思路:
  ⭐ 为什么要有这个共享替身:
    旧端口（`app/retrieval/chroma_store.py`，文件名叫 chroma 实际是 Milvus 封装）
    的契约是「双层列表」返回（ids/documents/distances/metadatas 四条平行数组）
    + `collection_name` 关键字；新端口（`app/retrieval/vector_store.py`）的契约是
    **行式**返回（`{"id","document","distance","metadata"}` 一行一个 dict）
    + `(pack_id, collection)` 定位。
    ⇒ 替身必须按**新契约**实现：否则测试替身会把旧形状喂给新端口，
      变成"形状不对但测试照样绿"的假绿。
  ⭐ 为什么**行式**是关键性质:
    双层列表要靠下标对齐，四条数组长度不一致时会**静默错位**；
    行式没有这个失配面。⇒ 替身只提供行式返回。
  ⭐ 为什么替身住在**独立模块**里:
    守卫纪律（tests/_hermetic.py 同款）：被守护的文件若能顺手改掉替身，
    变异就会变成 no-op（打偏）。多个测试文件共用同一份替身 ⇒ 契约只写一处。
运行方式:
    from tests._vector_store_fake import FakeVectorStore
    store = FakeVectorStore(rows=[...])
    with patch("app.retrieval.vector_store.get_vector_store", return_value=store):
        ...
================================================================
"""

from __future__ import annotations

from typing import Any


def make_row(
    chunk_id: str,
    document: str = "正文",
    distance: float = 0.1,
    doc_id: str | None = None,
    doc_name: str | None = None,
    **extra: Any,
) -> dict:
    """造一行**行式**结果（与 `PgVectorStore._row_to_vector_row` 同形状）。"""
    metadata: dict[str, Any] = {
        "doc_id": doc_id if doc_id is not None else chunk_id.split("_chunk_")[0],
        "doc_name": doc_name or "文档",
    }
    metadata.update(extra)
    return {
        "id": chunk_id,
        "document": document,
        "distance": distance,
        "metadata": metadata,
    }


class FakeVectorStore:
    """`app.retrieval.vector_store.PgVectorStore` 的行式替身。

    ⚠️ 签名必须与新端口**逐字一致**（pack_id / collection 在前）——
       旧端口的 `collection_name` 关键字已经不存在了。
    """

    def __init__(
        self,
        *,
        health_ok: bool = True,
        rows: list[dict] | None = None,
        fail_add: Exception | None = None,
        fail_search: Exception | None = None,
    ) -> None:
        self.health_ok = health_ok
        self.rows = list(rows or [])
        self.fail_add = fail_add
        self.fail_search = fail_search
        # 记账（供守卫断言"真的被调用过"）
        self.schema_ready = False
        self.added: list[tuple[str, str, list[str]]] = []
        self.cleared: list[tuple[str, str]] = []
        self.search_calls: list[dict] = []
        self.get_by_ids_calls: list[dict] = []

    # ---------- schema / 健康 ----------

    def ensure_schema(self) -> None:
        self.schema_ready = True

    def health_check(self) -> bool:
        return self.health_ok

    # ---------- 写 ----------

    def add_documents(
        self,
        pack_id: str,
        collection: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict] | None = None,
    ) -> int:
        if self.fail_add is not None:
            raise self.fail_add
        # ⚠️ 长度不齐必须**报错**（与真实现同款：fail-loud，不静默丢字段）
        if len(ids) != len(documents):
            raise ValueError(f"ids({len(ids)}) 与 documents({len(documents)}) 长度不一致")
        if metadatas is not None and len(metadatas) != len(ids):
            raise ValueError(f"metadatas({len(metadatas)}) 与 ids({len(ids)}) 长度不一致")
        self.added.append((pack_id, collection, list(ids)))
        for i, chunk_id in enumerate(ids):
            meta = metadatas[i] if metadatas is not None else {}
            self.rows.append(
                {
                    "id": str(chunk_id),
                    "document": documents[i],
                    "distance": 0.0,
                    "metadata": dict(meta),
                }
            )
        return len(ids)

    def clear_collection(self, pack_id: str, collection: str) -> int:
        # ⚠️ 替身**不建模按集合分区**（那是真实现的事）：它只清掉全部行。
        #   需要按集合区分的用例请自己构造独立的替身实例。
        self.cleared.append((pack_id, collection))
        removed = len(self.rows)
        self.rows = []
        return removed

    def delete_by_where(self, pack_id: str, collection: str, where: dict) -> int:
        return 0

    # ---------- 读 ----------

    def search(
        self,
        pack_id: str,
        collection: str,
        query: str,
        n_results: int = 5,
        where: dict | None = None,
    ) -> list[dict]:
        if self.fail_search is not None:
            raise self.fail_search
        self.search_calls.append(
            {
                "pack_id": pack_id,
                "collection": collection,
                "query": query,
                "n_results": n_results,
                "where": where,
            }
        )
        rows = self._apply_where(self.rows, where)
        return list(rows[:n_results])

    def get_by_ids(self, pack_id: str, collection: str, ids: list[str]) -> list[dict]:
        self.get_by_ids_calls.append(
            {"pack_id": pack_id, "collection": collection, "ids": list(ids)}
        )
        by_id = {r.get("id"): r for r in self.rows}
        return [by_id[i] for i in ids if i in by_id]

    def get_all(self, pack_id: str, collection: str) -> list[dict]:
        return list(self.rows)

    def count(self, pack_id: str, collection: str) -> int:
        return len(self.rows)

    # ---------- 内部 ----------

    @staticmethod
    def _apply_where(rows: list[dict], where: dict | None) -> list[dict]:
        """按 `{"字段": {"$in": [...]}}` / `{"字段": 值}` 过滤行。

        ⚠️ 这里只实现**测试用得到**的那两种形状 —— 替身不是数据库，
           过滤语义的真身是 `app/storage/ports.py::build_where_clause`。
        """
        if not where:
            return list(rows)
        out = list(rows)
        for key, cond in where.items():
            if isinstance(cond, dict) and "$in" in cond:
                allowed = set(cond["$in"])
                out = [
                    r for r in out if (r.get("metadata") or {}).get(key) in allowed
                ]
            else:
                out = [r for r in out if (r.get("metadata") or {}).get(key) == cond]
        return out
