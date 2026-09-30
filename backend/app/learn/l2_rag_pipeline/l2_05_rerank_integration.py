"""
================================================================
模块名: l2_05_rerank_integration.py
作用: L2.05 Rerank 链路集成 — CrossEncoderReranker 风格
级别: L2 生产级 RAG 全链路
对应 SPEC: Q2.2 Rerank 集成 / bge-reranker 接入标准流程
对应面试题: CrossEncoderReranker / ContextualCompressionRetriever / 两阶段架构
对比课程: L0 retrieval/reranker.py(自实现 HTTP 客户端) / L2.04 压缩

设计思路:
  1. Rerank 的意义:
     → 召回阶段(向量/BM25)追求"快而全",粗排 top-N
     → 重排阶段用 cross-encoder 精确计算 query-doc 相关性,"慢而准"
     → 两阶段架构是工业界 RAG 标准做法
  2. bge-reranker-v2-m3:
     → 开源免费,与 bge-m3 同族,中文效果好
     → cross-encoder:query 和 doc 拼接后联合编码,精度 > bi-encoder
  3. 优雅降级:
     → Rerank 服务不可用 → 保留原始顺序(降级而非失败)
  4. LangChain 集成:
     → ContextualCompressionRetriever + CrossEncoderReranker
     → 本模块自实现简化版,演示重排逻辑

LangChain/LangGraph 抽象映射:
  - ContextualCompressionRetriever: LangChain 压缩检索器
  - CrossEncoderReranker: LangChain 官方 Reranker
  - BaseRetriever: 检索器抽象
  - 注: 本模块演示核心逻辑;生产推荐 LangChain 官方 CrossEncoderReranker
================================================================

运行方式:
  python -m app.learn.l2_rag_pipeline.l2_05_rerank_integration
"""

from typing import Any, Callable, List, Optional

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever


# ============================================================
# Public API(Seam 1: RerankedKB)
# ============================================================

class RerankedKB(BaseRetriever):
    """
    Rerank 检索器:对 inner 检索结果用 cross-encoder 精排

    工作流程:
      1. inner retriever 检索 top-N(N 通常 10-20)
      2. 用 reranker 给每个文档打分
      3. 按 rerank_score 降序返回 top-K(K 通常 3-5)
    """

    inner: BaseRetriever
    # reranker: Callable[[str, list[str]], list[dict]] 返回 [{"index": ..., "relevance_score": ...}]
    reranker: Callable
    top_k: int = 5

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: Optional[CallbackManagerForRetrieverRun] = None,
    ) -> List[Document]:
        """
        检索 + Rerank

        Args:
            query: 用户查询
            run_manager: LangChain 回调管理器

        Returns:
            重排后的 Document 列表(按 rerank_score 降序,最多 top_k 个)
        """
        # 1. 粗排
        raw_docs = self.inner._get_relevant_documents(query, run_manager=run_manager)
        if not raw_docs:
            return []

        # 2. Rerank
        try:
            doc_texts = [d.page_content for d in raw_docs]
            rerank_results = self.reranker(query, doc_texts)
            # 重排结果按 relevance_score 降序
            rerank_results.sort(key=lambda x: x.get("relevance_score", 0), reverse=True)

            # 3. 重新组装 Documents
            reranked_docs: list[Document] = []
            for r in rerank_results[:self.top_k]:
                idx = r["index"]
                if idx < len(raw_docs):
                    new_doc = Document(
                        page_content=raw_docs[idx].page_content,
                        metadata={
                            **raw_docs[idx].metadata,
                            "rerank_score": r.get("relevance_score", 0.0),
                        },
                    )
                    reranked_docs.append(new_doc)
            return reranked_docs

        except Exception:
            # Rerank 服务不可用,降级到原始顺序
            return raw_docs[:self.top_k]


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L2.05 RerankedKB Rerank 链路 演示")
    print("=" * 60)

    print("\n[1] 类签名:")
    print("  RerankedKB(BaseRetriever)")
    print("    inner: BaseRetriever")
    print("    reranker: Callable[[str, list[str]], list[dict]]")
    print("    top_k: int = 5")

    print("\n[2] Rerank vs Vector Retrieval:")
    print("  Vector:  bi-encoder,  快,~80% 精度")
    print("  Rerank:  cross-encoder,慢,~95% 精度")
    print("  生产实践: 两阶段组合,向量召回 + Rerank 精排")

    print("\n[3] 测试见 tests/learn_l2/test_l2_05_rerank.py")