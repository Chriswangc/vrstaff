"""
================================================================
模块名: scripts/dev/probe_l5_judgment_copy_red.py
作用: 自证红探针 — 证明 tests/learn_l5 的守卫真能抓住"判定层副本"的行为变异
级别: L0 诊断探针 (scripts/dev)

对应 SPEC: AGENTS.md 守卫纪律 —— "新写的守卫必须证明自己能红"
对比课程: scripts/dev/probe_* (定位问题的脚本) / verify_* (验证工具自身有效)

设计思路:
  1. 为什么这个探针存在?
     → 判定层整体搬进教学包 (app/learn/l5_typed_judgment/_impl/) 之后,
        L5 测试守卫的是**副本**。副本里的代码可以随便改, 而守卫如果只
        断言"测试通过"就毫无意义 —— 它必须能抓住副本的行为漂移。
  2. 变异打在哪?
     → 只打副本 (_impl/intent.py), **不打产品层**:
        产品层的 app/agents/judgment/ 由批次 6 负责删除, 本探针不能
        对它做任何写操作 (哪怕是临时的), 否则会和别人的批次撞车。
  3. 每一处变异都必须真的让测试变红, 且脚本自己负责还原:
     → 读原字节 → 临时改写 → 跑测试 → 断言红 → 写回原字节 → 断言绿。
        ⚠️ 用 read_bytes/write_bytes, 不用 Path.write_text (会改换行符)。
     → 异常安全: 任何一步抛错都会在 finally 里把文件写回原字节。
================================================================
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
IMPL_INTENT = BACKEND / "app" / "learn" / "l5_typed_judgment" / "_impl" / "intent.py"
TARGET_TEST = BACKEND / "tests" / "learn_l5" / "test_l5_01_choice_intent.py"

# (变异名, 原字节片段, 变异后字节片段)
MUTATIONS: list[tuple[str, bytes, bytes]] = [
    (
        "VALID_INTENTS 掏空 (闭集被清空)",
        b"VALID_INTENTS: frozenset[str] = frozenset(INTENT_SPECS)",
        b"VALID_INTENTS: frozenset[str] = frozenset()",
    ),
    (
        "置信门控比较方向反转 (>= 变 >)",
        b"if confidence is None or confidence < JUDGMENT_INTENT_MIN_CONFIDENCE:",
        b"if confidence is None or confidence > JUDGMENT_INTENT_MIN_CONFIDENCE:",
    ),
]


def run_tests() -> tuple[int, str]:
    """跑 L5.01 测试, 返回 (returncode, 输出尾部)"""
    proc = subprocess.run(
        [
            sys.executable, "-m", "pytest",
            str(TARGET_TEST.relative_to(BACKEND)),
            "-q", "--no-header", "-p", "no:cacheprovider",
        ],
        cwd=str(BACKEND),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "")[-800:]


def main() -> int:
    original = IMPL_INTENT.read_bytes()

    print("=" * 72)
    print("探针: 判定层教学副本的守卫自证红")
    print(f"目标模块: {IMPL_INTENT.relative_to(BACKEND)}")
    print(f"目标测试: {TARGET_TEST.relative_to(BACKEND)}")
    print("=" * 72)

    # ---- 基线: 未变异时必须绿 ----
    code, out = run_tests()
    print(f"\n[基线] 未变异 → returncode={code} (期望 0)")
    if code != 0:
        print(out)
        print("❌ 基线不绿, 探针无意义, 中止")
        return 1
    print("✅ 基线绿")

    failures: list[str] = []

    try:
        for name, old, new in MUTATIONS:
            assert original.count(old) == 1, f"变异锚点不唯一/不存在: {old!r}"
            mutated = original.replace(old, new)
            IMPL_INTENT.write_bytes(mutated)
            try:
                code, out = run_tests()
                red = code != 0
                print(f"\n[变异] {name}")
                print(f"  → returncode={code} (期望非 0 = 红)")
                if red:
                    summary = [
                        line for line in out.splitlines()
                        if line.startswith("FAILED") or "failed" in line
                    ]
                    for line in summary[:3]:
                        print(f"  {line}")
                    print("  ✅ 如期变红")
                else:
                    print("  ❌ 没有变红 —— 这条守卫守不住这个变异")
                    failures.append(name)
            finally:
                IMPL_INTENT.write_bytes(original)
    finally:
        # 双保险: 无论如何都把原字节写回
        IMPL_INTENT.write_bytes(original)

    # ---- 还原后必须恢复绿 ----
    code, out = run_tests()
    print(f"\n[还原] 恢复原字节 → returncode={code} (期望 0)")
    if code != 0:
        print(out)
        print("❌ 还原后仍不绿")
        failures.append("还原后不绿")
    else:
        print("✅ 还原后绿")

    print("\n" + "=" * 72)
    if failures:
        print("❌ 探针结论: 变异未全部被抓住 → " + "; ".join(failures))
        return 1
    print(f"✅ 探针结论: {len(MUTATIONS)} 处变异全部如期变红, 还原后恢复绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
