"""
================================================================
模块名: chroma_store.py
作用: 向量存储封装 — Milvus 后端 + ChromaDB 兼容 API (dev 分支)
级别: L0 工业基线

设计思路:
  1. 为什么保留 "chroma_store" 文件名与 Chroma 风格 API？
     → 上游调用方 (graph_rag/entity_linker/ingest) 面向 Chroma 形状
       ({"ids": [[...]], "documents": [[...]], ...}) 编码, 后端切换
       Milvus 时上游零改动 — 端口适配器模式
  2. 元数据持久化 (P0-09): metadata 序列化为 JSON 字符串存 Milvus
     动态字段 (enable_dynamic_field=True), schema 无需为每个权限字段建列
  3. SSRF/权限: where 过滤经 _to_milvus_filter 转 Milvus expr,
     permitted_doc_ids 以 $in 列表下推 (检索层权限纵深防御)
  4. 降级: 连接/查询失败向上抛, 由 graph_rag 的五路降级逻辑兜底
     (部分可用优于整体不可用)

ChromaDB where → Milvus expr 对照:
  {"name": "alice"}                    → name == "alice"
  {"age": 30}                          → age == 30
  {"id": {"$in": ["a", "b"]}}          → id in ["a", "b"]
  {"a": "x", "b": "y"}                 → a == "x" and b == "y"
  {"x": {"$gt": 5}} (不支持的操作)      → None (调用方跳过过滤)
================================================================
"""

import json

import pymilvus

from app.config import settings
from app.utils import embedding_client

# bge-m3 输出维度
_EMBED_DIM = 1024

# collection 检索时的向量索引参数
_SEARCH_PARAMS = {"metric_type": "COSINE", "params": {"nprobe": 16}}


def _to_milvus_filter(where: dict | None) -> str | None:
    """
    ChromaDB where 字典 → Milvus 布尔表达式.

    - None / {} → None (不过滤)
    - 值为标量 → 等值比较; 字符串带双引号
    - 值为 {"$in": [...]} → in 列表 (字符串带引号, 数字原样)
    - 其他操作符 ($gt/$lt 等) 尚不支持 → 该条件跳过;
      若所有条件均被跳过 → 返回 None
    """
    if not where:
        return None

    def _fmt(v) -> str:
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False)
        return repr(v)

    clauses = []
    for key, cond in where.items():
        if isinstance(cond, dict):
            if "$in" in cond:
                vals = cond["$in"]
                clauses.append(f'{key} in [{", ".join(_fmt(v) for v in vals)}]')
            # 其余操作符 ($gt/$gte/$lt/$lte/$ne) 不支持 → 跳过该条件
            continue
        clauses.append(f"{key} == {_fmt(cond)}")

    if not clauses:
        return None
    return " and ".join(clauses)


