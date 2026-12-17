"""
================================================================
模块名: app/knowledge/chunking/strategies/sliding_window.py
作用: 滑动窗口 + 段落边界优先（现有 chunk_text 行为的逐字搬迁）
================================================================
设计思路:
  1. 这是**默认策略**, 行为与重构前的 ingestion/chunker.py 完全一致 ——
     换策略是一次纯粹的重构, 不改变任何分块产物。行为锚点见
     tests/test_chunker.py（21 条, 覆盖边界优先级/overlap/0.7 下界/空白输入）。
  2. 参数从 config 读而非模块常量: 原来写死在 chunker.py 里的
     CHUNK_SIZE/CHUNK_OVERLAP 无法按部署调整, 换块大小必须改代码。
  3. ⭐ 边界优先级"压过距离": 即使 \n 比 \n\n 更靠近窗口末端, 仍优先切在
     \n\n 上。段落是完整语义单元, 半句话比跨段落更伤。这一条是本策略的核心,
     很容易在"顺手优化"时被改掉 —— 所以有专门的测试守着。

LangChain/LangGraph 抽象映射:
  - 对应 LangChain 的 RecursiveCharacterTextSplitter 家族中"按固定窗口
    + 边界吸附"的那一支, 但保留中文标点分隔符表（LangChain 默认不含中文句读）
================================================================
"""

from app.knowledge.chunking.base import (
    DEFAULT_BOUNDARY_RATIO,
    PARAGRAPH_SEPARATORS,
    SENTENCE_SEPARATORS,
    Chunk,
)
from app.config import settings


def _boundary_separators() -> tuple[tuple[str, ...], str]:
    """从 config 读分隔符, 缺省回落到 base 的默认表。

    配置约定: 末位元素是**句读字符集**(多字符字符串), 其余按优先级排列。
    默认值 ["\\n\\n", "\\n", "。；;.!？?"] → 段落 ("\\n\\n", "\\n") + 句读 "。；;.!？?"。

    ⚠️ 允许配置覆盖, 但**不允许配成空**: 空分隔符表会让所有块退化为硬切,
    语义边界完全消失, 而检索结果看上去"只是没那么准", 不会报错。
    """
    configured = [
        s for s in (getattr(settings, "CHUNK_BOUNDARY_SEPARATORS", None) or [])
        if s
    ]
    if not configured:
        return PARAGRAPH_SEPARATORS, SENTENCE_SEPARATORS
    if len(configured[-1]) == 1:
        # 末位是单字符(如只配了 ["\\n\\n"]), 视为段落分隔符, 句读用默认表
        return tuple(configured), SENTENCE_SEPARATORS
    return tuple(configured[:-1]), configured[-1]


class SlidingWindowStrategy:
    """滑动窗口 + 段落边界优先（默认策略）"""

    name = "sliding_window"

    def __init__(
        self,
        chunk_size: int | None = None,
        overlap: int | None = None,
        boundary_ratio: float | None = None,
    ):
        self.chunk_size = (
            chunk_size if chunk_size is not None else settings.CHUNK_SIZE
        )
        self.overlap = overlap if overlap is not None else settings.CHUNK_OVERLAP
        self.boundary_ratio = (
            boundary_ratio
            if boundary_ratio is not None
            else getattr(settings, "CHUNK_BOUNDARY_RATIO", DEFAULT_BOUNDARY_RATIO)
        )
        if self.overlap >= self.chunk_size:
            raise ValueError(
                f"overlap({self.overlap}) 必须小于 chunk_size({self.chunk_size})"
            )

    def split(self, text: str) -> list[Chunk]:
        chunk_size = self.chunk_size
        overlap = self.overlap

        text = (text or "").strip()
        if not text:
            return []
        if len(text) <= chunk_size:
            return [Chunk(text=text, index=0)]

        paragraph_seps, sentence_chars = _boundary_separators()
        chunks: list[Chunk] = []
        start = 0

        while start < len(text):
            end = start + chunk_size

            if end >= len(text):
                piece = text[start:]
                if piece.strip():
                    chunks.append(Chunk(text=piece.strip(), index=len(chunks)))
                break

            boundary = self._find_boundary(text, start, end, paragraph_seps,
                                           sentence_chars)
            piece = text[start:boundary]
            if piece.strip():
                chunks.append(Chunk(text=piece.strip(), index=len(chunks)))

            # ⚠️ start + 1 是死循环保险丝: 若 boundary 紧贴 start,
            #    boundary - overlap 会让起点不前进, while 永不退出。
            start = max(boundary - overlap, start + 1)

        return chunks

    def _find_boundary(
        self,
        text: str,
        start: int,
        end: int,
        paragraph_seps: tuple[str, ...],
        sentence_chars: str,
    ) -> int:
        """在 [窗口 70% 处, end] 内按优先级找断点, 找不到就硬切 end。

        ⚠️ 从 end **向前**扫, 所以返回的是窗口内最靠右的该优先级分隔符;
           但跨优先级时仍是"高优先级优先"（见模块 docstring 设计思路 3）。
        """
        window_start = start + int((end - start) * self.boundary_ratio)

        # 1) 段落分隔（\n\n 优先级最高）
        #    ⚠️ 返回 **i** 而不是 i + len(sep) - 1: 这是重构前的既有行为,
        #    切点落在第二个分隔符字符之前, 块以第一个分隔符结尾。
        #    改动会让所有已入库文档的分块产物与新导入的不一致。
        for sep in paragraph_seps:
            if not sep:
                continue
            for i in range(end, window_start, -1):
                if text[i - 1:i - 1 + len(sep)] == sep:
                    return i

        # 2) 换行
        for i in range(end, window_start, -1):
            if text[i - 1] == "\n":
                return i

        # 3) 句读
        for i in range(end, window_start, -1):
            if text[i - 1] in sentence_chars:
                return i

        return end
