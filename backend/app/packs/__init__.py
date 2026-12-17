"""
================================================================
模块名: app/packs/__init__.py
作用: 领域包子系统的公开入口
================================================================
设计思路:
  1. 只导出**消费者真正需要的**东西：
     `load_pack` / `assert_valid_pack` / `Pack` / `PackErrors`。
     `redaction` 子模块按需 import（它会拉 re 与 models，
     但不拉任何产品模块）。

  2. ⚠️ 刻意**不**在这里做 import 期的加载：
     `load_pack` 是显式调用，不是 import 副作用 ——
     否则"import app.packs" 就会去读磁盘、包不存在就把整个进程炸了，
     而测试只想 import 类型标注。
================================================================
"""

from app.packs.loader import (
    PackLoadError,
    assert_valid_pack,
    available_packs,
    load_pack,
)
from app.packs.models import (
    AgentSpec,
    FieldError,
    KnowledgeSpec,
    McpServerDecl,
    Notice,
    Pack,
    PackErrors,
    RedactionRule,
    RedactionSpec,
    SafetySpec,
    ToolDecl,
    TransferGroup,
    TransferSpec,
)

__all__ = [
    "AgentSpec",
    "FieldError",
    "KnowledgeSpec",
    "McpServerDecl",
    "Notice",
    "Pack",
    "PackErrors",
    "PackLoadError",
    "RedactionRule",
    "RedactionSpec",
    "SafetySpec",
    "ToolDecl",
    "TransferGroup",
    "TransferSpec",
    "assert_valid_pack",
    "available_packs",
    "load_pack",
]
