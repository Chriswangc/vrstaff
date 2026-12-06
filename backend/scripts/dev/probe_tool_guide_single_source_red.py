"""⭐ 自证红探针：工具指引单一出处守卫（桶 C · 切片 1 改写）。

纪律：**每条移植的守卫必须证明自己能红** —— 对产品行为做一处变异，
守卫必须变红，并记录红因。变异只在探针运行期间存在，结束即还原。

被证红的守卫：
  · tests/agents/test_employee_prompt_single_source_guard.py
    （app/kernel/prompt.py::TOOL_GUIDE 只有一份出处）

⚠️ M1 是**动态拼接**的变异（把工具指引的整段字面量复制一份到模块里）
   —— 因为"同一段规则有两个出处"没法用一小段替换表达。

用法：
    python scripts/dev/probe_tool_guide_single_source_red.py

⚠️ 必须与全量测试**串行**跑（并发会改写产品文件，让全量出现假红）。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
GUARD = "tests/agents/test_employee_prompt_single_source_guard.py"
TARGET = BACKEND / "app" / "kernel" / "prompt.py"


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


def _duplicate_guide(text: str) -> str:
    """把 TOOL_GUIDE 的字面量整段复制成第二个常量（= 出现两份出处）。"""
    marker = 'TOOL_GUIDE = """\\'
    start = text.index(marker)
    body_start = text.index('"""', start) + 3
    end = text.index('"""', body_start)
    literal = text[body_start:end]
    return text + f'\n\n_DUPLICATED_TOOL_GUIDE = """{literal}"""\n'


#: (变异名, 变异函数, 期望变红的用例数下界)
MUTATIONS = [
    (
        "M1 工具指引出现第二份出处（同一规则两个真相源）",
        _duplicate_guide,
        1,
    ),
    (
        "M2 工具指引被拼两遍（模型收到重复指令）",
        lambda text: text.replace(
            "    blocks.append(TOOL_GUIDE)",
            '    blocks.append(TOOL_GUIDE + "\\n\\n" + TOOL_GUIDE)',
            1,
        ),
        1,
    ),
    (
        "M3 工具指引整段不进提示（指令缺失）",
        lambda text: text.replace("    blocks.append(TOOL_GUIDE)", "    pass", 1),
        3,
    ),
    (
        "M4 转人工不再要求说明受理组（承重墙口径被改掉）",
        lambda text: text.replace(
            "明确需要人工处理时，用 `transfer_to_human` 转接，并说明受理组与下一步。",
            "明确需要人工处理时，用 `transfer_to_human` 转接。",
            1,
        ),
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
    for name, mutate, min_red in MUTATIONS:
        original = TARGET.read_bytes()
        text = original.decode("utf-8")
        try:
            mutated = mutate(text)
        except (ValueError, IndexError) as exc:
            failures.append(f"[{name}] ❌ 变异锚点没命中（产品文件已变？）: {exc}")
            print(failures[-1])
            continue
        if mutated == text:
            failures.append(f"[{name}] ❌ 变异锚点没命中（产品文件已变？）")
            print(failures[-1])
            continue
        _write_bytes(TARGET, mutated.encode("utf-8"))
        try:
            code, out = _run_guard()
        finally:
            _write_bytes(TARGET, original)  # ⚠️ 必须还原
            assert TARGET.read_bytes() == original, "prompt.py 还原失败 —— 被留在变异态"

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
