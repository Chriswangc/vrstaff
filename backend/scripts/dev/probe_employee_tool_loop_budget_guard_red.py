"""
================================================================
探针: 证明「普通员工路径墙钟预算」的守卫能红（逐条破坏实现 → 守卫必须变红）
================================================================
2026-12-03 · P0 批次 C2（后端工程师）

⭐ 为什么要有这个探针（QA 评审 C3 的教训）:
  结构级守卫认不出"数值被改大"、也认不出"照抄了另一条路径的做法" ⇒
  只有**逐条破坏实现**并确认守卫变红, 才能说守卫真的在守。
  ⇒ 本探针的每条变异都**另起炉灶**地改实现（不是删守卫看它绿不绿）,
    跑完必须逐条变红；仍绿的记成"洞"并以非零退出码报出来。

用法（本仓有 venv 时用 venv 的解释器）:
    cd backend
    & "C:\\codePlace\\VRstaff\\backend\\.venv\\Scripts\\python.exe" \
        scripts/dev/probe_employee_tool_loop_budget_guard_red.py

退出码: 0 = 所有变异都被咬住；1 = 有洞（必须补守卫后重跑）
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
TARGET = BACKEND / "app" / "agents" / "employees.py"
GUARD = "tests/agents/test_employee_tool_loop_budget_guard.py"
W5_TEST = "tests/graph/test_employee_tools.py"

#: (编号, 说明, 旧串, 新串) —— 每条都必须能在 TARGET 里找到**唯一**一处
MUTATIONS: list[tuple[str, str, str, str]] = [
    (
        "M1",
        "工具调用前的预算检查被摘掉（预算耗尽后照样启动新动作）",
        "                if budget.remaining() <= 0:",
        "                if False:  # 变异: 预算检查被摘掉",
    ),
    (
        "M2",
        "步数用满改回抛 RuntimeError（旧行为）",
        "        step_exc = AgentBudgetExceeded(\n"
        "            KIND_ROUNDS, limit=self.MAX_TOOL_STEPS, detail=\"工具步数用满\"\n"
        "        )",
        "        raise RuntimeError(\"变异: 回到旧的抛错行为\")",
    ),
    (
        "M3",
        "模型调用不再掐表（挂死的模型不再被掐断）",
        "                resp = budget.call(\n"
        "                    lambda: chat_invoke(llm_with_tools, messages, node=self.name),\n"
        "                    label=\"model\",\n"
        "                )",
        "                resp = chat_invoke(llm_with_tools, messages, node=self.name)",
    ),
    (
        "M4",
        "额度改成调用点硬编码字面量（不再是 settings 的值）",
        "            round_limit=settings.EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT,\n"
        "            total_limit=settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT,",
        "            round_limit=30.0,\n            total_limit=60.0,",
    ),
    (
        "M5",
        "降级原因码被换掉（前端码表覆盖失效）",
        '            return tool_loop_degradation(exc, "employee_tool_loop_max_steps")',
        '            return tool_loop_degradation(exc, "mutated_reason_code")',
    ),
    (
        "M6",
        "降级答案不再前置说明（用户看不见降级）",
        '        return f"{notice}\\n\\n---\\n\\n{answer}"',
        "        return answer",
    ),
    (
        "M7",
        "⚠️ 照抄研究员路径：把工具也包进 budget.call（掐断在途写操作）",
        "                    try:\n"
        "                        args = tc.get(\"args\")\n"
        "                        out = tool.invoke(args if isinstance(args, dict) else {})",
        "                    try:\n"
        "                        args = tc.get(\"args\")\n"
        "                        out = budget.call(\n"
        "                            lambda: tool.invoke(args if isinstance(args, dict) else {}),\n"
        "                            label=\"tool\",\n"
        "                        )",
    ),
]


def _run_guard() -> tuple[bool, str]:
    """跑守卫 + 既有 W5 用例。返回 (是否全绿, 输出尾部)。"""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", GUARD, W5_TEST, "-q", "--no-header", "-x"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    tail = "\n".join((proc.stdout or "").splitlines()[-12:])
    return proc.returncode == 0, tail


def main() -> int:
    # ⚠️ Windows 控制台默认 GBK ⇒ emoji/中文会 UnicodeEncodeError 崩掉探针
    #   （探针本身没问题，是输出编码问题）⇒ 强制 utf-8 + 替换不可编码字符。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老解释器没有 reconfigure 就退回默认
        pass

    if not TARGET.exists():
        print(f"FAIL: 找不到实现文件 {TARGET}", file=sys.stderr)
        return 2

    backup = Path(tempfile.mkdtemp(prefix="wtbe_probe_")) / TARGET.name
    shutil.copy2(TARGET, backup)

    ok, tail = _run_guard()
    print(f"{'✅' if ok else '❌'} 基线: {GUARD} + {W5_TEST} → {'全绿' if ok else '红'}")
    if not ok:
        print(tail)
        shutil.copy2(backup, TARGET)
        return 2

    holes: list[str] = []
    try:
        for code, desc, old, new in MUTATIONS:
            text = TARGET.read_text(encoding="utf-8")
            count = text.count(old)
            if count != 1:
                holes.append(f"{code}: 锚点在实现里出现 {count} 次（不是唯一一处）")
                print(f"⚠️  {code} {desc}: 锚点出现 {count} 次, 跳过")
                continue
            # ⚠️ **按字节写** —— `write_text` 在 Windows 上会把 `\n` 转成 `\r\n`
            #   ⇒ 变异期间产品文件的行尾变了 ⇒ 靠行锚点的守卫会失配
            #   ⇒ 「变异没咬住」可能只是行尾问题，不是守卫的洞。
            TARGET.write_bytes(text.replace(old, new).encode("utf-8"))
            red, tail = _run_guard()
            print(f"{'✅' if not red else '❌'} {code} {desc}: 守卫{'变红（咬住）' if not red else '仍绿（洞！）'}")
            if red:
                holes.append(f"{code}: 变异后守卫仍全绿")
            else:
                for line in tail.splitlines():
                    if "AssertionError" in line or "Error" in line:
                        print(f"      红因: {line.strip()[:160]}")
                        break
            shutil.copy2(backup, TARGET)
    finally:
        shutil.copy2(backup, TARGET)

    ok, tail = _run_guard()
    print(f"{'✅' if ok else '❌'} 还原后: 守卫{'重新全绿' if ok else '仍然红（工作区被改坏了！）'}")
    if not ok:
        print(tail)
        return 2

    if holes:
        print("\n⚠️ 发现的洞（守卫链抓不住 ⇒ 必须补守卫）:")
        for h in holes:
            print(f"   - {h}")
        return 1
    print(f"\n✅ 探针跑完: {len(MUTATIONS)} 条变异，洞 0 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
