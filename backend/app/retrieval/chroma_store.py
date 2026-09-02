"""
================================================================
模块名: chroma_store.py
作用: ChromaDB 向量存储封装（嵌入计算由 Infinity 服务承担）

设计思路:
  1. 为什么用 ChromaDB 而不是 FAISS？
     → ChromaDB 是嵌入式数据库，无需独立部署，pip install 即用
     → 支持持久化存储，重启不丢失
     → 自带元数据过滤，可按 label 分区检索（entity_linker 用到）
  2. 嵌入来源:
     → 旧版: 进程内 sentence-transformers 加载 bge-m3（安装 2GB+ torch）
     → 新版: 调用 Docker 部署的 Infinity 服务（OpenAI 兼容 /embeddings）
     → 好处: 后端轻量化，模型与业务进程解耦，重启不重载模型
  3. 为什么持久化到本地文件？
     → Demo 场景，避免额外服务依赖
     → 向量数据可重复使用，不需要每次重建
================================================================
"""

import chromadb
from chromadb.config import Settings
from app.config import settings
from app.utils import embedding_client


class ChromaStore:
    """
    ChromaDB 向量存储封装

    提供 Collection 管理、文档添加、语义检索等基础操作
    """

    def __init__(self):
        # 初始化持久化客户端
        self.client = chromadb.PersistentClient(
            path=settings.CHROMA_PERSIST_DIR,
            settings=Settings(anonymized_telemetry=False),
        )
        self._collections = {}

    def get_or_create_collection(self, name: str):
        """
        获取或创建 Collection

        每个 Collection 对应一类数据（如 faq、entities），
        按类型分区检索可以提升准确率
        """
        if name not in self._collections:
            try:
                self._collections[name] = self.client.get_collection(name)
            except Exception:
                self._collections[name] = self.client.create_collection(name)
        return self._collections[name]

    def add_documents(
        self,
        collection_name: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict] = None,
    ):
        """
        向 Collection 添加文档

        嵌入向量由 Infinity 服务计算（bge-m3, 1024 维, 归一化）
        """
        collection = self.get_or_create_collection(collection_name)

        # 调用向量化服务
        embeddings = embedding_client.embed_texts(documents)

        collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    def search(
        self,
        collection_name: str,
        query: str,
        n_results: int = 5,
        where: dict = None,
    ) -> dict:
        """
        语义检索

        参数:
            query: 查询文本
            n_results: 返回结果数量
            where: 元数据过滤条件，如 {"label": {"$in": ["Product"]}}

        返回:
            {"ids": [...], "documents": [...], "distances": [...], "metadatas": [...]}
        """
        collection = self.get_or_create_collection(collection_name)

        query_embedding = embedding_client.embed_single(query)

        return collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where=where,
        )

    def clear_collection(self, name: str):
        """清空 Collection（用于重新导入数据）"""
        try:
            self.client.delete_collection(name)
            self._collections.pop(name, None)
        except Exception:
            pass

    def get_all(self, collection_name: str) -> list[dict]:
        """
        获取 Collection 全部文档（BM25 重建用）

        返回:
            [{"id", "text", "metadata"}, ...]
        """
        collection = self.get_or_create_collection(collection_name)
        result = collection.get()
        docs = []
        for i, doc_id in enumerate(result.get("ids", [])):
            docs.append({
                "id": doc_id,
                "text": result["documents"][i] if result.get("documents") else "",
                "metadata": result["metadatas"][i] if result.get("metadatas") else {},
            })
        return docs

    def delete_by_where(self, collection_name: str, where: dict) -> int:
        """
        按元数据条件删除（删除某文档的全部分块用）

        参数:
            where: ChromaDB 过滤条件，如 {"doc_id": "doc_xxx"}

        返回:
            删除的文档数（尽力获取，失败返回 0）
        """
        collection = self.get_or_create_collection(collection_name)
        try:
            existing = collection.get(where=where)
            count = len(existing.get("ids", []))
        except Exception:
            count = 0
        collection.delete(where=where)
        return count


# 全局单例
_chroma_store: ChromaStore = None


def get_chroma_store() -> ChromaStore:
    """获取 ChromaDB 全局单例"""
    global _chroma_store
    if _chroma_store is None:
        _chroma_store = ChromaStore()
    return _chroma_store