"""自证红探针: 中断/恢复守卫**必须能红**。

做法: 临时把 `app/kernel/graph.py` 里的 `except GraphInterrupt: raise`
去掉（回到「中断被 `except Exception` 吞掉」的原始缺陷）⇒ 守卫必须变红。

⚠️ 变异只在**副本**上做（不碰工作区文件）⇒ 跑完即弃，不留脏状态。

用法:
    python scripts/dev/probe_kernel_interrupt_guard_red.py
退出码: 0 = 守卫有效（变异后变红）; 1 = 守卫失灵
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TARGET = BACKEND_ROOT / "app" / "kernel" / "graph.py"

#: 把「原样抛出中断」改成「吞掉它」—— 复现 2026-12-06 抓到的那个真缺陷
MUTATION = """        except GraphInterrupt:
            # ⭐⭐⭐ 中断**不是**「工具失败」—— 必须原样抛出去！"""
MUTATION_TO = """        except _NeverMatchThis:  # MUTATION: 中断被吞掉
            pass
        except GraphInterrupt:  # MUTATION
            pass
        if False:
            # MUTATION"""


def main() -> int:
    original = TARGET.read_text(encoding="utf-8")
    if MUTATION not in original:
        print("❌ 没找到变异锚点（tools_node 的 except GraphInterrupt 分支不见了）")
        return 1

    mutated = original.replace(MUTATION, MUTATION_TO, 1)
    with tempfile.TemporaryDirectory() as tmp:
        backup = Path(tmp) / "graph.py.bak"
        shutil.copy2(TARGET, backup)
        try:
            TARGET.write_bytes(mutated.encode("utf-8"))
            proc = subprocess.run(
                [
                    str(BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"),
                    "-m",
                    "pytest",
                    "tests/kernel/test_kernel_interrupt_resume.py",
                    "-q",
                    "--no-header",
                    "-p",
                    "no:cacheprovider",
                ],
                cwd=str(BACKEND_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        finally:
            shutil.copy2(backup, TARGET)

    out = proc.stdout or ""
    print(out[-2500:])
    if proc.returncode != 0 and "failed" in out:
        print(f"\n✅ 守卫有效: 吞掉中断后守卫变红（退出码 {proc.returncode}）")
        return 0
    print(f"\n❌ 守卫失灵: 吞掉中断后守卫仍然绿（退出码 {proc.returncode}）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
