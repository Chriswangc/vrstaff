#!/usr/bin/env python
"""
================================================================
探针: 证明"内核答案取值"这条链上的守卫**能红**
================================================================
作用:
    临时把 `app/evaluation/runner.py::extract_final_answer` 的取值改坏
    （`messages[-1]` → `messages[0]`，也就是"拿用户提问当答案"），
    确认至少一条守卫会红；然后**原样还原**并复跑，确认恢复绿。

为什么需要它:
    守卫"能红"这件事本身必须被证明 —— 一条从来不红的守卫
    和一条不存在的守卫，在 CI 上长得一模一样。
    （项目纪律：脚本自证红，见 AGENTS.md「守卫纪律」。）

用法:
    python scripts/dev/probe_evaluation_kernel_red.py

⚠️ Windows 注意: 文件读写走 `read_bytes` / `write_bytes` ——
   `Path.write_text` 会改换行符（CRLF ⇄ LF），把整个文件搅成脏 diff。
================================================================
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TARGET = BACKEND_ROOT / "app" / "evaluation" / "runner.py"

#: 变异点: 取最后一条消息（内核的答案）⇒ 改成取第一条（用户的提问）
#: ⚠️ 锚点必须带上下一行（`content = getattr(last, ...)`）—— 裸的那一行在 runner.py 里
#:    出现两次（另一处是 `ask_user` 中断判定），只写一行会改到别的函数 ⇒ 守卫不会红。
MUTATION_FROM = (
    b"    last = msgs[-1] if msgs else None\n"
    b'    content = getattr(last, "content", "") if last is not None else ""\n'
)
MUTATION_TO = (
    b"    last = msgs[0] if msgs else None\n"
    b'    content = getattr(last, "content", "") if last is not None else ""\n'
)

#: 应当变红的守卫（一个足够 —— 变红说明这条链真的被守住了）
GUARD = "tests/evaluation/test_kernel_eval_path.py"


def _run_guard() -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", GUARD, "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def main() -> int:
    original = TARGET.read_bytes()
    if MUTATION_FROM not in original:
        print(f"[Probe] ❌ 变异锚点没找到: {MUTATION_FROM!r} —— 守卫本身已失效？")
        print("[Probe]    (runner.py 的答案取值写法变了，探针要同步更新)")
        return 2

    print("[Probe] 1/4 变异: runner.extract_final_answer 取 messages[0]（= 用户提问）")
    mutated = original.replace(MUTATION_FROM, MUTATION_TO, 1)
    TARGET.write_bytes(mutated)

    try:
        print(f"[Probe] 2/4 跑守卫 {GUARD} —— 期望**红**")
        code, out = _run_guard()
        red = code != 0
        tail = "\n".join(out.strip().splitlines()[-12:])
        print(tail)
        print(f"[Probe]    退出码={code} ⇒ {'红（符合预期）' if red else '⚠️ 没红！'}")

        print("[Probe] 3/4 还原 runner.py")
    finally:
        TARGET.write_bytes(original)

    print("[Probe] 4/4 复跑守卫 —— 期望**绿**")
    code2, out2 = _run_guard()
    green = code2 == 0
    tail2 = "\n".join(out2.strip().splitlines()[-6:])
    print(tail2)
    print(f"[Probe]    退出码={code2} ⇒ {'绿（已还原）' if green else '⚠️ 还原后仍红！'}")

    if red and green:
        print("[Probe] ✅ 结论: 守卫能红也能绿 —— 这条守卫是真的在守。")
        return 0
    print("[Probe] ❌ 结论: 守卫没有按预期变红/变绿 —— 探针失败。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
