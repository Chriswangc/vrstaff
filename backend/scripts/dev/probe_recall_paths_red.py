"""
================================================================
探针: 自证「召回路径范围策略」守卫**能红**(不是永远绿的摆设)
================================================================

用法:
    cd backend && python scripts/dev/probe_recall_paths_red.py

它做什么:
  1. 把 `app/agent/kernel/knowledge.py::_recall_bm25` 的 `permitted_set`
     改名为 `allowed`（= 这一路召回不再引用权限集合 ⇒ 模拟
     "某条召回路径忘掉权限过滤 / 把 scope 参数改坏"）；
  2. 跑 `tests/test_recall_scope_policy.py::TestRecallScopePolicy::
     test_every_recall_path_reads_the_scope` ⇒ 必须**红**;
  3. 还原文件, 再跑一次 ⇒ 必须**绿**。

⚠️ 为什么值得单独写这个探针:
    "守卫写着"不等于"守卫能红"。如果召回路径的 scope 检查
    因为某次重构而变成恒真, 它会一直绿着 —— 而下一次有人加一条不受
    权限约束的召回路, 没有任何东西会拦他。

⚠️ 落点迁移(2026-12-06): 旧 `app/knowledge/retrieval/graph_rag.py::RECALL_PATHS`
   已随 S4 退役（活召回路径 = `app/agent/kernel/knowledge.py` 的
   `_recall_vector` / `_recall_bm25`）；守卫也改成 AST 判据
   「两个召回函数都必须引用 `permitted_set`」。

⚠️ 还原用的是 `read_bytes` / `write_bytes`（不是 write_text）:
    Windows 上 `write_text` 会把换行符改掉, 污染整个文件。
================================================================
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TARGET = BACKEND_ROOT / "app" / "agent" / "kernel" / "knowledge.py"

#: (原文, 替换) —— 两处一起改，保证语法合法且语义自洽。
EDITS: tuple[tuple[bytes, bytes], ...] = (
    (
        b"def _recall_bm25(\n    question: str, permitted_set: set[str] | None\n)"
        b" -> tuple[list[dict], bool]:",
        b"def _recall_bm25(\n    question: str, allowed: set[str] | None\n)"
        b" -> tuple[list[dict], bool]:",
    ),
    (
        b"        if not _permitted(owner, permitted_set):\n"
        b"            continue\n"
        b"        out.append({\n"
        b'            "id": chunk_id,',
        b"        if not _permitted(owner, allowed):\n"
        b"            continue\n"
        b"        out.append({\n"
        b'            "id": chunk_id,',
    ),
)

TEST_ID = (
    "tests/test_recall_scope_policy.py::TestRecallScopePolicy::"
    "test_every_recall_path_reads_the_scope"
)


def _run_test() -> int:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", TEST_ID, "-q", "--no-header",
         "-p", "no:cacheprovider"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode


def main() -> int:
    original_bytes = TARGET.read_bytes()
    mutated_bytes = original_bytes
    for old, new in EDITS:
        if old not in mutated_bytes:
            print(f"[probe] 锚点没命中 {old[:60]!r} —— 探针本身过期了, 请更新")
            return 2
        mutated_bytes = mutated_bytes.replace(old, new, 1)

    print("[probe] ① 注入变异: _recall_bm25 不再引用 permitted_set")
    TARGET.write_bytes(mutated_bytes)

    try:
        red_code = _run_test()
    finally:
        TARGET.write_bytes(original_bytes)
        print("[probe] 已还原 app/agent/kernel/knowledge.py")

    print("[probe] ② 变异态下跑守卫: 退出码 =", red_code)
    if red_code == 0:
        print("[probe] ✗ 守卫**没有变红** —— 它是摆设, 不算数")
        return 1
    print("[probe] ✓ 守卫如期变红 ⇒ 它真的在守这条不变量")

    green_code = _run_test()
    print("[probe] ③ 还原后跑守卫: 退出码 =", green_code)
    if green_code != 0:
        print("[probe] ✗ 还原后仍然红 ⇒ 还原失败或守卫本身有问题")
        return 1

    print("[probe] ✓ 结论: 该守卫「能红也能绿」—— 不是永远绿的摆设")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
