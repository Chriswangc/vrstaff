"""⭐ 自证红探针：内核检索结果回填守卫（桶 C · 切片 1 改写）。

纪律：**每条移植的守卫必须证明自己能红** —— 对产品行为做一处变异，
守卫必须变红，并记录红因。变异只在探针运行期间存在，结束即还原。

被证红的守卫：
  · tests/agents/test_employee_retrieval_results_guard.py
    （app/agent/kernel/graph.py::tools_node 必须回填 retrieval_results）

变异点：tools 节点里"工具产物 → state"的翻译那两行 ——
检索结果不回填 ⇒ 引用溯源/来源面板在这一条路径上整体失效，
而症状与"检索全空"完全同形（分不出来）。

用法：
    python scripts/dev/probe_kernel_retrieval_results_red.py

⚠️ 必须与全量测试**串行**跑（并发会改写产品文件，让全量出现假红）。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
GUARD = "tests/agents/test_employee_retrieval_results_guard.py"


def _write_bytes(path: Path, data: bytes, attempts: int = 5) -> None:
    """写文件（带重试）。

    ⚠️ Windows 上偶发 `OSError: [Errno 22]`（别的进程刚读完该文件时的瞬时冲突）⇒
       重试几次；**写不进去就抛**，绝不把产品文件留在变异态。
    """
    last: OSError | None = None
    for _ in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:
            last = exc
            time.sleep(0.3)
    raise RuntimeError(f"写 {path} 失败: {last}")

#: (变异名, 相对路径, 原片段, 替换片段, 期望变红的用例数下界)
MUTATIONS = [
    (
        "M1 检索结果不回填（引用溯源与来源面板整体失效）",
        "app/agent/kernel/graph.py",
        """    ctx_last = getattr(ctx, "last_search", None)
    if ctx_last:
        result["retrieval_results"] = ctx_last""",
        '    ctx_last = getattr(ctx, "last_search", None)',
        3,
    ),
    (
        "M2 回填成空结果（'没跑'与'跑了是 0'变得不可区分）",
        "app/agent/kernel/graph.py",
        '        result["retrieval_results"] = ctx_last',
        '        result["retrieval_results"] = {}',
        2,
    ),
]


def _run_guard() -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            GUARD,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, proc.stdout + proc.stderr


def _failed_count(out: str) -> int:
    for line in reversed(out.splitlines()):
        line = line.strip()
        if " failed" not in line:
            continue
        head = line.split(" failed")[0].strip()
        try:
            return int(head)
        except ValueError:
            continue
    return 0


def main() -> int:
    failures = []
    for name, rel, old, new, min_red in MUTATIONS:
        path = BACKEND / rel
        original = path.read_bytes()
        text = original.decode("utf-8")
        if old not in text:
            failures.append(f"[{name}] ❌ 变异锚点没命中（产品文件已变？）: {rel}")
            print(failures[-1])
            continue
        _write_bytes(path, text.replace(old, new, 1).encode("utf-8"))
        try:
            code, out = _run_guard()
        finally:
            _write_bytes(path, original)  # ⚠️ 必须还原
            assert path.read_bytes() == original, f"{rel} 还原失败 —— 产品文件被留在变异态"

        red = code != 0
        n_red = _failed_count(out)
        tail = [ln for ln in out.splitlines() if " failed" in ln or " passed" in ln]
        summary = tail[-1] if tail else (out.strip().splitlines() or ["?"])[-1]
        status = "✅" if red else "❌"
        print(f"{status} [{name}] → 退出码 {code} | {summary}")
        if not red:
            failures.append(f"[{name}] ❌ 守卫**没有变红** —— 这条守卫守不住东西")
        elif n_red < min_red:
            failures.append(
                f"[{name}] ❌ 只红了 {n_red} 条（期望 ≥ {min_red} 条）—— 覆盖面不足"
            )
        else:
            print(f"    红因：{summary}（红了 {n_red} 条 ≥ 期望 {min_red} 条）")

    print()
    if failures:
        for f in failures:
            print(f)
        return 1
    print(f"全部 {len(MUTATIONS)} 个变异都被守卫打红 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
