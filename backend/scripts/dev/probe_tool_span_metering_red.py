"""
============================================================
探针: 证明「工具 span 的字段名与阈值口径」的守卫能红
============================================================
2026-12-04 · 返工批次（AI 应用工程师）

⭐ 为什么要有这个探针:
  返工两处的性质都是**"名字/口径写错了，看代码看不出来"**：
    · 返工 1: 字段名 `budget_cut` 字面读作「被掐断」，而判据只是
      「耗时超阈值」⇒ 普通员工路径从不掐断在途工具 ⇒ 那个名字会
      让读数据的人得出**错误结论**（实际上它是自己慢）。
    · 返工 2: 判据阈值取 min（较紧的那条）⇒ 公共层分不清路径时
      会在较宽路径上**误标**。
  ⇒ 只有**逐条破坏实现**并确认守卫变红，才能说这两条性质真的在守。

用法（本仓有 venv 时用 venv 的解释器）:
    cd backend
    & "C:\\codePlace\\VRstaff\\backend\\.venv\\Scripts\\python.exe" \
        scripts/dev/probe_tool_span_metering_red.py

退出码: 0 = 所有变异都被咬住；1 = 有洞（必须补守卫后重跑）；2 = 基线就红
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
TARGET = BACKEND / "app" / "observability" / "tool_span.py"
GUARD = "tests/observability/test_tool_span_metering.py"

#: (编号, 说明, 旧串, 新串) —— 每条都必须能在 TARGET 里找到**唯一**一处
MUTATIONS: list[tuple[str, str, str, str]] = [
    (
        "V1",
        "字段名退回 budget_cut（字面读作「被掐断」⇒ 会误导看板/分析）",
        'META_BUDGET_EXCEEDED = "budget_exceeded"',
        'META_BUDGET_EXCEEDED = "budget_cut"',
    ),
    (
        "V2",
        "判据阈值退回 min（取较紧的那条 ⇒ 在较宽路径上误标）",
        "        META_BUDGET_ROUND_LIMIT_MS: round(max(round_agent_ms, round_tool_loop_ms), 1),",
        "        META_BUDGET_ROUND_LIMIT_MS: round(min(round_agent_ms, round_tool_loop_ms), 1),",
    ),
    (
        "V3",
        "两个路径的上限值只落一个（读数据的人没法判断超没超它那条路径）",
        "        META_BUDGET_ROUND_LIMIT_AGENT_MS: round(round_agent_ms, 1),\n"
        "        META_BUDGET_ROUND_LIMIT_TOOL_LOOP_MS: round(round_tool_loop_ms, 1),",
        "        META_BUDGET_ROUND_LIMIT_AGENT_MS: round(round_agent_ms, 1),",
    ),
]


def _run_guard() -> tuple[bool, str]:
    """跑守卫。返回 (是否全绿, 输出尾部)。"""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", GUARD, "-q", "--no-header", "-x"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    tail = "\n".join((proc.stdout or "").splitlines()[-14:])
    return proc.returncode == 0, tail


def main() -> int:
    # ⚠️ Windows 控制台默认 GBK ⇒ emoji/中文会 UnicodeEncodeError 崩掉探针
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老解释器没有 reconfigure 就退回默认
        pass

    if not TARGET.exists():
        print(f"FAIL: 找不到实现文件 {TARGET}", file=sys.stderr)
        return 2

    backup = Path(tempfile.mkdtemp(prefix="toolspan_probe_")) / TARGET.name
    shutil.copy2(TARGET, backup)

    ok, tail = _run_guard()
    print(f"{'✅' if ok else '❌'} 基线: {GUARD} → {'全绿' if ok else '红'}")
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
            print(
                f"{'✅' if not red else '❌'} {code} {desc}: "
                f"守卫{'变红（咬住）' if not red else '仍绿（洞！）'}"
            )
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
    print(
        f"{'✅' if ok else '❌'} 还原后: 守卫{'重新全绿' if ok else '仍然红（工作区被改坏了！）'}"
    )
    if not ok:
        print(tail)
        return 2

    if holes:
        print("\n⚠️ 发现的洞（守卫链抓不住 ⇒ 必须补守卫后重跑）:")
        for h in holes:
            print(f"   - {h}")
        return 1
    print(f"\n✅ 探针跑完: {len(MUTATIONS)} 条变异，洞 0 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
