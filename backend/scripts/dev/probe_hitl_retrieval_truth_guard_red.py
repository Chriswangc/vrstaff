"""
================================================================
脚本名: scripts/dev/probe_hitl_retrieval_truth_guard_red.py
作用: 证明 tests/agents/test_retrieval_truth_guard.py **能红**（变异自证）
================================================================

为什么需要这个脚本（AGENTS.md · 守卫纪律）:
  "写进注释的守卫" 与 "真能红的守卫" 是两件事 —— 后者才防得住回归。
  本脚本对产品代码施加**一处**变异（把修复改回旧行为），跑定向守卫，
  断言它**变红**，再把文件**逐字节还原**并确认守卫重新变绿。

判据:
  · 变异后必须**红**（红在**效果断言**上，不是收集期报错）；
  · 还原后必须**绿**（证明还原成功，不是"反正一直红"）；
  · 失败断言的**原文**要打出来 —— 红因必须**就是**它要守的那条性质
    （AGENTS.md: 「别只判"失败了"」）。

运行:
    cd backend && ./.venv/Scripts/python.exe \\
        scripts/dev/probe_hitl_retrieval_truth_guard_red.py
================================================================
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
GUARD = "tests/agents/test_retrieval_truth_guard.py"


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
        name="M1 troubleshoot 退回旧判据（有关键词命中就直答）",
        rel_path="app/agents/troubleshoot.py",
        old="        if evidence == EVIDENCE_HEALTHY:",
        new='        if not retrieval["is_high_risk"]:',
        expect_red=[
            "test_unreliable_evidence_does_not_answer_directly",
            "test_followup_question_carries_the_degradation_truth",
        ],
    ),
    Mutation(
        name="M2 诊断 KB 快通道不再认 [KB_UNRELIABLE]",
        rel_path="app/agents/diagnostic.py",
        old=' and "[KB_UNRELIABLE]" not in kb_result',
        new="",
        expect_red=["test_unreliable_kb_hit_does_not_take_the_fast_path"],
    ),
    Mutation(
        name="M3 判据不再把向量路当强路径（弱证据识别失效）",
        rel_path="app/agents/retrieval_truth.py",
        old='SEMANTIC_PATH = "vector"',
        new='SEMANTIC_PATH = "vector_disabled"',
        expect_red=[
            "test_keyword_only_hit_with_vector_down_is_unreliable",
            "test_unreliable_evidence_does_not_answer_directly",
        ],
    ),
    Mutation(
        name="M4 知识 agent 不再给答案加降级说明",
        rel_path="app/agents/knowledge.py",
        old='"knowledge": append_unreliable_notice(response.content, retrieval),',
        new='"knowledge": response.content,',
        expect_red=["test_answer_carries_notice_when_unreliable"],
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
    print("变异探针 · 证明 tests/agents/test_retrieval_truth_guard.py 能红")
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
