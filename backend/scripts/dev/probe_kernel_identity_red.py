"""⭐ 自证红探针：内核身份提示守卫（桶 C · 切片 1 改写）。

纪律：**每条移植的守卫必须证明自己能红** —— 对产品行为做一处变异，
守卫必须变红，并记录红因。变异只在探针运行期间存在，结束即还原。

被证红的守卫：
  · tests/agents/test_employee_prompt.py（app/kernel/prompt.py::render_identity）

变异点：`app/kernel/prompt.py` 的身份渲染 ——
岗位身份必须**逐字来自领域包**（名字/头衔/简介/职责），且不得退回
旧编排那段通用人设（"企业内部知识库助手"）。

用法：
    python scripts/dev/probe_kernel_identity_red.py

⚠️ 必须与全量测试**串行**跑（并发会改写产品文件，让全量出现假红）。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
GUARD = "tests/agents/test_employee_prompt.py"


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
        "M1 岗位职责不再进身份段（岗位答不出自己能干什么）",
        "app/kernel/prompt.py",
        """    if employee.duties:
        duties = "\\n".join(f"- {d}" for d in employee.duties)
        lines.append("职责：\\n" + duties)""",
        "    pass",
        1,
    ),
    (
        "M2 身份段退回旧编排的通用人设（岗位人设又丢了）",
        "app/kernel/prompt.py",
        '    lines.append("## 身份\\n" + f"你现在是 **{employee.name}**（{employee.title or \'专员\'}）。")',
        '    lines.append("## 身份\\n" + "我是企业内部知识库助手。")',
        2,
    ),
    (
        "M3 身份段里不再有岗位名字（名册上是谁它就自称是谁 ⇒ 失守）",
        "app/kernel/prompt.py",
        '    lines.append("## 身份\\n" + f"你现在是 **{employee.name}**（{employee.title or \'专员\'}）。")',
        '    lines.append("## 身份\\n" + "你现在是某位专员。")',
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
