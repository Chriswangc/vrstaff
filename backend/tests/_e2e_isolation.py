"""
================================================================
tests/_e2e_isolation.py — E2E 隔离实现的**权威位置**（单一真相源）
================================================================
为什么要有这个模块
------------------
切片 2 的「接入验收守卫」要求 E2E 里**同时起两个后端进程**：

  · 进程 A：默认包（`packs/it_support`）—— 现有 e2e 全套用它；
  · 进程 B：**临时目录里生成的 HR 包** —— 接入验收守卫用它。

⇒ 「算路径 / 造 env / 起进程 / 等就绪」的实现必须**只写一份**，
  否则两份迟早漂，而「第二个进程其实写进了生产库」这种事故
  **没有任何守卫会拦**（本目录已经踩过两次同类坑）。

⭐ 于是实现搬到了 `tests_e2e/_isolated_server.py`，两个进程共用同一份。

⚠️⚠️ 但这带来一个**副作用**：一批守卫原来扫的是 `tests_e2e/conftest.py`
  （AST 扫 env 字典的键、扫就绪判据、扫模型目录解析）⇒ 实现搬走后，
  它们会**扫不到任何东西**（守卫变瞎，而且**照样是绿的**）。

  ⇒ 这里给出**权威路径**，守卫一律从这里取
  （别在每个守卫里各写一份路径 —— 那是另一种漂移）。

被谁用：
  · `tests/test_e2e_path_isolation_guard.py`（隔离路径/数据根/派生路径）
  · `tests/test_health_semantics_guard.py`（就绪等待要接受 503）
  · `tests/test_model_local_load_guard.py`（E2E 不许加载重排模型）
  · `tests/test_model_preload_gate_guard.py`（E2E 要放行按需加载）
  · `tests/test_pack_import_wiring_guard.py`（E2E 要开词法路）
  · `scripts/dev/verify_e2e_catches_regressions.py`（变异锚点跟着搬）
================================================================
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
E2E_DIR = BACKEND_ROOT / "tests_e2e"

#: ⭐ E2E 隔离实现的**唯一定义处**（算路径 / 造 env / 起进程 / 等就绪）。
ISOLATION_SOURCE = E2E_DIR / "_isolated_server.py"

#: 默认包那个进程的 conftest（**消费方**：它调用上面的实现）。
CONFTEST = E2E_DIR / "conftest.py"


def source_text(path: Path = ISOLATION_SOURCE) -> str:
    """文件正文（守卫里的字符串扫描都走这里）。"""
    return path.read_text(encoding="utf-8")


def parsed(path: Path = ISOLATION_SOURCE) -> ast.Module:
    """文件 AST（守卫里的结构扫描都走这里）。"""
    return ast.parse(source_text(path), filename=str(path))


def env_dict_keys(path: Path = ISOLATION_SOURCE) -> set[str]:
    """文件里所有**字典字面量**的字符串键（AST 口径，不扫注释）。"""
    keys: set[str] = set()
    for node in ast.walk(parsed(path)):
        if not isinstance(node, ast.Dict):
            continue
        for key in node.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys.add(key.value)
    return keys


def env_dict_values(name: str, path: Path = ISOLATION_SOURCE) -> list[ast.expr]:
    """env 字典里某个键的**值表达式**（可能多处 ⇒ 全部返回）。"""
    out: list[ast.expr] = []
    for node in ast.walk(parsed(path)):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=False):
            if isinstance(key, ast.Constant) and key.value == name:
                out.append(value)
    return out


def paths_key_of(expr: ast.expr, tree: ast.Module) -> str | None:
    """这个表达式最终是不是 `paths["<key>"]`？是就返回那个 key。

    ⭐ 为什么要**追一层变量**：conftest 里命名空间暴露的是 `str(bm25_index)`，
      而 `bm25_index = paths["bm25_index_path"]` ⇒ 只有追进去才知道
      它和 env 注入的那条**是不是同一个 key**（这正是"单一真相源"要守的）。
    """
    if (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.value, ast.Name)
        and expr.value.id == "paths"
        and isinstance(expr.slice, ast.Constant)
    ):
        return str(expr.slice.value)
    if isinstance(expr, ast.Name):
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == expr.id:
                    return paths_key_of(node.value, tree)
    return None
