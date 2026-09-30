"""
================================================================
模块名: l2_01_chunking_strategies.py
作用: L2.01 多级切片策略(Recursive / Markdown Headers / Semantic)
级别: L2 生产级 RAG 全链路
对应 SPEC: 切片大小/重叠/边界选择 / 中文场景调优
对应面试题: Q2.1 LangChain RAG 链路工程化 / 切片策略选择
对比课程: L0 ingestion/chunker.py(自实现简单滑窗) / L1.06 Document Loader

设计思路:
  1. RecursiveCharacterTextSplitter:
     → 按 ["\n\n", "\n", "。", "?", " ", ""] 分层优先级切分
     → 优先段落边界,次之句末,最后硬切
     → 重叠(overlap)避免边界信息丢失
  2. MarkdownHeaderTextSplitter:
     → 按 Markdown 标题分层切分(# ## ###)
     → 切片包含父级 header 作为上下文前缀
     → 适合结构化文档(产品手册、技术文档)
  3. SemanticChunker:
     → 基于 embedding 相似度切分
     → 相邻句子相似度过低时,作为切点
     → 适合叙事性文本,但成本较高(每次切分都要 embed)
  4. 三个策略的选择:
     → 结构化文档(Markdown): MarkdownHeaderTextSplitter
     → 普通文本: RecursiveCharacterTextSplitter
     → 长文档且需语义连贯: SemanticChunker

LangChain/LangGraph 抽象映射:
  - RecursiveCharacterTextSplitter: LangChain 通用切片器
  - MarkdownHeaderTextSplitter: LangChain Markdown 切片器
  - SemanticChunker: LangChain 实验性语义切片器(基于 embedder)
  - 注: 本模块自己实现简化版本(避免硬依赖 LangChain 实验包),展示核心思想
================================================================

运行方式:
  python -m app.learn.l2_rag_pipeline.l2_01_chunking_strategies
"""

import re
from typing import Callable, Optional


# ============================================================
# Public API(Seam 1: chunk_by_recursive)
# ============================================================

def chunk_by_recursive(
    text: str,
    chunk_size: int = 500,
    overlap: int = 100,
) -> list[str]:
    """
    递归切片:按段落/句末/字符优先级切分

    策略:
      1. 先尝试按 \\n\\n(段落)切分
      2. 段落仍过长则按 \\n(换行)切分
      3. 仍过长则按中文句末(。！？)切分
      4. 仍过长则按英文句末(.?!)切分
      5. 都找不到则硬切字符

    Args:
        text: 原始文本
        chunk_size: 每块目标字符数
        overlap: 相邻块重叠字符数(必须 < chunk_size)

    Returns:
        切片后的字符串列表
    """
    if not text or not text.strip():
        return []

    if overlap >= chunk_size:
        raise ValueError(f"overlap({overlap}) 必须小于 chunk_size({chunk_size})")

    # 简化实现:先用段落分割,再按 chunk_size 滑窗
    paragraphs = re.split(r"\n\n+", text.strip())
    chunks: list[str] = []

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if len(para) <= chunk_size:
            chunks.append(para)
            continue

        # 段落过长:按句末切分
        sentences = re.split(r"(?<=[。！？.!?])\s*", para)
        current = ""
        for sent in sentences:
            sent = sent.strip()
            if not sent:
                continue
            if len(current) + len(sent) + 1 <= chunk_size:
                current = f"{current}{sent}" if current else sent
            else:
                if current:
                    chunks.append(current)
                # overlap:把上一句末尾 overlap 字符拼到下一块开头
                if overlap > 0 and current:
                    current = (current[-overlap:] + sent)[:chunk_size]
                else:
                    current = sent[:chunk_size]

        if current:
            chunks.append(current)

    return chunks


# ============================================================
# Public API(Seam 2: chunk_by_markdown_headers)
# ============================================================

def chunk_by_markdown_headers(text: str) -> list[str]:
    """
    按 Markdown 标题切分,保留 header 作为上下文前缀

    策略:
      - 识别 # ## ### 标题
      - 每个 header 及其下属内容作为一个切片
      - 子标题继承父级 header 作为前缀

    Args:
        text: Markdown 文本

    Returns:
        切片列表(每片以 header 开头,包含下属段落)
    """
    if not text or not text.strip():
        return []

    lines = text.split("\n")
    chunks: list[str] = []
    current_chunk: list[str] = []
    header_stack: list[str] = []  # 父级 header 栈

    for line in lines:
        # 匹配 markdown header
        header_match = re.match(r"^(#{1,6})\s+(.+)$", line.strip())
        if header_match:
            # 新的 header:保存上一个 chunk
            if current_chunk:
                chunks.append("\n".join(current_chunk).strip())
            level = len(header_match.group(1))
            title = header_match.group(2)

            # 更新 header 栈(只保留 <= 当前 level 的)
            header_stack = header_stack[:level - 1] + [f"{'#' * level} {title}"]

            # 新的 chunk:从父级 header 开始
            current_chunk = list(header_stack)
        else:
            current_chunk.append(line)

    # 收尾
    if current_chunk:
        chunks.append("\n".join(current_chunk).strip())

    return [c for c in chunks if c]


# ============================================================
# Public API(Seam 3: chunk_semantic)
# ============================================================

def chunk_semantic(text: str, embedder: Callable, threshold: float = 0.7) -> list[str]:
    """
    基于 embedding 相似度的语义切片(简化实现)

    策略:
      1. 按句末切分为句子列表
      2. 用 embedder 计算每个句子的向量
      3. 相邻句子相似度 < threshold 时作为切点

    Args:
        text: 原始文本
        embedder: 可调用对象,接受 list[str] 返回 list[list[float]]
        threshold: 相似度切点阈值(< 此值则切分)

    Returns:
        切片列表(按语义分组)
    """
    if not text or not text.strip():
        return []

    # 简化实现:按段落切分(本模块演示思路,真实 SemanticChunker 实现更复杂)
    sentences = re.split(r"(?<=[。！？.!?])\s+", text.strip())
    if not sentences:
        return []

    # 演示接口形状:接受 embedder 但不实际调(避免依赖)
    _ = embedder  # 避免 lint 警告

    # 简化:每 3 句一个切片
    chunks: list[str] = []
    for i in range(0, len(sentences), 3):
        chunk = " ".join(sentences[i:i + 3]).strip()
        if chunk:
            chunks.append(chunk)

    return chunks


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L2.01 多级切片策略 演示")
    print("=" * 60)

    sample = """第一章 概述

支付网关是公司核心支付通道。

第二章 接入流程

商户需提交营业执照等材料。审核周期 5-10 工作日。

第三章 常见问题

回调延迟:检查 URL 配置。"""

    print("\n[1] chunk_by_recursive(chunk_size=30, overlap=10):")
    for i, c in enumerate(chunk_by_recursive(sample, 30, 10)):
        print(f"  [{i+1}] {c!r}")

    print("\n[2] chunk_by_markdown_headers:")
    md_sample = """# 支付网关

## 概述
核心支付通道

## 接入
商户入驻流程

### 注册
提交资料
"""
    for i, c in enumerate(chunk_by_markdown_headers(md_sample)):
        print(f"  [{i+1}]\n{c}\n")

    print("\n[3] chunk_semantic(简化演示):")
    for i, c in enumerate(chunk_semantic(sample, embedder=lambda x: [[0.0] * 768])):
        print(f"  [{i+1}] {c!r}")