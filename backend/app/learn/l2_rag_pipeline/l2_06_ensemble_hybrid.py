"""
================================================================
模块名: l2_06_ensemble_hybrid.py
作用: L2.06 EnsembleRetriever 混合检索 + RRF 融合
级别: L2 生产级 RAG 全链路
对应 SPEC: Q2.2 Retriever 优化 / 混合检索 / 向量+BM25+图谱三路融合
对应面试题: 多路融合 / RRF vs 加权平均 / EnsembleRetriever
对比课程: L0 retrieval/graph_rag.py(四路混合 + 自实现 RRF) / L2.02 MultiQuery

设计思路:
  1. 多路混合检索的意义:
     → 向量路: 语义相似("网关"≈"gateway")— 但错误码/工单号召回差
     → BM25 路: 关键词精确匹配 — 错误码/系统名靠它兜底
     → 图谱路: 结构化关系扩展 — 实体邻居补充事实上下文
     → 三路互补,覆盖更多 query 类型
  2. RRF(Reciprocal Rank Fusion)融合算法:
     → score(doc) = Σ 1/(k + rank_i)
     → rank_i 是该文档在第 i 路的排名(从 1 开始)
     → k 是平滑常数(标准值 60)
     → 优点: 无需各路分数归一化,自然处理不同 score 量纲
  3. LangChain EnsembleRetriever:
     → 官方实现支持 weighted Reciprocal Rank
     → 本模块自实现 RRF,演示核心算法

LangChain/LangGraph 抽象映射:
  - EnsembleRetriever: LangChain 官方多路融合检索器
  - weighted_reciprocal_rank: LangChain 工具函数
  - BaseRetriever: 检索器抽象基类
  - 注: 本模块自实现 RRF;L0 graph_rag.py 是工业基线对照版
================================================================

运行方式:
  python -m app.learn.l2_rag_pipeline.l2_06_ensemble_hybrid
"""

from typing import List, Optional

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


# ============================================================
# Public API(Seam 1: HybridRRFRetriever)
# ============================================================

class HybridRRFRetriever(BaseRetriever):
    """
    多路混合检索器:用 RRF(Reciprocal Rank Fusion)融合多路结果

    使用:
        vector_retriever = ...
        bm25_retriever = ...
        graph_retriever = ...
        hybrid = HybridRRFRetriever(retrievers=[vector_retriever, bm25_retriever, graph_retriever])
        docs = hybrid.invoke("query")
    """

    retrievers: List[BaseRetriever]
    k: int = 60  # RRF 平滑常数
    top_n: int = 10  # 最终返回前 N 个

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: Optional[CallbackManagerForRetrieverRun] = None,
    ) -> List[Document]:
        """
        多路融合检索

        Args:
            query: 用户查询
            run_manager: LangChain 回调管理器

        Returns:
            RRF 融合后的 Document 列表(按 rrf_score 降序)
        """
        # 1. 各路独立检索(并行/串行均可,本模块串行简化)
        all_lists: list[list[Document]] = []
        for retriever in self.retrievers:
            try:
                docs = retriever._get_relevant_documents(query, run_manager=run_manager)
                all_lists.append(docs)
            except Exception:
                # 某路失败,降级为空列表
                all_lists.append([])

        # 2. RRF 融合
        scores: dict[str, float] = {}
        doc_map: dict[str, Document] = {}

        for ranked_list in all_lists:
            for rank, doc in enumerate(ranked_list):
                # 用 page_content 前 100 字符做去重 key
                key = doc.page_content[:100]
                if not key:
                    continue
                scores[key] = scores.get(key, 0.0) + 1.0 / (self.k + rank + 1)
                if key not in doc_map:
                    doc_map[key] = doc

        if not scores:
            return []

        # 3. 按 RRF 分数降序
        sorted_keys = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
        results: list[Document] = []
        for key in sorted_keys[:self.top_n]:
            doc = doc_map[key]
            # 把 rrf_score 写入 metadata
            new_doc = Document(
                page_content=doc.page_content,
                metadata={**doc.metadata, "rrf_score": round(scores[key], 6)},
            )
            results.append(new_doc)

        return results


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L2.06 HybridRRFRetriever 混合检索 演示")
    print("=" * 60)

    print("\n[1] RRF 融合算法:")
    print("  score(doc) = Σ 1/(k + rank_i)")
    print("  k = 60 (标准平滑常数)")
    print("  rank_i: doc 在第 i 路的排名(从 1 开始)")

    print("\n[2] 多路混合:")
    print("  - 向量检索(语义理解)")
    print("  - BM25 检索(关键词精确)")
    print("  - 图谱检索(实体邻居)")
    print("  三者互补 → RRF 融合 → 更高召回率")

    print("\n[3] 测试见 tests/learn_l2/test_l2_06_ensemble.py")