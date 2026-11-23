"""
============================================================
脚本名: scripts/dev/probe_hitl_observability_guard_red.py
作用: 证明 tests/agents/test_hitl_observability_guard.py **能红**（变异自证）
============================================================

为什么需要这个脚本（AGENTS.md · 守卫纪律）:
  "写进注释的守卫" 与 "真能红的守卫" 是两件事 —— 后者才防得住回归。
  本脚本对产品代码施加**一处**变异，跑定向守卫，断言它**变红**，
  再把文件**逐字节还原**并确认守卫重新变绿。

判据:
  · 变异后必须**红**（红在**效果断言**上，不是收集期报错）；
  · 还原后必须**绿**（证明还原成功，不是"反正一直红"）；
  · 失败断言的**原文**要打出来 —— 红因必须**就是**它要守的那条性质。

本批守的性质（每条都有专属变异）:
  M1 证据不可信而改走取证 ⇒ 必须打那行 warning
  M2 那行 warning 里不许出现用户内容 / 文档内容
  M3 那行 warning 里不许含 safety 的 TRANSFER_KEYWORDS 五词
  M4 预算超限 ⇒ 必须打那行 warning（带 kind 与限额值）
  M5 三种预算 kind 必须一眼能分开
  M6 注入点默认关闭且返回原对象（生产逐字等价）
  M7 非法环境变量取值不许被猜成某个档位
  M8 请求级档位必须由进程级模式显式打开（客户端不能单发一个头强制）
  M9 chat 入口只在请求级模式下读请求头
  M10 state 键必须在 AgentState 里声明（否则被 LangGraph 静默丢弃）
  M11 healthy 档不许伪造命中

运行:
    cd backend && ./.venv/Scripts/python.exe \\
        scripts/dev/probe_hitl_observability_guard_red.py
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

BACKEND_ROOT = Path(__file__).resolve().parents[2]
GUARD = "tests/agents/test_hitl_observability_guard.py"


class Mutation:
    """一条变异: 改一处文件, 期望指定守卫变红。"""

    def __init__(
        self,
        name: str,
        rel_path: str,
        old: str,
        new: str,
        expect_red: list[str],
    ) -> None:
        self.name = name
        self.rel_path = rel_path
        self.old = old
        self.new = new
        self.expect_red = expect_red


MUTATIONS: list[Mutation] = [
    Mutation(
        name="M1 证据不可信时不再打那行 warning（生产日志里看不见「为什么没直答」）",
        rel_path="app/agents/troubleshoot.py",
        old="            log_evidence_unreliable(logger, retrieval)",
        new="            pass",
        expect_red=["test_unreliable_evidence_logs_one_warning_with_key_fields"],
    ),
    Mutation(
        name="M2 那行 warning 里塞进用户内容（哨兵会露出来）",
        rel_path="app/agents/retrieval_truth.py",
        old='    log.warning(\n'
        '        "[retrieval-evidence] evidence=%s failed_paths=%s 改走取证",\n'
        '        EVIDENCE_UNRELIABLE,\n'
        '        failed,\n'
        '    )',
        new='    log.warning(\n'
        '        "[retrieval-evidence] evidence=%s failed_paths=%s ctx=%s 改走取证",\n'
        '        EVIDENCE_UNRELIABLE,\n'
        '        failed,\n'
        '        (retrieval or {}).get("context_text", ""),\n'
        '    )',
        expect_red=["test_log_line_contains_no_user_content"],
    ),
    Mutation(
        name="M3 那行 warning 里含了 safety 的转人工关键词",
        rel_path="app/agents/retrieval_truth.py",
        old='        "[retrieval-evidence] evidence=%s failed_paths=%s 改走取证",',
        new='        "[retrieval-evidence] evidence=%s failed_paths=%s 未找到, 改走取证",',
        expect_red=["test_log_line_has_no_safety_transfer_keywords"],
    ),
    Mutation(
        name="M4 预算超限不再打那行 warning（运维分不清「慢」与「挂死」）",
        rel_path="app/agents/diagnostic.py",
        old="        log_budget_exceeded(logger, exc)",
        new="        pass",
        expect_red=["test_budget_warning_has_kind_and_limit"],
    ),
    Mutation(
        name="M5 三种预算 kind 在日志里分不开（kind 不打出来）",
        rel_path="app/agents/diagnostic_budget.py",
        old='        "[diagnostic-budget] 预算超限 kind=%s limit=%s",\n'
        "        exc.kind,\n"
        '        f"{exc.limit:g}",',
        new='        "[diagnostic-budget] 预算超限 kind=exceeded limit=%s",\n'
        '        f"{exc.limit:g}",',
        expect_red=["test_three_kinds_are_distinguishable"],
    ),
    # ---------------- 注入点 ----------------
    Mutation(
        name="M6 默认路径不再是原对象（生产等价性被破坏）",
        rel_path="app/agents/evidence_injection.py",
        old="    if override is None or override.state not in VALID_STATES:\n        return retrieval",
        new="    if override is None or override.state not in VALID_STATES:\n        return dict(retrieval)",
        expect_red=["test_default_is_inert_and_returns_the_same_object"],
    ),
    Mutation(
        name="M7 非法环境变量取值被猜成 healthy（不许猜档位）",
        rel_path="app/agents/evidence_injection.py",
        old="            MODE_REQUEST,\n        )\n    return \"\"",
        new="            MODE_REQUEST,\n        )\n    return STATE_HEALTHY",
        expect_red=["test_invalid_env_value_turns_injection_off"],
    ),
    Mutation(
        name="M8 请求级档位不查进程级模式（客户端单发一个头就能强制打开）",
        rel_path="app/agents/evidence_injection.py",
        old="    mode = process_mode()\n    if mode == MODE_REQUEST:",
        new="    mode = process_mode()\n    if True:",
        expect_red=["test_header_alone_does_not_inject"],
    ),
    Mutation(
        name="M9 chat 入口无条件读请求头（生产也会被客户端强制）",
        rel_path="app/api/chat.py",
        old="    if process_mode() == MODE_REQUEST:",
        new="    if True:",
        expect_red=["test_header_is_ignored_without_the_env_var"],
    ),
    Mutation(
        name="M10 state 键没在 AgentState 里声明（LangGraph 会静默丢弃它）",
        rel_path="app/graph/state.py",
        old="    e2e_retrieval_evidence: str\n",
        new="",
        expect_red=["test_state_key_must_be_declared_in_the_state_schema"],
    ),
    Mutation(
        name="M11 healthy 档伪造命中（拿假事实骗测试）",
        rel_path="app/agents/evidence_injection.py",
        old='        out["failed_paths"] = [p for p in failed if p != SEMANTIC_PATH]',
        new='        out["failed_paths"] = [p for p in failed if p != SEMANTIC_PATH]\n'
        '        out["merged"] = merged + [{"source": "vector", "content": "[E2E 注入] 伪造命中"}]',
        expect_red=["test_healthy_state_does_not_fabricate_hits"],
    ),
]


def run_guard() -> tuple[bool, str]:
    """跑定向守卫, 返回 (是否通过, 原始输出)。"""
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
    """从 pytest 输出里抽出 FAILED 的用例名。"""
    return set(re.findall(r"FAILED\s+\S+::(\w+)", output))


def assertion_texts(output: str) -> list[str]:
    """抽出失败断言的原文（红因自证用）。"""
    return [line.strip() for line in output.splitlines() if line.strip().startswith("E ")][:6]


def apply_mutation(m: Mutation) -> bytes:
    """施加变异, 返回原文件字节（用于还原）。"""
    original = (BACKEND_ROOT / m.rel_path).read_bytes()
    text = original.decode("utf-8")
    count = text.count(m.old)
    if count != 1:
        raise AssertionError(
            f"变异锚点在 {m.rel_path} 里命中 {count} 次（必须恰好 1 次）: {m.old!r}"
        )
    (BACKEND_ROOT / m.rel_path).write_text(text.replace(m.old, m.new), encoding="utf-8", newline="")
    return original


def restore(path_bytes: bytes, rel_path: str) -> None:
    (BACKEND_ROOT / rel_path).write_bytes(path_bytes)


def main() -> int:
    print("=" * 72)
    print("变异探针 · 证明 tests/agents/test_hitl_observability_guard.py 能红")
    print("=" * 72)

    ok, out = run_guard()
    if not ok:
        print("❌ 基线守卫**不绿** —— 先修基线再谈变异")
        print(out[-3000:])
        return 1
    print(f"✅ 基线: 守卫全绿 ({GUARD})")

    failures: list[str] = []
    for m in MUTATIONS:
        print("-" * 72)
        print(f"▶ {m.name}")
        original = apply_mutation(m)
        try:
            passed, out = run_guard()
            reds = failing_tests(out)
            hit = [name for name in m.expect_red if name in reds]
            if passed:
                failures.append(f"{m.name}: 变异后守卫**仍然绿** ⇒ 这条守卫守不住该性质")
                print("   ❌ 变异后守卫仍然绿 —— 守不住")
            elif not hit:
                failures.append(f"{m.name}: 变红了，但红在 {sorted(reds)} 而非期望 {m.expect_red}")
                print(f"   ❌ 红因不对: 实红={sorted(reds)} 期望={m.expect_red}")
            else:
                print(f"   ✅ 变红: {hit}")
                print(f"      全部红项: {sorted(reds)}")
                for line in assertion_texts(out):
                    print(f"      红因原文: {line[:160]}")
        finally:
            restore(original, m.rel_path)
            print(f"   ↩️ 已还原 {m.rel_path}")

    # 还原后再跑一次: 必须恢复全绿
    print("-" * 72)
    ok, out = run_guard()
    if ok:
        print("✅ 还原后守卫重新全绿 —— 变异可逆, 文件已回到原状")
    else:
        failures.append("还原后守卫仍红 ⇒ 还原失败, 工作区被改坏了")
        print("❌ 还原后守卫仍红 —— 还原失败")
        print(out[-2000:])

    print("=" * 72)
    if failures:
        print("❌ 变异探针失败:")
        for f in failures:
            print(f"   - {f}")
        return 1
    print("✅ 全部变异都被守卫抓住 (红因唯一 + 可逆)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
