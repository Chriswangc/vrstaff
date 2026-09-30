"""
================================================================
模块名: l2_04_contextual_compression.py
作用: L2.04 上下文压缩 — LLMChainExtractor 风格
级别: L2 生产级 RAG 全链路
对应 SPEC: Q2.2 上下文压缩 / 治冗余提密度
对应面试题: LLMChainExtractor / EmbeddingsFilter / 压缩率与精度平衡
对比课程: L2.03 ThresholdRetriever(过滤低分) / L2.05 Rerank(精排)

设计思路:
  1. 上下文压缩的目的:
     → 检索出的 Document 可能含大量与 query 无关的段落
     → 喂给 LLM 前压缩成"与 query 直接相关的片段"
     → 节省 token,提高密度,减少 LLM "Lost in the Middle"
  2. LLMChainExtractor(本模块实现):
     → 把每个 Document 喂给 LLM,让它只保留与 query 相关的句子
     → 优点:精准(LLM 真正理解语义)
     → 缺点:慢(N 个文档 × N 次 LLM 调用)
  3. EmbeddingsFilter(本模块未实现,可参考):
     → 用 embedding 相似度过滤,比 LLM 抽取快得多
     → 适合大规模文档流
  4. 压缩率经验值:
     → 平均压缩 40-70%(原始 → 压缩后)
     → 与 query 相关度高的文档保留率高

LangChain/LangGraph 抽象映射:
  - ContextualCompressionRetriever: LangChain 官方压缩检索器
  - LLMChainExtractor: 提取式压缩器
  - EmbeddingsFilter: 嵌入过滤式压缩器
  - BaseRetriever: 检索器抽象基类
  - 注: 本模块自实现简化版,演示核心压缩逻辑
================================================================

运行方式:
  python -m app.learn.l2_rag_pipeline.l2_04_contextual_compression
"""

from typing import List, Optional

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.retrievers import BaseRetriever


# ============================================================
# Public API(Seam 1: CompressedKB)
# ============================================================

class CompressedKB(BaseRetriever):
    """
    上下文压缩检索器:用 LLM 抽取每个 Document 中与 query 相关的片段

    工作流程:
      1. 调用 inner retriever 检索 Documents
      2. 对每个 Document,调用 LLM 提取与 query 相关的句子
      3. 用提取的片段替换原 page_content(保留 metadata)
      4. 过滤掉提取后为空的 Document
    """

    inner: BaseRetriever
    llm: BaseChatModel

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: Optional[CallbackManagerForRetrieverRun] = None,
    ) -> List[Document]:
        """
        检索 + 压缩

        Args:
            query: 用户查询
            run_manager: LangChain 回调管理器

        Returns:
            压缩后的 Document 列表
        """
        from langchain_core.messages import HumanMessage, SystemMessage

        # 1. 检索
        raw_docs = self.inner._get_relevant_documents(query, run_manager=run_manager)

        # 2. 对每个文档做 LLM 抽取
        compressed: list[Document] = []
        for doc in raw_docs:
            try:
                prompt_text = (
                    f"用户查询: {query}\n\n"
                    f"文档内容: {doc.page_content}\n\n"
                    "请提取文档中与用户查询直接相关的句子。"
                    "如果整个文档都不相关,只输出:无相关内容\n"
                    "否则只输出提取的句子,用换行分隔。"
                )
                response = self.llm.invoke([
                    SystemMessage(content="你是文档压缩助手,只提取与 query 直接相关的内容。"),
                    HumanMessage(content=prompt_text),
                ])
                extracted = response.content.strip()

                # 过滤空结果
                if extracted and extracted != "无相关内容":
                    new_doc = Document(
                        page_content=extracted,
                        metadata={**doc.metadata, "compressed": True},
                    )
                    compressed.append(new_doc)
            except Exception:
                # 抽取失败时保留原文档(降级)
                compressed.append(doc)

        return compressed


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L2.04 CompressedKB 上下文压缩 演示")
    print("=" * 60)

    print("\n[1] 类签名:")
    print("  CompressedKB(BaseRetriever)")
    print("    inner: BaseRetriever")
    print("    llm: BaseChatModel")

    print("\n[2] 工作流程:")
    print("  inner 检索 → LLM 抽取与 query 相关片段 → 替换原 page_content → 过滤空结果")

    print("\n[3] 测试见 tests/learn_l2/test_l2_04_compression.py")