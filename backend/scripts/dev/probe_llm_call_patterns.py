"""探针：扫测试集里各种 LLM 调用形态，统计分布。

用途：调 `tests/test_no_real_llm_calls_in_tests_guard.py` 的静态判据时，
先看「哪些文件以什么形态调 LLM」⇒ 判据收窄才有依据
（第一版判据就是**没有**这份依据 ⇒ 满地误报）。

用法:
    python scripts/dev/probe_llm_call_patterns.py
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = BACKEND_ROOT / "tests"

NAMES = {"chat_invoke", "get_llm", "ainvoke", "agenerate", "invoke", "generate"}

counter: Counter[str] = Counter()
by_file: dict[str, set[str]] = {}


def call_name(func: ast.AST) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


for path in sorted(TESTS_DIR.rglob("test_*.py")):
    try:
        src = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
    except Exception:
        continue
    hits: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = call_name(node.func)
        if name is None:
            continue
        if name in NAMES:
            hits.add(f"llmname:{name}")
        if "agent" in name.lower():
            kind = "construct" if name[:1].isupper() else "execute"
            hits.add(f"agent:{kind}:{name}")
    if hits:
        by_file[path.relative_to(BACKEND_ROOT).as_posix()] = hits
        for h in hits:
            counter[h] += 1

print("=== 形态分布 ===")
for k, v in counter.most_common():
    print(f"{v:4d}  {k}")

print()
print("=== 每文件命中 ===")
for f, hits in by_file.items():
    print(f"{f}")
    for h in sorted(hits):
        print(f"    {h}")
