"""
================================================================
模块名: app/knowledge/retrieval/vector_store.py
作用: 向量存储的 **PostgreSQL + pgvector** 实现（切片 5.2 取代 Milvus）
级别: 切片 5 · 存储层迁移
对应 SPEC: 切片 5 计划 §切片 5.2（向量迁 pgvector）
设计思路:
  1. ⭐ 为什么是"单表 + collection 列 + pack_id 列"?
     → Milvus 侧有**两套集合命名**并存（全局 faqs/documents 与
       <pack_id>__documents），而且**写侧与读侧口径不一致** ——
       ingestion 写全局 `documents`，kernel/knowledge 读 `<pack>__user_documents`。
       迁到单表后: **pack_id 列 + collection 列**复合定位,
       命名不再参与"隔离"，只表达"这批块属于哪一类语料"。
  2. ⭐ 为什么权限字段是**真列**而不是 jsonb?
     → 权限下推要能走索引（检索层过滤 + 删除按 doc_id）。
       放 jsonb 里就得写表达式索引，等于把"能不能过滤"变成性能问题。
       ⇒ 权限维度用真列（PERMISSION_COLUMNS），其余元数据进 meta jsonb 兜底。
  3. ⭐ 为什么不再需要 flush?
     → Milvus 的 insert 是异步持久化，必须 flush 才可见 ——
       那是"写进去了但搜不到"这类静默失败的根源。
       PG 里**事务提交即可见** ⇒ 这类静默失败整族消失。
  4. ⭐ 为什么用"文本字面量 + ::vector 转换"而不是 pgvector 的 python 适配器?
     → 少一个依赖（依赖契约守卫会多一条断言），且 pgvector 的文本解析
       是官方支持的输入格式。代价是每行 ~8KB 的字符串 ——
       本项目语料极小（116 FAQ + 12 文档），这个代价可以忽略。
  5. ⚠️ 为什么检索要**显式排除 embedding IS NULL 的行**?
     → 允许"先写正文、后补向量"的中间态，但那些行参与距离计算会得到
       NULL 排序 ⇒ 排序结果不可预期。直接排除，语义干净。
抽象映射:
  PgVectorStore  ≈  原来 ChromaStore 的公开面（方法名保持，签名多一个 pack_id）
运行方式:
  from app.knowledge.retrieval.vector_store import get_vector_store
  store = get_vector_store()
  rows = store.search("it_support", "documents", "怎么申请年假？", n_results=20)
================================================================
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.config import settings
from app.storage import get_pool
from app.storage.ports import (
    COLLECTIONS,
    PERMISSION_COLUMNS,
    build_where_clause,
)

logger = logging.getLogger(__name__)

#: bge-m3 输出维度（与 chunks.embedding vector(1024) 对应）
_EMBED_DIM = 1024

#: 检索时返回的列（权限列 + 兜底 jsonb）
_SELECT_COLUMNS = (
    "id, document, doc_id, doc_name, chunk_index, author_id, team_id, "
    "is_public, doc_status, security_level, meta"
)


def _to_vector_literal(vec: list[float]) -> str:
    """向量 → pgvector 的文本字面量（`'[0.1,0.2,...]'`）。

    ⚠️ 用 `repr(float)` 而不是 `round(x, 6)` —— 后者会**丢掉精度**，
       而余弦距离对 1024 维的微小差异是敏感的（截断后不同块的向量
       可能变得几乎相同 ⇒ 召回排序失真）。
    """
    return "[" + ",".join(repr(float(v)) for v in vec) + "]"


def _split_metadata(meta: dict) -> tuple[dict[str, Any], dict[str, Any]]:
    """元数据 → (权限列取值, 其余兜底字段)。

    ⚠️ 只有**白名单里的权限列**会进真列；其余（FAQ 的 question/category/
       tags/priority 等）进 meta jsonb。
       理由见模块 docstring 第 2 条。
    """
    cols: dict[str, Any] = {}
    rest: dict[str, Any] = {}
    for key, value in meta.items():
        if key in PERMISSION_COLUMNS:
            cols[key] = value
        else:
            rest[key] = value
    return cols, rest


class PgVectorStore:
    """pgvector 向量存储实现。"""

    def __init__(self) -> None:
        self._schema_ready = False

    # ---------- 连接 ----------

    def _connect(self):
        return get_pool().connection()

    # ---------- 健康与 schema ----------

    def health_check(self) -> bool:
        """连通性探测（/api/health 用）。"""
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 FROM chunks LIMIT 1")
                    cur.fetchall()
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning("[vector_store] 健康检查失败: %s: %s", type(e).__name__, e)
            return False

    def ensure_schema(self) -> None:
        """确认 schema 已就位（fail-closed）。

        ⚠️ **不再在这里建表** —— DDL 的唯一真相源是 Alembic
           （backend/alembic/versions/）。应用启动时若发现 alembic 版本
           不是 head，说明迁移没跑 ⇒ 显式报错，**不静默建表**：
           静默建表会让"迁移忘了跑"这件事永远没有症状。
        """
        if self._schema_ready:
            return
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.chunks')")
                row = cur.fetchone()
        if not row or row[0] is None:
            raise RuntimeError(
                "chunks 表不存在 —— 迁移没跑。请执行: cd backend && python -m alembic upgrade head"
            )
        self._schema_ready = True

    # ---------- 写 ----------

    def add_documents(
        self,
        pack_id: str,
        collection: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict] | None = None,
    ) -> int:
        """写入块（幂等：同 id 覆盖）。

        ⚠️ 幂等键是 **id**（`{doc_id}_chunk_{i}`），所以重跑导入不会产生重复行。
           Milvus 侧的 insert 语义不同（会追加），迁过来后"重灌"变安全了。
        """
        if collection not in COLLECTIONS:
            raise ValueError(f"未知的 collection {collection!r} —— 合法值: {list(COLLECTIONS)}")
        if not ids:
            return 0
        if len(ids) != len(documents):
            raise ValueError(f"ids({len(ids)}) 与 documents({len(documents)}) 长度不一致")
        if metadatas is not None and len(metadatas) != len(ids):
            raise ValueError(f"metadatas({len(metadatas)}) 与 ids({len(ids)}) 长度不一致")

        from app.utils import embedding_client

        vectors = embedding_client.embed_texts(documents)

        rows = []
        for i, chunk_id in enumerate(ids):
            meta = metadatas[i] if metadatas is not None else {}
            cols, rest = _split_metadata(meta)
            rows.append(
                (
                    str(chunk_id),
                    pack_id,
                    collection,
                    documents[i],
                    _to_vector_literal(vectors[i]),
                    cols.get("doc_id"),
                    cols.get("doc_name"),
                    cols.get("chunk_index"),
                    cols.get("author_id"),
                    cols.get("team_id"),
                    cols.get("is_public"),
                    cols.get("doc_status"),
                    cols.get("security_level"),
                    json.dumps(rest, ensure_ascii=False),
                )
            )

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO chunks (
                        id, pack_id, collection, document, embedding,
                        doc_id, doc_name, chunk_index, author_id, team_id,
                        is_public, doc_status, security_level, meta
                    ) VALUES (
                        %s, %s, %s, %s, %s::vector,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s::jsonb
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        pack_id = EXCLUDED.pack_id,
                        collection = EXCLUDED.collection,
                        document = EXCLUDED.document,
                        embedding = EXCLUDED.embedding,
                        doc_id = EXCLUDED.doc_id,
                        doc_name = EXCLUDED.doc_name,
                        chunk_index = EXCLUDED.chunk_index,
                        author_id = EXCLUDED.author_id,
                        team_id = EXCLUDED.team_id,
                        is_public = EXCLUDED.is_public,
                        doc_status = EXCLUDED.doc_status,
                        security_level = EXCLUDED.security_level,
                        meta = EXCLUDED.meta
                    """,
                    rows,
                )
            conn.commit()
        return len(rows)

    def clear_collection(self, pack_id: str, collection: str) -> int:
        """清空某个 (pack, collection) 的全部块（seed 重灌前用）。"""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM chunks WHERE pack_id = %s AND collection = %s RETURNING id",
                    (pack_id, collection),
                )
                deleted = len(cur.fetchall())
            conn.commit()
        return deleted

    def delete_by_where(self, pack_id: str, collection: str, where: dict) -> int:
        """按条件删除（撤权 / 删文档时用），返回删除条数。"""
        clause, params = build_where_clause(where)
        # ⚠️ 空条件时不能留 "AND "（同 search 里的理由）
        where_sql = f"AND {clause} " if clause else ""
        sql = (
            f"DELETE FROM chunks WHERE pack_id = %s AND collection = %s {where_sql}"
            "RETURNING id"
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (pack_id, collection, *params))
                deleted = len(cur.fetchall())
            conn.commit()
        return deleted

    # ---------- 读 ----------

    def search(
        self,
        pack_id: str,
        collection: str,
        query: str,
        n_results: int = 5,
        where: dict | None = None,
    ) -> list[dict]:
        """语义检索（向量距离 + 过滤下推）。

        ⚠️ 距离是**余弦距离**（越小越近）—— 与原 Milvus 的 COSINE 口径一致，
           上层用 `1 - distance` 换算成分数（与迁移前完全一致）。
        """
        from app.utils import embedding_client

        clause, where_params = build_where_clause(where)
        # ⚠️ clause 自带括号 ⇒ 拼的时候必须带 AND；**空条件时不能留 "AND "**
        #   （否则 SQL 变成 "... IS NOT NULL AND  ORDER BY ..." ⇒ 语法错误）
        where_sql = f"AND {clause} " if clause else ""
        literal = _to_vector_literal(embedding_client.embed_single(query))
        sql = (
            f"SELECT {_SELECT_COLUMNS}, embedding <=> %s::vector AS distance "
            "FROM chunks "
            "WHERE pack_id = %s AND collection = %s AND embedding IS NOT NULL "
            f"{where_sql}"
            "ORDER BY embedding <=> %s::vector "
            "LIMIT %s"
        )
        params = (literal, pack_id, collection, *where_params, literal, n_results)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                fetched = cur.fetchall()
        return [_row_to_vector_row(r) for r in fetched]

    def get_by_ids(self, pack_id: str, collection: str, ids: list[str]) -> list[dict]:
        """按 id 精确取（保持传入顺序）。"""
        if not ids:
            return []
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT {_SELECT_COLUMNS}, 0::double precision AS distance "
                    "FROM chunks WHERE pack_id = %s AND collection = %s AND id = ANY(%s)",
                    (pack_id, collection, list(ids)),
                )
                fetched = {str(r[0]): r for r in cur.fetchall()}
        # ⚠️ 按**传入顺序**返回（调用方按 chunk 序号拼装正文）
        return [_row_to_vector_row(fetched[i]) for i in ids if i in fetched]

    def get_all(self, pack_id: str, collection: str) -> list[dict]:
        """取全集（seed 回读校验用）。"""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT {_SELECT_COLUMNS}, 0::double precision AS distance "
                    "FROM chunks WHERE pack_id = %s AND collection = %s ORDER BY id",
                    (pack_id, collection),
                )
                fetched = cur.fetchall()
        return [_row_to_vector_row(r) for r in fetched]

    def count(self, pack_id: str, collection: str) -> int:
        """块数（seed 的行数自检用）。"""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM chunks WHERE pack_id = %s AND collection = %s",
                    (pack_id, collection),
                )
                row = cur.fetchone()
        return int(row[0]) if row else 0


