"""
================================================================
模块名: l2_02_multi_query_retriever.py
作用: L2.02 MultiQueryRetriever 多视角改写
级别: L2 生产级 RAG 全链路
对应 SPEC: Q2.2 MultiQueryRetriever / 用 LLM 生成多 query 解决近义
对应面试题: 多视角 query 改写;成本/收益权衡
对比课程: L0 retrieval/graph_rag.py(单 query 检索) / L2.06 EnsembleRetriever

设计思路:
  1. MultiQueryRetriever:用 LLM 把 1 个 query 改写为 N 个视角的 query
     → 例如:"支付网关" → ["支付网关", "支付通道", "core payment gateway"]
     → 每个 query 独立检索,合并去重结果
  2. 解决"近义但召回少"问题:
     → 用户表述多样化("网关"、"通道"、"gateway")
     → 向量模型可能漏召某些表述 → 多 query 兜底
  3. 成本/收益权衡:
     → 优势: 召回率显著提升(经验 +20-40%)
     → 劣势: LLM 调用 N 次,N 倍成本
     → 生产实践: N=3-5,按业务场景调整

LangChain/LangGraph 抽象映射:
  - BaseRetriever: LangChain 检索器抽象基类
  - VectorStore.similarity_search(): 向量检索接口
  - LLMChain: 把 query 改写包装为 LangChain Chain
  - _get_relevant_documents: BaseRetriever 抽象方法,返回 list[Document]
  - 注: 本模块自实现简化版 MultiQueryRetriever;生产可用 LangChain 官方版本
================================================================

运行方式:
  python -m app.learn.l2_rag_pipeline.l2_02_multi_query_retriever
"""

from typing import Any, List, Optional

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.retrievers import BaseRetriever
from langchain_core.vectorstores import VectorStore


# ============================================================
# Public API(Seam 1: MultiQueryKB)
# ============================================================

class MultiQueryKB(BaseRetriever):
    """
    多视角 query 改写检索器

    工作流程:
      1. 用 LLM 把输入 query 改写为多个视角的 queries(默认 3 个)
      2. 每个 query 独立调用向量库检索
      3. 合并所有检索结果,按 page_content 去重
      4. 返回去重后的 list[Document]
    """

    vectorstore: VectorStore
    llm: BaseChatModel
    n_queries: int = 3

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: Optional[CallbackManagerForRetrieverRun] = None,
    ) -> List[Document]:
        """
        多 query 检索实现

        Args:
            query: 原始用户查询
            run_manager: LangChain 回调管理器(用于 trace)

        Returns:
            去重后的 Document 列表
        """
        # 1. LLM 生成多 query
        queries = self._generate_queries(query)

        # 2. 每个 query 独立检索
        all_docs: list[Document] = []
        for q in queries:
            try:
                docs = self.vectorstore.similarity_search(q, k=5)
                all_docs.extend(docs)
            except Exception as e:
                # 优雅降级:某个 query 检索失败,继续其他
                if run_manager:
                    run_manager.on_text(f"query '{q}' 检索失败: {e}")

        # 3. 按 page_content 去重(保留首次出现)
        seen: set[str] = set()
        unique_docs: list[Document] = []
        for doc in all_docs:
            key = doc.page_content[:100]  # 前 100 字符做去重 key
            if key not in seen:
                seen.add(key)
                unique_docs.append(doc)

        return unique_docs

    def _generate_queries(self, original_query: str) -> list[str]:
        """
        用 LLM 生成多个视角的 query

        Args:
            original_query: 用户原始查询

        Returns:
            list[str]: 包含原 query + LLM 改写的 queries
        """
        from langchain_core.messages import HumanMessage, SystemMessage

        prompt = (
            "你是企业内部知识库助手。用户给出一个查询,请生成 3 个不同视角的改写版本,"
            "用换行分隔,只输出改写后的 queries,不要其他内容。"
        )
        response = self.llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=original_query),
        ])

        # 解析 LLM 输出(每行一个 query)
        generated = [q.strip() for q in response.content.split("\n") if q.strip()]
        # 加上原始 query
        return [original_query] + generated[:self.n_queries - 1]


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L2.02 MultiQueryRetriever 多视角改写 演示")
    print("=" * 60)

    print("\n[1] 类继承关系:")
    print(f"  MultiQueryKB 继承 BaseRetriever: True(预期)")

    print("\n[2] 真实运行需 mock vector store + 真实 LLM:")
    print("  (测试见 tests/learn_l2/test_l2_02_multi_query.py)")