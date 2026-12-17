"""
================================================================
模块名: chunker.py
作用: 文本分块 — 向后兼容入口（实现已迁至 app/knowledge/chunking/）
================================================================
设计思路:
  1. 为什么要留这个文件?
     分块的**实现**已经迁到 app/knowledge/chunking/strategies/（可插拔 + 有契约 + 有测试）,
     但本模块仍被外部与既有测试按 `chunk_text(text, size, overlap)` 调用。
     留一层薄壳而不是直接删, 是为了让"重命名/搬家"不会变成一次破坏性变更。

  2. ⚠️ 新代码**不要**再用本模块: 一律用
     `from app.knowledge.chunking.registry import get_strategy`
     原因: 直接调 chunk_text 会绕过注册表的启动期契约校验
     (违反契约时应该在启动时失败, 而不是等第一份文档导入时静默损坏全库)。

  3. 本壳**逐字保持**原签名与返回值语义(list[str]) —— 21 条行为锚点测试
     (tests/test_chunker.py) 同时也是这次搬家"行为未变"的证据。

  4. 分块为什么重要(背景):
     → 向量模型有最大输入长度(bge-m3 为 8192 token), 长文档必须切分
     → 块太大 → 向量语义被稀释; 块太小 → 上下文不足
     → 500 字/块对中文知识文档是较好的平衡点
     → overlap=100: 硬切断会把「错误码 + 解决方法」这类必须成对出现的
       信息切成两半, 重叠保证它们在相邻块中都完整
================================================================
"""

from app.knowledge.chunking.base import DEFAULT_BOUNDARY_RATIO
from app.knowledge.chunking.strategies.sliding_window import SlidingWindowStrategy
from app.config import settings

# 兼容导出: 重构前写死在模块常量里的两个参数
CHUNK_SIZE = settings.CHUNK_SIZE
CHUNK_OVERLAP = settings.CHUNK_OVERLAP


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
    boundary_ratio: float = DEFAULT_BOUNDARY_RATIO,
) -> list[str]:
    """将长文本切分为带重叠的分块（向后兼容入口）

    新代码请用 `get_strategy().split(text)`。

    参数:
        text: 原始文本
        chunk_size: 每块目标字数
        overlap: 相邻块重叠字数（必须小于 chunk_size）
        boundary_ratio: 边界搜索下界（默认 0.7）

    返回:
        list[str] — 纯文本分块（已去空白），空输入返回 []
    """
    strategy = SlidingWindowStrategy(
        chunk_size=chunk_size, overlap=overlap, boundary_ratio=boundary_ratio,
    )
    return [c.text for c in strategy.split(text)]
