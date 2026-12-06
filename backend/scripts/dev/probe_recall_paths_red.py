"""
================================================================
探针: 自证「召回路径范围策略」守卫**能红**(不是永远绿的摆设)
================================================================

用法:
    cd backend && python scripts/dev/probe_recall_paths_red.py

它做什么:
  1. 把 `app/retrieval/graph_rag.py` 的 `RECALL_PATHS` 临时改成**多一条
     没登记策略的路径**(模拟"新增第 4 路时忘了登记范围策略");
  2. 跑 `tests/test_recall_scope_policy.py::TestRecallScopePolicy::
     test_every_recall_path_declares_a_scope_policy` ⇒ 必须**红**;
  3. 还原文件, 再跑一次 ⇒ 必须**绿**。

⚠️ 为什么值得单独写这个探针:
    "守卫写着"不等于"守卫能红"。如果策略表与路径名单的一致性检查
    因为某次重构而变成恒真, 它会一直绿着 —— 而下一次有人加一条不受
    权限约束的召回路, 没有任何东西会拦他。

⚠️ 还原用的是 `read_bytes` / `write_bytes`（不是 write_text）:
    Windows 上 `write_text` 会把换行符改掉, 污染整个文件。
================================================================
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TARGET = BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py"
ORIGINAL = b'RECALL_PATHS = ("vector", "bm25", "graph")'
MUTATED = b'RECALL_PATHS = ("vector", "bm25", "graph", "weknora")'
TEST_ID = (
    "tests/test_recall_scope_policy.py::TestRecallScopePolicy::"
    "test_every_recall_path_declares_a_scope_policy"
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
    if ORIGINAL not in original_bytes:
        print("[probe] 找不到 RECALL_PATHS 那一行 —— 探针本身过期了, 请更新")
        return 2

    print("[probe] ① 注入变异: RECALL_PATHS 多一条未登记策略的路径")
    TARGET.write_bytes(original_bytes.replace(ORIGINAL, MUTATED, 1))

    try:
        red_code = _run_test()
    finally:
        TARGET.write_bytes(original_bytes)
        print("[probe] 已还原 app/retrieval/graph_rag.py")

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