class ChromaStore:
    """
    向量存储封装 (Milvus 后端)

    提供 Collection 管理、文档添加、语义检索等基础操作。
    连接懒建立: 首次操作时 connect, 避免模块导入期触碰网络。
    """

    def __init__(self):
        self._collection_cache: dict = {}
        self._connections: dict = {}
        self._utility = pymilvus.utility

    # ---------- 连接 ----------

    def _ensure_connection(self) -> str:
        conns = getattr(self, "_connections", None)
        if conns is None:
            self._connections = {}
            conns = self._connections
        alias = "default"
        if alias not in conns:
            pymilvus.connections.connect(
                alias=alias,
                host=settings.MILVUS_HOST,
                port=str(settings.MILVUS_PORT),
            )
            conns[alias] = True
        return alias

    def health_check(self) -> bool:
        """Milvus 连通性探测 (用于 /api/health 与启动等待)"""
        try:
            self._ensure_connection()
            version = pymilvus.utility.get_server_version()
            return isinstance(version, str) and len(version) > 0
        except Exception:
            return False

    # ---------- Collection 管理 ----------

    def _get_or_create_collection(self, name: str):
        if name in self._collection_cache:
            return self._collection_cache[name]

        # 函数内 import: 让 patch("pymilvus.Collection") 在测试中生效
        from pymilvus import Collection, CollectionSchema, DataType, FieldSchema

        self._ensure_connection()
        if not self._utility.has_collection(name):
            fields = [
                FieldSchema(name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=128),
                FieldSchema(name="document", dtype=DataType.VARCHAR, max_length=65535),
                FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=_EMBED_DIM),
                # P0-09: metadata JSON 序列化存动态字段, 权限过滤随行
                FieldSchema(name="meta_str", dtype=DataType.VARCHAR, max_length=65535),
            ]
            schema = CollectionSchema(fields, description=name, enable_dynamic_field=True)
            collection = Collection(name, schema=schema)
        else:
            collection = Collection(name)

        self._collection_cache[name] = collection
        return collection

    def get_or_create_collection(self, name: str):
        """兼容旧调用方: 返回 Milvus collection (经缓存)"""
        return self._get_or_create_collection(name)

    def clear_collection(self, name: str):
        """删除并重建 Collection（用于重新导入数据）"""
        try:
            self._ensure_connection()
            if self._utility.has_collection(name):
                self._utility.drop_collection(name)
        except Exception:
            pass
        self._collection_cache.pop(name, None)

    # ---------- 数据操作 ----------

    def add_documents(
        self,
        collection_name: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict] = None,
    ):
        """
        向 Collection 添加文档.

        embeddings 由本地 bge-m3 计算; metadatas 序列化为 JSON 动态字段.
        - metadatas=None → 仅 3 列 (向后兼容)
        - metadatas 长度与 ids 不匹配 → 降级仅写核心字段 (不抛错)
        """
        collection = self._get_or_create_collection(collection_name)
        embeddings = embedding_client.embed_texts(documents)

        use_meta = (
            metadatas is not None
            and len(metadatas) == len(ids)
        )
        if use_meta:
            meta_strs = [json.dumps(m, ensure_ascii=False) for m in metadatas]
            collection.insert([ids, documents, embeddings, meta_strs])
        else:
            collection.insert([ids, documents, embeddings])

    def search(
        self,
        collection_name: str,
        query: str,
        n_results: int = 5,
        where: dict = None,
    ) -> dict:
        """
        语义检索 (向量 + Milvus expr 过滤).

        返回 Chroma 形状 (双层列表):
            {"ids": [[...]], "documents": [[...]], "distances": [[...]], "metadatas": [[...]]}
        """
        collection = self._get_or_create_collection(collection_name)
        query_embedding = embedding_client.embed_single(query)

        expr = _to_milvus_filter(where)
        results = collection.search(
            data=[query_embedding],
            anns_field="embedding",
            param=_SEARCH_PARAMS,
            limit=n_results,
            expr=expr,
        )

        hits = results[0] if results else []
        out_ids, out_docs, out_dists, out_metas = [], [], [], []
        for h in hits:
            out_ids.append(str(h.id))
            meta_raw = h.entity.get("meta_str") if h.entity else None
            try:
                out_metas.append(json.loads(meta_raw) if meta_raw else {})
            except (ValueError, TypeError):
                out_metas.append({})
            out_docs.append(h.entity.get("document") if h.entity else "")
            out_dists.append(float(h.distance))

        return {
            "ids": [out_ids],
            "documents": [out_docs],
            "distances": [out_dists],
            "metadatas": [out_metas],
        }

    def get_all(self, collection_name: str) -> list[dict]:
        """
        获取 Collection 全部文档（BM25 重建用）

        返回:
            [{"id", "text", "metadata"}, ...]
        """
        collection = self._get_or_create_collection(collection_name)
        try:
            rows = collection.query(expr='id != ""', output_fields=["text", "meta_str"])
        except Exception:
            return []  # BM25 重建降级: 查询失败返回空 (部分可用优于整体不可用)
        docs = []
        for r in rows:
            meta_raw = r.get("meta_str")
            try:
                meta = json.loads(meta_raw) if meta_raw else {}
            except (ValueError, TypeError):
                meta = {}
            docs.append({
                "id": r.get("id"),
                "text": r.get("text", ""),
                "metadata": meta,
            })
        return docs

    def delete_by_where(self, collection_name: str, where: dict) -> int:
        """
        按元数据条件删除（删除某文档的全部分块用）

        返回:
            删除的文档数（尽力获取，失败返回 0）
        """
        collection = self._get_or_create_collection(collection_name)
        expr = _to_milvus_filter(where)
        if not expr:
            return 0
        try:
            existing = collection.query(expr=expr, output_fields=["id"])
            count = len(existing)
        except Exception:
            count = 0
        collection.delete(expr=expr)
        return count


# 全局单例
_store: ChromaStore | None = None


def get_chroma_store() -> ChromaStore:
    """获取向量存储全局单例"""
    global _store
    if _store is None:
        _store = ChromaStore()
    return _store
