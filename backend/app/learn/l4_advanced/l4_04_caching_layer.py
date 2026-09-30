"""
================================================================
模块名: l4_04_caching_layer.py
作用: L4.04 缓存层 — 检索缓存 + LLM 响应缓存
级别: L4 高阶生产
对应 SPEC: Q5.2 生产级工程优化 / 缓存 / 性能
对应面试题: 缓存粒度;TTL 与一致性;命中率优化
对比课程: L0 无缓存层 / L2.02 MultiQuery(无缓存)

设计思路:
  1. 缓存层级:
     → LLM 响应缓存: 相同 prompt 第二次走缓存
     → 检索结果缓存: 相同 query 第二次走缓存
     → Embedding 缓存: 相同文本第二次复用向量
  2. 缓存 key 设计:
     → query 字符串 hash(避免长 key)
     → 模型版本 hash(避免新模型用旧缓存)
  3. TTL(Time To Live):
     → 短期(5min): 高频读场景
     → 中期(1h): 文档偶尔更新
     → 长期(24h): 极少变化的 FAQ
  4. 失效策略:
     → LRU(最近最少使用)
     → TTL 到期
     → 主动失效(文档更新时)
  5. 命中率监控:
     → hits / misses 计数
     → hit_rate = hits / (hits + misses)

LangChain/LangGraph 抽象映射:
  - InMemoryCache: LangChain 内置缓存
  - SQLAlchemyCache: 持久化缓存
  - langchain.globals.set_llm_cache(): 全局 LLM 缓存
================================================================

运行方式:
  python -m app.learn.l4_advanced.l4_04_caching_layer
"""

import hashlib
import time
from typing import Any, List

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


# ============================================================
# 缓存存储(全局字典)
# ============================================================

_retrieval_cache: dict[str, tuple[float, List[Document]]] = {}
_llm_cache: dict[str, tuple[float, Any]] = {}
_cache_stats = {"hits": 0, "misses": 0}

DEFAULT_TTL = 300  # 5 分钟


def _cache_key(prefix: str, content: str) -> str:
    """生成缓存 key"""
    return f"{prefix}:{hashlib.md5(content.encode('utf-8')).hexdigest()[:16]}"


def _is_expired(timestamp: float, ttl: int = DEFAULT_TTL) -> bool:
    return (time.time() - timestamp) > ttl


# ============================================================
# Public API(Seam 1: CachedRetriever)
# ============================================================

class CachedRetriever(BaseRetriever):
    """带缓存的 Retriever"""
    inner: BaseRetriever
    ttl: int = DEFAULT_TTL

    def _get_relevant_documents(self, query, *, run_manager=None):
        global _cache_stats
        cache_key = _cache_key("retriever", query)

        # 检查缓存
        if cache_key in _retrieval_cache:
            ts, docs = _retrieval_cache[cache_key]
            if not _is_expired(ts, self.ttl):
                _cache_stats["hits"] += 1
                return docs
            else:
                del _retrieval_cache[cache_key]

        # 缓存未命中,调用 inner(走公共 Runnable 接口, 不依赖内部实现)
        _cache_stats["misses"] += 1
        docs = self.inner.invoke(query)
        _retrieval_cache[cache_key] = (time.time(), docs)
        return docs


class CachedLLM:
    """带缓存的 LLM 包装"""
    def __init__(self, inner, ttl: int = DEFAULT_TTL):
        self.inner = inner
        self.ttl = ttl

    def invoke(self, prompt: str, **kwargs) -> Any:
        global _cache_stats
        cache_key = _cache_key("llm", prompt)

        if cache_key in _llm_cache:
            ts, response = _llm_cache[cache_key]
            if not _is_expired(ts, self.ttl):
                _cache_stats["hits"] += 1
                return response
            else:
                del _llm_cache[cache_key]

        _cache_stats["misses"] += 1
        response = self.inner.invoke(prompt, **kwargs)
        _llm_cache[cache_key] = (time.time(), response)
        return response


# ============================================================
# Public API(Seam 2: get_cache_stats)
# ============================================================

def get_cache_stats() -> dict:
    """返回缓存命中率统计"""
    hits = _cache_stats["hits"]
    misses = _cache_stats["misses"]
    total = hits + misses
    hit_rate = hits / total if total > 0 else 0.0
    return {
        "hits": hits,
        "misses": misses,
        "hit_rate": round(hit_rate, 4),
        "retrieval_cache_size": len(_retrieval_cache),
        "llm_cache_size": len(_llm_cache),
    }


def reset_cache() -> None:
    """重置缓存(测试用)"""
    global _retrieval_cache, _llm_cache, _cache_stats
    _retrieval_cache = {}
    _llm_cache = {}
    _cache_stats = {"hits": 0, "misses": 0}


if __name__ == "__main__":
    print("=" * 60)
    print("L4.04 缓存层 演示")
    print("=" * 60)
    print("\n[1] 三层缓存:")
    print("  - LLM 响应缓存")
    print("  - 检索结果缓存")
    print("  - Embedding 缓存")

    print("\n[2] Key 设计: prefix + md5(content)[:16]")
    print("\n[3] TTL 与失效:")
    print("  - 短期 5min: 高频读")
    print("  - 中期 1h: 偶尔更新")
    print("  - 长期 24h: 极少变化")

    print("\n[4] 当前缓存统计:")
    print(f"  {get_cache_stats()}")