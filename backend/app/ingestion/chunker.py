"""
================================================================
模块名: chunker.py
作用: 文本分块 — 滑动窗口 + 段落边界优先

设计思路:
  1. 为什么要分块？
     → 向量模型有最大输入长度（bge-m3 为 8192 token），长文档必须切分
     → 检索粒度：块太大 → 向量语义被稀释；块太小 → 上下文不足
     → 500 字/块对中文知识文档是较好的平衡点
  2. 为什么有重叠（overlap=100）？
     → 硬切断会把关键信息切成两半（如错误码和它的解决方法）
     → 重叠保证边界信息在相邻块中都出现，检索命中率更高
  3. 为什么优先段落边界？
     → 段落是语义完整单元，在段落处断开比硬切字符更保语义
     → 实现策略：窗口滑到目标大小时，向前找最近的段落分隔符
================================================================
"""


# 分块参数
CHUNK_SIZE = 500    # 每块目标字数
CHUNK_OVERLAP = 100 # 相邻块重叠字数


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """
    将长文本切分为带重叠的分块

    参数:
        text: 原始文本
        chunk_size: 每块目标字数
        overlap: 相邻块重叠字数（必须小于 chunk_size）

    返回:
        分块列表（每块为纯文本，已去空白）
    """
    if overlap >= chunk_size:
        raise ValueError(f"overlap({overlap}) 必须小于 chunk_size({chunk_size})")

    text = text.strip()
    if len(text) <= chunk_size:
        return [text] if text else []

    chunks = []
    start = 0

    while start < len(text):
        end = start + chunk_size

        if end >= len(text):
            # 最后一块：直接取到末尾
            piece = text[start:]
            if piece.strip():
                chunks.append(piece.strip())
            break

        # 在窗口尾部 30% 范围内找最近的段落/换行边界
        # （找不到就硬切，保证块大小不超限太多）
        boundary = _find_boundary(text, start, end)
        piece = text[start:boundary]
        if piece.strip():
            chunks.append(piece.strip())

        # 下一块起点 = 边界 - overlap（重叠回看）
        start = max(boundary - overlap, start + 1)

    return chunks


def _find_boundary(text: str, start: int, end: int) -> int:
    """
    在 [end - 30%窗口, end] 范围内找最佳断点

    优先级: 段落分隔(\n\n) > 换行(\n) > 句号/分号 > 硬切
    """
    window_start = start + int((end - start) * 0.7)

    # 优先找段落分隔
    for i in range(end, window_start, -1):
        if text[i - 1:i + 1] == "\n\n":
            return i

    # 其次找单个换行
    for i in range(end, window_start, -1):
        if text[i - 1] == "\n":
            return i

    # 再次找句号/问号/分号（中文英文都算）
    for i in range(end, window_start, -1):
        if text[i - 1] in "。；;.!？?":
            return i

    # 都找不到 → 硬切
    return end
