"""
================================================================
模块名: chroma_store.py
作用: ChromaDB 向量存储封装

设计思路:
  1. 为什么用 ChromaDB 而不是 FAISS？
     → ChromaDB 是嵌入式数据库，无需独立部署，pip install 即用
     → 支持持久化存储，重启不丢失
     → 自带元数据过滤，适合按文档类型分区检索
  2. 为什么持久化到本地文件？
     → Demo 场景，避免额外服务依赖
     → 向量数据可重复使用，不需要每次重建
================================================================
"""

import chromadb
from chromadb.config import Settings
from app.config import settings
from app.retrieval.embedder import get_embedder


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
        
        每个 Collection 对应一类数据（如 faq、product、error_code），
        按类型分区检索可以提升准确率
        
        参数:
            name: Collection 名称
        返回:
            Collection 对象
        """
        if name not in self._collections:
            # 获取现有或创建新的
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
        
        参数:
            collection_name: Collection 名称
            ids: 文档唯一 ID 列表
            documents: 文档文本列表
            metadatas: 元数据列表（可选），如 {"type": "faq", "category": "billing"}
        """
        collection = self.get_or_create_collection(collection_name)
        embedder = get_embedder()
        
        # BGE-M3 嵌入
        embeddings = embedder.encode(documents, normalize_embeddings=True).tolist()
        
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
            collection_name: Collection 名称
            query: 查询文本
            n_results: 返回结果数量
            where: 元数据过滤条件（可选），如 {"category": "billing"}
        
        返回:
            {"ids": [...], "documents": [...], "distances": [...], "metadatas": [...]}
        """
        collection = self.get_or_create_collection(collection_name)
        embedder = get_embedder()
        
        query_embedding = embedder.encode([query], normalize_embeddings=True).tolist()
        
        return collection.query(
            query_embeddings=query_embedding,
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


# 全局单例
_chroma_store: ChromaStore = None


def get_chroma_store() -> ChromaStore:
    """获取 ChromaDB 全局单例"""
    global _chroma_store
    if _chroma_store is None:
        _chroma_store = ChromaStore()
    return _chroma_store