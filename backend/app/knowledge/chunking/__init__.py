"""
================================================================
模块名: app/knowledge/chunking/__init__.py
作用: 分块子系统的公开入口（契约 + 注册表）
================================================================
设计思路:
  只导出**契约与注册表**, 不导出具体策略类 —— 业务侧一律经
  get_strategy() 拿实例, 禁止直接 import 某个策略类。
  理由: 绕过注册表就绕过了启动期校验, 而校验是"策略违反契约时
  启动即失败"的唯一保障（见 registry 模块 docstring 设计思路 1）。

公开 seam:
  - Chunk / ChunkStrategy / 分隔符与单位常量（写新策略时用）
  - get_strategy() / available_strategies() / reset_cache()
  - validate_strategy()（给自定义策略做自检）

运行方式:
  python -m app.knowledge.chunking.registry
================================================================
"""

from app.knowledge.chunking.base import (
    DEFAULT_BOUNDARY_RATIO,
    PARAGRAPH_SEPARATORS,
    SENTENCE_SEPARATORS,
    UNIT_CHAR,
    UNIT_TOKEN,
    VALID_UNITS,
    Chunk,
    ChunkStrategy,
)
from app.knowledge.chunking.registry import (
    available_strategies,
    get_strategy,
    reset_cache,
    validate_strategy,
)

__all__ = [
    "Chunk",
    "ChunkStrategy",
    "UNIT_CHAR",
    "UNIT_TOKEN",
    "VALID_UNITS",
    "PARAGRAPH_SEPARATORS",
    "SENTENCE_SEPARATORS",
    "DEFAULT_BOUNDARY_RATIO",
    "get_strategy",
    "available_strategies",
    "reset_cache",
    "validate_strategy",
]
