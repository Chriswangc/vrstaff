"""
================================================================
测试: api/chat.py — 函数级 import logging 结构哨兵
================================================================
事故背景 (2026-10-01 实测):
  _stream_response 的 except 块里写了函数级 `import logging`,
  使 `logging` 在**整个函数**内成为局部名 → 函数前段权限降级分支的
  `logging.getLogger(__name__).error(...)` 抛 UnboundLocalError ——
  错误处理路径自身崩溃, 权限层故障在日志里彻底隐形。

不变量:
  chat.py 模块级已有 `import logging`(第 25 行), 任何函数内不得再写
  函数级 `import logging`。Python 语义: 函数体内出现 import 名字,
  该名字即成为局部变量, 全函数作用域生效 —— 前段引用必然 UnboundLocalError。

形式: AST 结构哨兵(同 test_document_projection.py 先例),
  不需要起服务、不需要 mock LLM, 纯静态判定。
================================================================
"""

import ast
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

CHAT_PATH = Path(__file__).resolve().parents[1] / "app" / "modules" / "chat" / "router.py"


def _find_functions(tree: ast.AST) -> dict:
    """收集模块内全部函数定义 (含 async), 键为函数名"""
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _local_logging_imports(fn: ast.AST) -> list:
    """找出函数体内的函数级 `import logging` / `from logging import ...`"""
    hits = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Import):
            if any(alias.name == "logging" for alias in node.names):
                hits.append(node)
        elif isinstance(node, ast.ImportFrom):
            if node.module == "logging":
                hits.append(node)
    return hits


def test_chat_module_has_module_level_logging():
    """前提哨兵: 模块级 import logging 必须存在 (否则本文件的不变量失去意义)"""
    tree = ast.parse(CHAT_PATH.read_text(encoding="utf-8"))
    module_level = [
        node
        for node in tree.body
        if isinstance(node, ast.Import)
        and any(alias.name == "logging" for alias in node.names)
    ]
    assert module_level, "chat.py 模块级必须 import logging (函数内禁止再导入)"


def test_no_function_level_logging_import_anywhere():
    """chat.py 任何函数体内都不得出现函数级 import logging (UnboundLocalError 陷阱)"""
    tree = ast.parse(CHAT_PATH.read_text(encoding="utf-8"))
    offenders = {
        name: len(_local_logging_imports(fn))
        for name, fn in _find_functions(tree).items()
        if _local_logging_imports(fn)
    }
    assert not offenders, (
        f"以下函数体内存在函数级 import logging: {offenders}。"
        "Python 会把 logging 变成该函数的局部名, 函数前段引用即抛 "
        "UnboundLocalError —— 错误处理路径自身崩溃。请删除函数内导入, "
        "统一使用模块级 logging。"
    )


def test_stream_response_exists():
    """_stream_response 是本文件的守护对象, 必须存在 (防止函数改名后哨兵空转)"""
    tree = ast.parse(CHAT_PATH.read_text(encoding="utf-8"))
    assert "_stream_response" in _find_functions(tree), (
        "chat.py 中找不到 _stream_response —— 若已改名, 请同步更新本哨兵"
    )
