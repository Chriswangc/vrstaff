"""
================================================================
模块名: app/knowledge/chunking/strategies/recursive.py
作用: 递归字符切分 —— 先按段落, 段落过长再按句末（教学版提升为生产策略）
================================================================
设计思路:
  1. 什么时候比 sliding_window 好?
     文档段落**长度极不均匀**时: 滑动窗口会为了凑够窗口长度而跨过若干个
     短段落的边界, 把不相关的两个话题塞进同一块; 递归切分保证"一块 = 一个
     完整段落或一段连续句子", 语义纯度更高。
     反过来, 段落很长且内部没有句读(如日志、代码块)时, 递归切分会退化成
     硬切, 此时滑动窗口的连续性更好。两者互补, 所以做成可切换策略。

  2. 为什么不直接用 LangChain 的 RecursiveCharacterTextSplitter?
     它的默认分隔符表**不含中文句读**(。！？；), 中文知识文档会在
     句子中间被切开。这是"格式/语言耦合 ≠ 领域耦合", 自己实现一个
     40 行的版本比配置 LangChain 的 separator 更可控, 也不引入新依赖。

  3. ⚠️ overlap 的实现是"把上一块末尾 overlap 个字符拼到下一块开头",
     与滑动窗口的"滑动起点"语义不同。两者产出的重叠内容相同, 但块的
     边界位置不同 —— 换策略会改变已入库文档的分块产物形态。

LangChain/LangGraph 抽象映射:
  - 对应 LangChain RecursiveCharacterTextSplitter 的简化版:
    同样是"按优先级递归尝试分隔符", 但我们只保留 段落/句读 两级
    (原文实现里的 英文句末 单列一级, 中英标点已合并到同一张表)
================================================================
"""

import re

from app.knowledge.chunking.base import Chunk
from app.config import settings

# 段落分隔: 一个或多个空行
_PARAGRAPH_SPLIT = re.compile(r"\n\n+")
# 句末分隔: 中英文句读 + 其后空白（零宽切分，保留分隔符本身）
_SENTENCE_SPLIT = re.compile(r"(?<=[。；;.!？?])\s*")


class RecursiveChunkStrategy:
    """递归切分：段落 → 句末 → 硬切"""

    name = "recursive"

    def __init__(
        self,
        chunk_size: int | None = None,
        overlap: int | None = None,
    ):
        self.chunk_size = (
            chunk_size if chunk_size is not None else settings.CHUNK_SIZE
        )
        self.overlap = overlap if overlap is not None else settings.CHUNK_OVERLAP
        if self.overlap >= self.chunk_size:
            raise ValueError(
                f"overlap({self.overlap}) 必须小于 chunk_size({self.chunk_size})"
            )

    def split(self, text: str) -> list[Chunk]:
        text = (text or "").strip()
        if not text:
            return []

        chunk_size, overlap = self.chunk_size, self.overlap
        # ⚠️ list[str] 而非 list[Chunk]: 全程装的是 str(段落/累计块),
        #   返回前才包 Chunk —— 标注成 Chunk 会让 c.strip() 报 attr-defined
        chunks: list[str] = []

        for para in _PARAGRAPH_SPLIT.split(text):
            para = para.strip()
            if not para:
                continue
            if len(para) <= chunk_size:
                chunks.append(para)
                continue

            current = ""
            for sent in _SENTENCE_SPLIT.split(para):
                sent = sent.strip()
                if not sent:
                    continue
                if len(current) + len(sent) + 1 <= chunk_size:
                    current = f"{current}{sent}" if current else sent
                    continue

                if current:
                    chunks.append(current)
                if overlap > 0 and current:
                    # 上一块末尾 overlap 个字符带到下一块开头（保语义连续）
                    current = (current[-overlap:] + sent)[:chunk_size]
                else:
                    current = sent[:chunk_size]

            if current:
                chunks.append(current)

        # ⚠️ 契约: 统一 strip + 连续 index, 且不允许空块
        return [
            Chunk(text=c.strip(), index=i)
            for i, c in enumerate(chunks)
            if c.strip()
        ]