def _row_to_vector_row(row: tuple) -> dict:
    """DB 行 → 行式结果（id / document / distance / metadata）。"""
    (
        chunk_id,
        document,
        doc_id,
        doc_name,
        chunk_index,
        author_id,
        team_id,
        is_public,
        doc_status,
        security_level,
        meta,
        distance,
    ) = row
    metadata: dict[str, Any] = {
        "doc_id": doc_id,
        "doc_name": doc_name,
        "chunk_index": chunk_index,
        "author_id": author_id,
        "team_id": team_id,
        "is_public": is_public,
        "doc_status": doc_status,
        "security_level": security_level,
    }
    if isinstance(meta, dict):
        metadata.update(meta)
    return {
        "id": str(chunk_id),
        "document": document or "",
        "distance": float(distance or 0.0),
        "metadata": metadata,
    }


#: 进程级单例
_store: PgVectorStore | None = None


def get_vector_store() -> PgVectorStore:
    """向量存储全局单例。"""
    global _store
    if _store is None:
        _store = PgVectorStore()
    return _store


def reset_vector_store() -> None:
    """清单例（测试用：换包/换替身后必须重建）。"""
    global _store
    _store = None


#: 查询预算（秒）—— 与 NEO4J_QUERY_BUDGET / MILVUS_QUERY_BUDGET 同款的应用层看门狗
QUERY_BUDGET_SECONDS = float(settings.PG_QUERY_BUDGET)
