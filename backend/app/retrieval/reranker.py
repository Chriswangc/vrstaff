"""
================================================================
模块名: reranker.py
作用: 本地重排服务客户端 — 调用 Docker 部署的 Infinity (bge-reranker-v2-m3)

设计思路:
  1. 为什么要重排（Rerank）？
     → 召回阶段（向量+BM25）追求"快而全"，粗排 top-10
     → 重排阶段用 cross-encoder 精确计算 query-doc 相关性，"慢而准"
     → 两阶段架构是工业界 RAG 标准做法
  2. bge-reranker-v2-m3:
     → 开源免费，与 bge-m3 同族，中文效果好
     → cross-encoder 结构：query 和 doc 拼接后联合编码，精度高于 bi-encoder
  3. 优雅降级:
     → 重排服务不可用时，调用方（graph_rag）保持 RRF 融合顺序，不中断检索
================================================================
"""

import httpx
from app.config import settings


def rerank(
    query: str,
    documents: list[str],
    top_n: int | None = None,
) -> list[dict]:
    """
    对候选文档按与 query 的相关性重排

    参数:
        query: 用户查询
        documents: 候选文档文本列表
        top_n: 返回前 N 条（None 表示全部）

    返回:
        [{"index": 原始位置, "score": 分数}, ...] 按分数降序

    异常:
        httpx.HTTPError — 服务不可用时抛出（调用方负责降级）
    """
    if not documents:
        return []

    payload = {
        "model": settings.RERANK_MODEL_NAME,
        "query": query,
        "documents": documents,
    }
    if top_n is not None:
        payload["top_n"] = top_n

    response = httpx.post(
        f"{settings.RERANK_API_URL}/rerank",
        json=payload,
        timeout=30.0,
    )
    response.raise_for_status()

    results = response.json()["results"]
    return [
        {"index": r["index"], "relevance_score": r["relevance_score"]}
        for r in results
    ]


def health_check() -> bool:
    """检查重排服务是否可用"""
    try:
        response = httpx.get(
            f"{settings.RERANK_API_URL}/health",
            timeout=5.0,
        )
        return response.status_code == 200
    except httpx.HTTPError:
        return False