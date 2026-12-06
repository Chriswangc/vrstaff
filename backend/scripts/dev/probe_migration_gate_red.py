"""⭐ 自证红探针：切片 1 停用闸门守卫（tests/test_slice1_migration_gate.py）。

纪律：**每条新守卫必须证明自己能红** —— 对产品行为做一处变异，
守卫必须变红，并记录红因。变异只在探针运行期间存在，结束即还原。

用法：
    python scripts/dev/probe_migration_gate_red.py

⚠️ 必须与全量测试**串行**跑（并发会改写产品文件，让全量出现假红）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
GUARD = "tests/test_slice1_migration_gate.py"

#: (变异名, 相对路径, 原片段, 替换片段, 期望变红的用例数下界)
MUTATIONS = [
    (
        "M1 路径闸门摘掉（tasks router 不再带 SliceDisabledRoute）",
        "app/api/tasks.py",
        'router = APIRouter(prefix="/api", tags=["tasks"], route_class=SliceDisabledRoute)',
        'router = APIRouter(prefix="/api", tags=["tasks"])',
        5,
    ),
    (
        "M2 身份闸门摘掉（chat router 不再带 SliceChatIdentityRoute）",
        "app/api/chat.py",
        """router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
    route_class=SliceChatIdentityRoute,
)""",
        'router = APIRouter(prefix="/api/chat", tags=["chat"])',
        1,
    ),
    (
        "M3 载荷改成嵌套（前端要多剥一层 detail）",
        "app/api/migration.py",
        'return {"error": "migrating", "slice": SLICE, "restore_in": restore_in}',
        'return {"detail": {"error": "migrating", "slice": SLICE, "restore_in": restore_in}}',
        8,
    ),
    (
        "M4 停用清单少一条（/api/approvals 漏网）",
        "app/api/migration.py",
        '    ("/api/approvals", "slice-3"),\n',
        "",
        3,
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
    """从 pytest 摘要里取「失败条数」（`13 failed, 9 passed` ⇒ 13）。"""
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
        mutated = text.replace(old, new, 1).encode("utf-8")
        path.write_bytes(mutated)
        try:
            code, out = _run_guard()
        finally:
            path.write_bytes(original)  # ⚠️ 必须还原，否则产品代码被留在变异态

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
                f"[{name}] ❌ 只红了 {n_red} 条（期望 ≥ {min_red} 条）—— "
                f"守卫可能只挡住一个点，覆盖面不足"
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
