"""
================================================================
模块名: embedding_client.py
作用: 本地向量化服务客户端 — 调用 Docker 部署的 Infinity (bge-m3)

设计思路:
  1. 为什么改为 HTTP 服务而非进程内 sentence-transformers？
     → 向量化与业务进程解耦：后端重启不用重新加载 ~2GB 模型
     → 统一生态：embedding + reranker 由同一 Docker 服务提供
     → 省依赖：后端不再需要 torch/sentence-transformers（安装体积 -2GB+）
  2. API 协议: OpenAI 兼容的 POST /embeddings
     Infinity (v2) 同时服务多个模型，通过 model 字段路由
  3. 服务地址:
     → 本地开发: http://localhost:7997
     → 后端也在 Docker 内: http://infinity:7997（compose 服务名）
================================================================
"""

import httpx
from app.config import settings


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    批量文本嵌入

    参数:
        texts: 待嵌入文本列表

    返回:
        嵌入向量列表（bge-m3 为 1024 维）

    异常:
        httpx.HTTPError — 服务不可用/超时（调用方负责降级处理）
    """
    if not texts:
        return []

    response = httpx.post(
        f"{settings.EMBEDDING_API_URL}/embeddings",
        json={
            "model": settings.EMBEDDING_MODEL_NAME,
            "input": texts,
        },
        timeout=60.0,  # 大批量编码耗时较长
    )
    response.raise_for_status()

    data = response.json()["data"]
    # 按 index 排序，保证与输入顺序一致
    data.sort(key=lambda d: d["index"])
    return [item["embedding"] for item in data]


def embed_single(text: str) -> list[float]:
    """单条文本嵌入"""
    return embed_texts([text])[0]


def health_check() -> bool:
    """检查向量化服务是否可用（用于健康检查/启动等待）"""
    try:
        response = httpx.get(
            f"{settings.EMBEDDING_API_URL}/health",
            timeout=5.0,
        )
        return response.status_code == 200
    except httpx.HTTPError:
        return False