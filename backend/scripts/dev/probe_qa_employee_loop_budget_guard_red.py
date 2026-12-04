"""
============================================================
脚本名: scripts/dev/probe_qa_employee_loop_budget_guard_red.py
作用: 独立复验「员工侧 ReAct 循环护栏」这条守卫链**能红**，并把守卫链的**洞**逐条找出来
级别: QA 评审脚本（2026-12-03）

------------------------------------------------------------
为什么要有这个脚本（与 scripts/dev/probe_hitl_fallback_budget_guard_red.py 的区别）
------------------------------------------------------------
那个脚本守的是**诊断侧**的预算闸。本脚本守的是**员工侧（deepagents 路径）**，
而且刻意做了两件不一样的事：

  ① 锚点与改法**另起炉灶**（不抄任何已有变异）：
     · 改的是**数值**（recursion_limit 的值 / max_rounds 的值 / 总预算的算术），
       不是"把调用删掉"；
     · 有一条落在**共用内核**（diagnostic_budget.py）上 —— 员工侧与诊断侧
       共用闸门 ⇒ 动内核能同时验"两边的守卫各咬到哪一层"。

  ② 每条变异都**同时跑三条守卫**，并区分两种结局：
     · expect=red  ⇒ 这条性质**有**守卫咬住（红因必须是它要守的那条性质）；
     · expect=green ⇒ 这条性质**没有**守卫咬住 = **洞**（必须写进评审报告，
       而不是把断言改松来"通过"）。

⚠️ 纪律（AGENTS.md）:
  · 变异后必须**红在效果断言上**，不是收集期报错；
  · 还原后必须**重新变绿**（证明还原成功）；
  · 失败的断言**原文**要打出来。

运行:
    cd backend && ./.venv/Scripts/python.exe \\
        scripts/dev/probe_qa_employee_loop_budget_guard_red.py
============================================================
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

try:  # Windows 控制台默认 GBK —— 中文会炸
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except (AttributeError, ValueError):  # pragma: no cover
    pass

#: 自动改用项目 venv（2026-12-03）:
#: 本探针用 sys.executable 跑 pytest ⇒ 若用系统 python 启动会报
#: "No module named pytest"（这个坑已经有人踩过：ops 与 QA 各一次）。
#: 若当前解释器带不上 pytest ⇒ 自动用项目 venv 重启一次。
def _reexec_with_project_venv() -> None:
    import importlib.util
    import os

    if importlib.util.find_spec("pytest") is not None:
        return
    root = Path(__file__).resolve().parents[2]
    for cand in (root / ".venv" / "Scripts" / "python.exe", root / ".venv" / "bin" / "python"):
        if cand.exists():
            os.execv(str(cand), [str(cand), str(Path(__file__).resolve()), *sys.argv[1:]])


_reexec_with_project_venv()

BACKEND_ROOT = Path(__file__).resolve().parents[2]

#: 三条守卫（按"从窄到宽"排）
#: 说明（2026-12-03）: 原先有三条守卫，其中「员工守卫」 (test_employee_agent_budget_guard.py, 技术总监自己写的那版)已退役：QA 的「QA守卫」是它的**超集**（效果级 + 数值求值），两份守卫并存钉同一件事的两套口径 = 早晚漂 ⇒ 保留强的、退役弱的。
#: 另：诊断预算守卫的路径原写错了（tests/test_... → tests/agents/test_...）已修正。
GUARDS = {
    "QA守卫": "tests/agents/test_qa_employee_loop_budget_review.py",
    "诊断守卫": "tests/agents/test_diagnostic_budget_guard.py",
}


class Edit:
    """一处文本替换。"""

    def __init__(self, rel_path: str, old: str, new: str) -> None:
        self.rel_path = rel_path
        self.old = old
        self.new = new


class Mutation:
    """一条变异: 改文件, 期望指定守卫变红（或指定它**不变红**= 洞）。"""

    def __init__(
        self,
        name: str,
        edits: list[Edit],
        expect_red: dict[str, list[str]],
        expect_green: list[str],
        note: str = "",
    ) -> None:
        self.name = name
        self.edits = edits
        self.expect_red = expect_red
        self.expect_green = expect_green
        self.note = note


MUTATIONS: list[Mutation] = [
    Mutation(
        name="M1 recursion_limit 的**值**被改成 9_999（键还在 ⇒ 结构级 R1 看不见）",
        edits=[
            Edit(
                "app/agents/deep_employee.py",
                '                    "recursion_limit": self.MAX_TOOL_STEPS * 2 + 3,',
                '                    "recursion_limit": 9_999,',
            )
        ],
        expect_red={"QA守卫": ["test_recursion_limit_value_is_bounded"]},
        expect_green=[],
        note=(
            "结构级 R1 只断言『键存在』⇒ 数值被改大照样绿；"
            "QA 的 N4 用 AST **求值**后与 MAX_TOOL_STEPS*2+3 比较 ⇒ 咬得住"
        ),
    ),
    Mutation(
        name="M2 max_rounds 被改成 MAX_TOOL_STEPS + 100（源码里仍出现过 MAX_TOOL_STEPS）",
        edits=[
            Edit(
                "app/agents/deep_employee.py",
                "            max_rounds=self.MAX_TOOL_STEPS,",
                "            max_rounds=self.MAX_TOOL_STEPS + 100,",
            )
        ],
        expect_red={"QA守卫": ["test_budget_arguments_are_the_settings_values_verbatim"]},
        expect_green=[],
        note=(
            "R1 的『MAX_TOOL_STEPS in src』是**字符串出现**判定，不是数值判定；"
            "QA 的 N5 要求额度**逐字**是 self.MAX_TOOL_STEPS ⇒ 咬得住"
        ),
    ),
    Mutation(
        name="M3 超限后**抹掉降级记录**（交出看起来正常的答案，不吭声）",
        edits=[
            Edit(
                "app/agents/deep_employee.py",
                "            return self._answer(question, context_text), [\n"
                '                tool_loop_degradation(exc, "deep_agent_budget_exceeded")\n'
                "            ]",
                "            return self._answer(question, context_text), []",
            )
        ],
        expect_red={
            "QA守卫": [
                "test_spinning_model_is_stopped_and_reported",
                "test_hanging_model_is_cut_off",
                "test_hanging_tool_is_cut_off",
            ]
        },
        expect_green=[],
        note="『如实降级』这条性质有人守（效果级：三条用例都要求降级记录非空）",
    ),
    Mutation(
        name="M4 模型预算壳**不再掐表**（共用内核：BudgetedRunnable 直调父实现）",
        edits=[
            Edit(
                "app/agents/diagnostic_budget.py",
                '        response = self.budget.call(\n'
                "            lambda: parent_invoke(input, config, **kwargs),\n"
                '            label="model",\n'
                "        )",
                "        response = parent_invoke(input, config, **kwargs)",
            )
        ],
        expect_red={
            "QA守卫": ["test_hanging_model_is_cut_off"],
            "诊断守卫": ["test_single_round_timeout_does_not_hang"],
        },
        expect_green=[],
        note="员工侧的『模型挂死被掐断』由**效果级**用例守（不再只是结构断言）",
    ),
    Mutation(
        name="M5 工具预算壳**不再掐表**（共用内核：工具直接调用，不经预算）",
        edits=[
            Edit(
                "app/agents/diagnostic_budget.py",
                "        try:\n"
                "            return budget.call(\n"
                '                lambda: tool.invoke(kwargs),\n'
                '                label=name,\n'
                "            )",
                "        try:\n"
                "            return tool.invoke(kwargs)",
            )
        ],
        expect_red={
            "QA守卫": ["test_hanging_tool_is_cut_off"],
            "诊断守卫": ["test_tool_timeout_does_not_hang"],
        },
        expect_green=[],
        note="工具侧闸门有人守（效果级 + 诊断侧）",
    ),
    Mutation(
        name="M6 员工侧总预算被放大到 600s（远超诊断侧的 75s）",
        edits=[
            Edit(
                "app/config.py",
                "    EMPLOYEE_AGENT_TOTAL_TIMEOUT: float = 60.0",
                "    EMPLOYEE_AGENT_TOTAL_TIMEOUT: float = 600.0",
            )
        ],
        expect_red={
            "QA守卫": [
                "test_total_limit_is_not_wider_than_the_diagnostic_one",
                "test_total_limit_binds_before_the_worst_case",
            ]
        },
        expect_green=[],
        note=(
            "N7 的『员工侧总预算必须窄于诊断侧』+『总预算必须小于轮数×单轮』"
            "两条同时咬住（600 > 75 且 600 > 8×30）"
        ),
    ),
    Mutation(
        name="M7 单轮预算被改成等于总预算（单轮闸形同虚设）",
        edits=[
            Edit(
                "app/config.py",
                "    EMPLOYEE_AGENT_ROUND_TIMEOUT: float = 30.0",
                "    EMPLOYEE_AGENT_ROUND_TIMEOUT: float = 60.0",
            )
        ],
        expect_red={
            "QA守卫": [
                "test_round_limit_is_below_total_limit",
                "test_round_limit_cuts_mcp_tool_timeout_far_short",
            ]
        },
        expect_green=[],
        note="N7 的『单轮 < 总预算』+『单轮 ≪ MCP 工具默认超时 300s』两条咬住",
    ),
    Mutation(
        name="M8a 总预算在**调用点**被改大（settings 的值不动 ⇒ 结构级 R4/R5 都看不见）",
        edits=[
            Edit(
                "app/agents/deep_employee.py",
                "            total_limit=settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT,",
                "            total_limit=settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT * 0 + 10**9,",
            )
        ],
        expect_red={"QA守卫": ["test_budget_arguments_are_the_settings_values_verbatim"]},
        expect_green=[],
        note=(
            "R4 断言『源码里出现过 settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT』、"
            "R5 断言『settings 里的值 < 180』⇒ 调用点做算术两条都绿。"
            "QA 的 N5 要求额度**逐字**是 settings 那个属性本身 ⇒ 咬得住。"
        ),
    ),
    Mutation(
        name="M8b 轮数上限 + 递归上限一起被改成字面量（总预算仍是 60s）",
        edits=[
            Edit(
                "app/agents/deep_employee.py",
                "            max_rounds=self.MAX_TOOL_STEPS,",
                "            max_rounds=100_000,",
            ),
            Edit(
                "app/agents/deep_employee.py",
                '                    "recursion_limit": self.MAX_TOOL_STEPS * 2 + 3,',
                '                    "recursion_limit": 100_000,',
            ),
        ],
        expect_red={
            "QA守卫": [
                "test_recursion_limit_value_is_bounded",
                "test_budget_arguments_are_the_settings_values_verbatim",
            ]
        },
        expect_green=[],
        note=(
            "原 R1 的第二条断言是**字符串出现**判定（'MAX_TOOL_STEPS' in src）"
            "⇒ 方法里的**注释**就能满足它 ⇒ 全绿。"
            "现在 N4（求值）+ N5（逐字）两条都咬住"
        ),
    ),
]


def run_guard(guard: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            guard,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            "--tb=line",
        ],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")


def failing_tests(output: str) -> set[str]:
    return set(re.findall(r"FAILED\s+\S+::(\w+)", output))


def assertion_texts(output: str) -> list[str]:
    return [line.strip() for line in output.splitlines() if line.strip().startswith("E ")][:6]


def apply_mutation(m: Mutation) -> dict[str, bytes]:
    originals: dict[str, bytes] = {}
    for e in m.edits:
        path = BACKEND_ROOT / e.rel_path
        if e.rel_path not in originals:
            originals[e.rel_path] = path.read_bytes()
        text = originals[e.rel_path].decode("utf-8")
        count = text.count(e.old)
        if count != 1:
            raise AssertionError(
                f"变异锚点在 {e.rel_path} 里命中 {count} 次（必须恰好 1 次）: {e.old!r}"
            )
        text = text.replace(e.old, e.new)
        path.write_text(text, encoding="utf-8", newline="")
    return originals


def restore(originals: dict[str, bytes]) -> None:
    for rel, data in originals.items():
        (BACKEND_ROOT / rel).write_bytes(data)


def main() -> int:
    print("=" * 74)
    print("变异探针 · 员工侧 ReAct 循环护栏（QA 独立复验）")
    print("=" * 74)

    baseline_ok = True
    for label, guard in GUARDS.items():
        ok, out = run_guard(guard)
        print(f"{'✅' if ok else '❌'} 基线 {label}: {guard} → {'全绿' if ok else '不绿'}")
        if not ok:
            baseline_ok = False
            print(out[-2500:])
    if not baseline_ok:
        print("❌ 基线不绿 —— 先修基线再谈变异")
        return 1

    problems: list[str] = []
    holes: list[str] = []

    for m in MUTATIONS:
        print("-" * 74)
        print(f"▶ {m.name}")
        if m.note:
            print(f"  备注: {m.note}")
        originals = apply_mutation(m)
        try:
            for label, guard in GUARDS.items():
                if label not in m.expect_red and label not in m.expect_green:
                    continue
                passed, out = run_guard(guard)
                reds = failing_tests(out)
                hit = [n for n in m.expect_red.get(label, []) if n in reds]
                if label in m.expect_red:
                    if passed:
                        problems.append(f"{m.name}: {label} 期望变红，实际仍绿")
                        print(f"   ❌ {label}: 期望变红，实际仍绿")
                    elif not hit:
                        problems.append(
                            f"{m.name}: {label} 红因不对（实红={sorted(reds)} 期望={m.expect_red[label]}）"
                        )
                        print(f"   ❌ {label}: 红因不对，实红={sorted(reds)}")
                    else:
                        print(f"   ✅ {label}: 变红 {hit}")
                        for line in assertion_texts(out):
                            print(f"      红因原文: {line[:150]}")
                else:  # expect_green
                    if passed:
                        holes.append(f"{m.name}: {label} 仍绿 ⇒ 这条性质**没有守卫**")
                        print(f"   ⚠️  {label}: 仍绿 ⇒ 洞（该性质无人守）")
                    else:
                        print(f"   ✅ {label}: 变红 {sorted(reds)} ⇒ 该性质有人守")
        finally:
            restore(originals)
            print("   ↩️ 已还原 " + ", ".join(originals))

    print("-" * 74)
    ok = True
    for label, guard in GUARDS.items():
        passed, out = run_guard(guard)
        if passed:
            print(f"✅ 还原后 {label} 重新全绿")
        else:
            ok = False
            print(f"❌ 还原后 {label} 仍红 —— 还原失败")
            print(out[-1500:])
    if not ok:
        problems.append("还原后守卫仍红 ⇒ 工作区被改坏了")

    print("=" * 74)
    if holes:
        print("⚠️ 发现的洞（守卫链抓不住 ⇒ 必须写进评审报告）:")
        for h in holes:
            print(f"   - {h}")
    if problems:
        print("❌ 探针自身的问题:")
        for p in problems:
            print(f"   - {p}")
        return 1
    print(f"✅ 探针跑完：{len(MUTATIONS)} 条变异，洞 {len(holes)} 条，其余都有守卫咬住")
    return 0


if __name__ == "__main__":
    sys.exit(main())
