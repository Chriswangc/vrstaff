"""
================================================================
模块名: l2_03_threshold_retriever.py
作用: L2.03 阈值过滤 Retriever
级别: L2 生产级 RAG 全链路
对应 SPEC: Q2.2 Retriever 优化方式 / 阈值过滤 / TopK 动态
对应面试题: 拒绝低质量召回;TopK 动态调整
对比课程: L0 retrieval/chroma_store.py(无阈值) / L2.02 MultiQuery

设计思路:
  1. 阈值过滤的意义:
     → 向量检索的 top-K 可能包含低相关性文档
     → 设置阈值(< threshold 丢弃)可提高最终质量
     → 阈值经验值: cosine 相似度 0.7;欧氏距离 0.3
  2. TopK 动态:
     → 高质量 query:小 K(3-5)+ 高阈值(0.8)
     → 模糊 query:大 K(20)+ 低阈值(0.5)
     → 根据场景动态调整
  3. 兜底策略:
     → 全部被过滤(返回空)→ 降级到原始 inner_retriever 结果
     → 或返回"未找到"提示,触发查询改写

LangChain/LangGraph 抽象映射:
  - BaseRetriever: LangChain 检索器抽象基类
  - Inner retriever 模式:Retriever 嵌套 Retriever
  - similarity_score_threshold: LangChain 官方实现
  - 注: 本模块自实现简化版,演示过滤逻辑
================================================================

运行方式:
  python -m app.learn.l2_rag_pipeline.l2_03_threshold_retriever
"""

from typing import Any, List, Optional

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


# ============================================================
# Public API(Seam 1: ThresholdRetriever)
# ============================================================

class ThresholdRetriever(BaseRetriever):
    """
    阈值过滤 Retriever:过滤掉 score < threshold 的文档

    使用:
        inner = SomeRetriever(...)
        threshold_retriever = ThresholdRetriever(inner=inner, threshold=0.7)
        docs = threshold_retriever.invoke("query")
    """

    inner: BaseRetriever
    threshold: float = 0.7
    fallback_to_inner: bool = False  # 全部被过滤时是否降级到原始结果(默认关闭)

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: Optional[CallbackManagerForRetrieverRun] = None,
    ) -> List[Document]:
        """
        调用 inner 检索后,过滤低分文档

        Args:
            query: 用户查询
            run_manager: LangChain 回调管理器

        Returns:
            过滤后的 Document 列表
        """
        all_docs = self.inner._get_relevant_documents(query, run_manager=run_manager)

        # 按 score 过滤
        filtered = []
        for doc in all_docs:
            score = doc.metadata.get("score", 1.0)
            if score >= self.threshold:
                filtered.append(doc)

        # 兜底:如果全部被过滤,可显式开启降级到原始结果
        # (默认关闭:静默返回低相关文档是 RAG 垃圾进出的根源,拒答决策应交给上层)
        if not filtered and self.fallback_to_inner:
            return all_docs

        return filtered


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L2.03 ThresholdRetriever 阈值过滤 演示")
    print("=" * 60)

    print("\n[1] 类签名:")
    print("  ThresholdRetriever(BaseRetriever)")
    print("    inner: BaseRetriever")
    print("    threshold: float = 0.7")
    print("    fallback_to_inner: bool = True")

    print("\n[2] 真实运行需 inner Retriever:")
    print("  (测试见 tests/learn_l2/test_l2_03_threshold.py)")