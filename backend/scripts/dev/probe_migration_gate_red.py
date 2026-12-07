"""⭐ 自证红探针：迁移闸门守卫（tests/test_slice1_migration_gate.py）。

纪律：**每条新守卫必须证明自己能红** —— 对产品行为做一处变异，
守卫必须变红，并记录红因。变异只在探针运行期间存在，结束即还原。

⭐ **2026-12-07 切片 3：变异清单整体重写**
--------------------------------------------------
  切片 3 之前，这��探针打的是「停用闸门**还活着**吗」：
    M1 路径闸门摘掉 / M2 身份闸门摘掉 / M3 载荷嵌套 / M4 停用清单少一条。
  ⇒ 切片 3 **迁移期结束**（`DISABLED_PATHS` 清空）⇒ 那四条变异里
    前两条**不再能让守卫变红**（守卫已经不再断言「停用中的路由 503」），
    第四条更是**锚点都没了**（清单里本来就没有 `/api/approvals`）。
  ⇒ 留着它们 = 一台**永远报红**的探针（噪声）或一台**永远报绿**的探针
    （更坏：看起来验过了，其实什么都没验）。
  ⇒ 现在打的是**新的两条性质**：
    ① **清单真的是空的**（迁移期结束 ⇒ 没有东西被停用）；
    ② **已恢复的端点不许再 503**（防回退：功能好了却被误加回停用清单）。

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
        "M1 停用清单被加回一条（/api/tasks 又被停用）",
        "app/api/migration.py",
        "DISABLED_PATHS: tuple[tuple[str, str], ...] = ()",
        'DISABLED_PATHS: tuple[tuple[str, str], ...] = (("/api/tasks", "slice-3"),)',
        5,
    ),
    (
        "M2 任务身份对话重新停用（请求体闸门又生效）",
        "app/api/migration.py",
        """    if payload.get("task_id"):
        # ⭐ 切片 3 起**不再停用**：任务身份对话随任务 harness 一起恢复。
        return ""
""",
        """    if payload.get("task_id"):
        # 变异: 重新停用任务身份对话
        return "slice-3"
""",
        2,
    ),
    (
        "M3 载荷改成嵌套（前端要多剥一层 detail）",
        "app/api/migration.py",
        'return {"error": "migrating", "slice": SLICE, "restore_in": restore_in}',
        'return {"detail": {"error": "migrating", "slice": SLICE, "restore_in": restore_in}}',
        1,
    ),
    (
        "M4 切片号回退（载荷说 slice-2）",
        "app/api/migration.py",
        "SLICE = 3",
        "SLICE = 2",
        1,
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
    print(f"✅ {len(MUTATIONS)} 条迁移闸门守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
