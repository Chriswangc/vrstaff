"""
================================================================
模块名: embedder.py
作用: BGE-M3 文本嵌入模型封装

设计思路:
  1. 为什么选择 BGE-M3？
     → 智源（BAAI）出品，中文 SOTA 嵌入模型，1024 维向量
     → 支持多语言，中文场景表现优异
     → 开源免费，可通过 sentence-transformers 直接加载
  2. 为什么封装成单例？
     → 模型加载开销大（~2GB 内存），全局复用避免重复加载
================================================================
"""

from functools import lru_cache
from sentence_transformers import SentenceTransformer

# BGE-M3 模型名称
MODEL_NAME = "BAAI/bge-m3"


@lru_cache(maxsize=1)
def get_embedder() -> SentenceTransformer:
    """
    获取 BGE-M3 嵌入模型单例
    
    使用 lru_cache 确保全局只加载一次模型。
    首次调用会下载模型（约 2GB），后续调用直接返回缓存实例。
    """
    print(f"[Embedder] 加载模型: {MODEL_NAME} ...")
    model = SentenceTransformer(MODEL_NAME)
    print(f"[Embedder] 模型加载完成，向量维度: {model.get_sentence_embedding_dimension()}")
    return model


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    批量文本嵌入
    
    参数:
        texts: 待嵌入的文本列表
    
    返回:
        嵌入向量列表，每个向量为 1024 维 float 列表
    
    示例:
        vectors = embed_texts(["重疾理赔需要什么材料", "犹豫期内退保能退多少钱"])
        # vectors[0] 是 1024 维向量
    """
    model = get_embedder()
    embeddings = model.encode(texts, normalize_embeddings=True)
    return embeddings.tolist()


def embed_single(text: str) -> list[float]:
    """
    单条文本嵌入
    
    参数:
        text: 待嵌入的文本
    
    返回:
        1024 维 float 列表
    """
    return embed_texts([text])[0]