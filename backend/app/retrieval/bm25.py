"""
================================================================
模块名: bm25.py
作用: BM25 关键词检索 — rank_bm25 + jieba 分词，进程内实现

设计思路:
  1. 为什么需要 BM25（已有向量检索）？
     → 向量检索理解"语义"（网关≈gateway），但对精确词弱（错误码 ERR-SYS5001
        这类专有 token 会被平均化，召回差）
     → BM25 精确匹配关键词，错误码/系统名/工单号这类查询靠它兜底
     → 两者互补：向量管"意思像"，BM25 管"字面命中"
  2. 为什么进程内实现而非独立服务？
     → BM25 是纯 CPU 词法算法，38 条 FAQ 的索引内存 <1MB，查询 <1ms
     → 独立服务反而增加运维成本，没有收益
  3. 中文分词: jieba（rank_bm25 不自带分词，必须先切词）
  4. 索引生命周期: seed_data 构建后 pickle 持久化，运行时懒加载
================================================================
"""

import pickle
from pathlib import Path

import jieba
from rank_bm25 import BM25Okapi

from app.config import settings


def _tokenize(text: str) -> list[str]:
    """中文分词（jieba 切词 + 过滤空白）"""
    return [t for t in jieba.lcut(text) if t.strip()]


class BM25Index:
    """
    BM25 倒排索引

    用法:
        # 构建（seed 阶段）
        index = BM25Index()
        index.build([{"id": "faq_0", "text": "问题+答案文本"}, ...])
        index.save(path)

        # 查询（运行阶段）
        index = BM25Index.load(path)
        results = index.search("ERR-SYS5001 怎么处理", top_k=5)
    """

    def __init__(self):
        self.ids: list[str] = []
        self.texts: list[str] = []
        self._bm25: BM25Okapi | None = None

    def build(self, entries: list[dict]):
        """
        构建索引

        参数:
            entries: [{"id": ..., "text": ...}, ...]
            text 建议与 ChromaDB faqs 集合一致（question + answer）
        """
        self.ids = [e["id"] for e in entries]
        self.texts = [e["text"] for e in entries]
        corpus = [_tokenize(t) for t in self.texts]
        self._bm25 = BM25Okapi(corpus) if corpus else None

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        """
        关键词检索

        返回:
            [{"id", "text", "score"}, ...] 按分数降序，过滤零分文档
            （query 词不在语料中时分数全 0，过滤后返回空列表）
        """
        if self._bm25 is None:
            return []

        scores = self._bm25.get_scores(_tokenize(query))
        # 按分数降序取 top_k，过滤 score<=0（无词面命中的文档）
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        results = []
        for i in ranked[:top_k]:
            if scores[i] > 0:
                results.append({
                    "id": self.ids[i],
                    "text": self.texts[i],
                    "score": float(scores[i]),
                })
        return results

    def save(self, path: str):
        """持久化索引（pickle）"""
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump({"ids": self.ids, "texts": self.texts, "bm25": self._bm25}, f)

    @classmethod
    def load(cls, path: str) -> "BM25Index":
        """从文件加载索引"""
        index = cls()
        with open(path, "rb") as f:
            data = pickle.load(f)
        index.ids = data["ids"]
        index.texts = data["texts"]
        index._bm25 = data["bm25"]
        return index


# ============================================================
# 进程级单例（懒加载）
# ============================================================

_bm25_index: BM25Index | None = None


def get_bm25() -> BM25Index:
    """
    获取 BM25 索引单例

    索引文件不存在时返回空索引（检索降级为纯向量路，不中断）
    """
    global _bm25_index
    if _bm25_index is None:
        try:
            _bm25_index = BM25Index.load(settings.BM25_INDEX_PATH)
        except FileNotFoundError:
            print(f"[BM25] 索引文件不存在: {settings.BM25_INDEX_PATH}（请先运行 seed）")
            _bm25_index = BM25Index()
        except Exception as e:
            print(f"[BM25] 索引加载失败: {e}，降级为空索引")
            _bm25_index = BM25Index()
    return _bm25_index