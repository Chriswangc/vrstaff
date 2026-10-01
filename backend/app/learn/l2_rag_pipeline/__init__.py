"""
================================================================
模块名: l2_rag_pipeline/__init__.py
作用: L2 生产级 RAG 全链路 — Seams 索引
级别: L2 生产级 RAG 全链路
对应 SPEC: 1.2 企业进阶实战 → LangChain 生产级 RAG 全链路开发
对应面试题: Q2.2 LangChain RAG 工程落地高频追问

================================================================
⭐ Seams 定义(TDD 测试目标 + 用户签字 gate)
================================================================

【Seam 1】 l2_01_chunking_strategies.py — 多级切片策略
  Public API:
    def chunk_by_recursive(text: str, chunk_size: int = 500, overlap: int = 100) -> list[str]:
        RecursiveCharacterTextSplitter 风格: 按段落/句号/字符优先级切分
    def chunk_by_markdown_headers(text: str) -> list[str]:
        按 Markdown 标题分层切分,保留 header metadata
    def chunk_semantic(text: str, embedder) -> list[str]:
        基于 embedding 相似度的语义切分(SemanticChunker)
  核心抽象: RecursiveCharacterTextSplitter、MarkdownHeaderTextSplitter、SemanticChunker
  面试采分点: 切片大小/重叠/边界选择;中文场景调优;Recursive vs Semantic

【Seam 2】 l2_02_multi_query_retriever.py — MultiQueryRetriever 多视角改写
  Public API:
    class MultiQueryKB(BaseRetriever):
        def _get_relevant_documents(self, query: str) -> list[Document]:
            LLM 生成多个 query 改写版本,合并检索结果
  核心抽象: MultiQueryRetriever、LLM 生成 query 变体
  面试采分点: 用 LLM 解决"近义但召回少";成本/收益权衡

【Seam 3】 l2_03_threshold_retriever.py — 阈值过滤 Retriever
  Public API:
    class ThresholdRetriever(BaseRetriever):
        def __init__(self, inner: BaseRetriever, threshold: float):
            相似度阈值过滤,低于阈值丢弃
        def _get_relevant_documents(self, query: str) -> list[Document]:
            只返回 score >= threshold 的文档
  核心抽象: similarity_score_threshold、TopK 动态
  面试采分点: 拒绝低质量召回;阈值经验值 0.7

【Seam 4】 l2_04_contextual_compression.py — 上下文压缩
  Public API:
    class CompressedKB(BaseRetriever):
        def _get_relevant_documents(self, query: str) -> list[Document]:
            LLMChainExtractor 抽取与 query 相关的片段,去除冗余
  核心抽象: LLMChainExtractor、EmbeddingsFilter、ContextualCompressionRetriever
  面试采分点: 治冗余提密度;压缩率与精度平衡

【Seam 5】 l2_05_rerank_integration.py — Rerank 链路集成
  Public API:
    class RerankedKB(BaseRetriever):
        def _get_relevant_documents(self, query: str) -> list[Document]:
            CrossEncoderReranker 精排
  核心抽象: CrossEncoderReranker(bge-reranker-v2-m3)、ContextualCompressionRetriever
  面试采分点: bge-reranker 接入标准流程;两阶段架构

【Seam 6】 l2_06_ensemble_hybrid.py — 混合检索 EnsembleRetriever + RRF
  Public API:
    class HybridRRFRetriever(BaseRetriever):
        def _get_relevant_documents(self, query: str) -> list[Document]:
            向量 + BM25 + 图谱 三路 RRF 融合
  核心抽象: EnsembleRetriever、RRF 算法
  面试采分点: 多路融合的关键组件;RRF vs 加权平均

【Seam 7】 l2_07_lost_in_middle_fix.py — Lost in the Middle 解决方案
  Public API:
    def reorder_for_lost_in_middle(docs: list[Document]) -> list[Document]:
        LongContextReorder: 关键片段前置/后置,中间放次要信息
  核心抽象: LongContextReorder
  面试采分点: Lost in the Middle 现象与代码级解决方案

================================================================
TDD 工作流
================================================================

每个 demo 严格遵循:
  RED:   tests/learn_l2/test_<demo>.py 写一个失败测试 → 断言 public seam 行为
  GREEN: app/learn/l2_rag_pipeline/<demo>.py 写最少实现
  REFACTOR: 加中文 docstring + LangChain 抽象映射

测试 mock 准则:
  - mock vector store (conftest.py) — 返回固定 Document 列表
  - mock LLM (conftest.py) — 返回固定 query 改写结果
  - 每个 Retriever 至少测试 _get_relevant_documents 输入输出
  - 输入: query string;输出: list[Document]

================================================================
"""
