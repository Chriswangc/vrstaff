"""
================================================================
模块名: embedding_client.py
作用: 本地向量化/重排客户端 — 进程内加载 bge-m3 + bge-reranker-v2-m3
级别: L0 工业基线 (dev 分支: 模型本地加载, 无 Infinity 容器)

设计思路:
  1. 为什么进程内加载而非 HTTP 服务？
     → dev 分支离线可跑：模型经 ModelScope 下载一次后从 settings.MODELS_DIR 加载
     → 免去 Infinity 容器依赖（requirements: sentence-transformers + FlagEmbedding）
  2. 懒加载单例: SentenceTransformer/FlagReranker (~2GB) 只在首次调用时加载,
     lru_cache 保证进程内单例; 加载失败返回 None → 调用方降级
  3. 嵌入缓存: 文本级 LRU (_EMBED_CACHE, 上限 _EMBED_CACHE_MAX),
     key = sha256(text)[:32] — 重复查询零成本
  4. rerank: FlagReranker.compute_score([[query, doc], ...]) → 按分降序;
     reranker 不可用时返回 score=0.0 的索引序列 (调用方保序降级)
================================================================
"""

import hashlib
from functools import lru_cache
from pathlib import Path

from app.config import settings

# 文本级嵌入缓存 (进程内; 上限超出后整体清空 — 简单可靠)
_EMBED_CACHE: dict[str, list[float]] = {}
_EMBED_CACHE_MAX = 2000


def _embed_cache_key(text: str) -> str:
    """文本 → sha256 hex 前 32 位 (确定性缓存键)"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _local_model_path(model_name: str) -> str:
    """模型名 → 本地路径 (MODELS_DIR/<basename>, 例 BAAI/bge-m3 → .../bge-m3)"""
    return str(Path(settings.MODELS_DIR) / Path(model_name).name)


@lru_cache(maxsize=1)
def _get_embedder():
    """懒加载 bge-m3 嵌入模型 (进程内单例)"""
    from sentence_transformers import SentenceTransformer

    path = _local_model_path(settings.EMBEDDING_MODEL_NAME)
    return SentenceTransformer(path, device=settings.EMBEDDING_DEVICE)


@lru_cache(maxsize=1)
def _get_reranker():
    """
    懒加载 bge-reranker-v2-m3 重排模型 (进程内单例).

    加载失败返回 None (调用方保序降级) — 重排是增强项, 不是硬依赖.
    """
    try:
        from FlagEmbedding import FlagReranker

        path = _local_model_path(settings.RERANK_MODEL_NAME)
        return FlagReranker(path, use_fp16=False)
    except Exception as e:
        print(f"[embedding_client] reranker 加载失败, 降级保序: {type(e).__name__}: {e}")
        return None


def clear_embed_cache() -> int:
    """清空嵌入缓存, 返回被清除的条目数"""
    n = len(_EMBED_CACHE)
    _EMBED_CACHE.clear()
    return n


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    批量文本嵌入 (bge-m3, 1024 维), 带文本级缓存

    异常:
        RuntimeError — 模型加载失败 (调用方负责降级处理)
    """
    if not texts:
        return []

    if len(_EMBED_CACHE) >= _EMBED_CACHE_MAX:
        _EMBED_CACHE.clear()

    keys = [_embed_cache_key(t) for t in texts]
    missing = [(i, t) for i, (t, k) in enumerate(zip(texts, keys)) if k not in _EMBED_CACHE]

    if missing:
        model = _get_embedder()
        import numpy as np

        arr = model.encode([t for _, t in missing])
        vectors = np.atleast_2d(arr).tolist()
        for (idx, _), vec in zip(missing, vectors):
            _EMBED_CACHE[keys[idx]] = vec

    return [_EMBED_CACHE[k] for k in keys]


def embed_single(text: str) -> list[float]:
    """单条文本嵌入"""
    return embed_texts([text])[0]


def rerank(
    query: str,
    documents: list[str],
    top_n: int | None = None,
) -> list[dict]:
    """
    重排: cross-encoder 对 (query, doc) 逐对打分, 按分数降序.

    返回: [{"index": int, "score": float, "text": str}, ...] (score 降序)
      - reranker 不可用 → score 全 0.0, 保持原序 (调用方降级)
      - top_n 缺省返回全部
    """
    if not documents:
        return []

    reranker = _get_reranker()
    if reranker is None:
        items = [{"index": i, "score": 0.0, "text": d} for i, d in enumerate(documents)]
        return items[:top_n] if top_n else items

    pairs = [[query, d] for d in documents]
    scores = reranker.compute_score(pairs)
    if isinstance(scores, (int, float)):
        scores = [scores]

    items = [
        {"index": i, "score": float(s), "text": d}
        for i, (s, d) in enumerate(zip(scores, documents))
    ]
    items.sort(key=lambda x: x["score"], reverse=True)
    return items[:top_n] if top_n else items


def health_check() -> bool:
    """检查本地嵌入模型是否可用（用于健康检查/启动等待）"""
    try:
        _get_embedder()
        return True
    except Exception:
        return False
