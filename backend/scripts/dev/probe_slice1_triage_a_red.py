#!/usr/bin/env python
"""切片 1 桶 A（测试分诊）迁移守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

桶 A 把 15 个旧测试文件分诊处置：12 个整文件随功能同生共死地删掉，
3 个的不变量改写移植到**新落点**（内核工具 / 内核检索权限 / 自主运行观测）。
本脚本对**移植出来的 3 组守卫**各做多次**真实变异**：
改产品代码 → 跑那条守卫 → 必须变红 → 还原 → 记录红因。

用法：
    python backend/scripts/dev/probe_slice1_triage_a_red.py
退出码：0 = 每条守卫都成功变红过一次（变异已还原）。

⚠️ 运行前请确认**没有别的 pytest 在跑**（并行跑会造出假红/假绿）——
   别的桶的探针也会临时改写 `app/kernel/**` 与 `app/api/**`，
   撞车 ⇒ 两边都拿到假的红因。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))

KERNEL_DIR = BACKEND_ROOT / "app" / "kernel"

#: 守卫文件（改写后的三个）
GUARD_TOOL_FAILURES = "tests/agents/test_diagnostic_tool_error_distinguishable.py"
GUARD_SCOPE = "tests/agents/test_diagnostic_tool_scope_binding.py"
GUARD_RETIRED = "tests/tasks/test_speculative_delivery_observability_guard.py"

#: 每条变异：(名称, 目标文件, 原文片段, 替换片段, 期望变红的守卫)
MUTATIONS = [
    # ---- 组 1: 工具失败必须与「没找到」可区分 ----
    (
        "检索失败被伪装成「知识库未命中」（假否定）",
        KERNEL_DIR / "tools.py",
        '        return f"[检索错误] {type(e).__name__}: {e} —— 请基于已有信息作答并说明资料不足。"\n',
        '        return "[KB_EMPTY] 知识库未命中相关内容"\n',
        GUARD_TOOL_FAILURES,
    ),
    (
        "召回路挂掉时不再提示「[降级]」（部分失败被吞成干净命中）",
        KERNEL_DIR / "knowledge.py",
        "    if result.failed_paths:\n",
        "    if False and result.failed_paths:\n",
        GUARD_TOOL_FAILURES,
    ),
    # ---- 组 2: 检索范围是权限边界 ----
    (
        "零权限（[]）被当成「不过滤」（权限旁路）",
        KERNEL_DIR / "knowledge.py",
        "    if permitted_set is None:\n        return True\n",
        "    if permitted_set is None or not permitted_set:\n        return True\n",
        GUARD_SCOPE,
    ),
    (
        "范围缺失时落成 None 而不是 []（fail-open）",
        KERNEL_DIR / "state.py",
        "        permitted_doc_ids=list(permitted_doc_ids) if permitted_doc_ids is not None else [],\n",
        "        permitted_doc_ids=list(permitted_doc_ids) if permitted_doc_ids is not None else None,\n",
        GUARD_SCOPE,
    ),
    # ---- 组 3: 退役口径说真话 ----
    (
        "退役后的计数被说成 0（谎报「跑过、一条没建出来」）",
        BACKEND_ROOT / "app" / "api" / "autonomy.py",
        '            "created_total": None,\n'
        '            "judge_hit": None,\n'
        '            "judge_miss": None,\n',
        '            "created_total": 0,\n'
        '            "judge_hit": 0,\n'
        '            "judge_miss": 0,\n',
        GUARD_RETIRED,
    ),
    (
        "退役后的 read_policy.usable 被说成 False（谎报「在跑但跑不出东西」）",
        BACKEND_ROOT / "app" / "api" / "autonomy.py",
        '    "employee_ids": [],\n    "usable": None,\n    "allowed_tools": None,\n'
        '    "blocked_reason": "投机执行已退役（随旧编排删除）",\n',
        '    "employee_ids": [],\n    "usable": False,\n    "allowed_tools": None,\n'
        '    "blocked_reason": "投机执行已退役（随旧编排删除）",\n',
        GUARD_RETIRED,
    ),
]


def _run(test_path: str) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            test_path,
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
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 6) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ 为什么必须重试（2026-12-06 全量跑探针实测踩到）:
       Windows 上偶发 `OSError: [Errno 22] Invalid argument` —— 写产品的
       `.py` 文件时正好被并行进程/杀软扫到, 文件句柄短暂不可用。
       ⇒ **一次失败就把产品文件留在"被变异"的状态**（实测: 探针直接崩在
         写文件那一步 ⇒ 变异态留在工作树里 ⇒ 后续所有测试都在测一个
         被改坏的产品 ⇒ 症状是"莫名其妙的一堆红"）。
       ⇒ 写文件必须**重试到成功**; 重试到头还失败才是**致命**错误。
    """
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def main() -> int:
    failures: list[str] = []
    print("=" * 72)
    print("桶 A 迁移守卫自证红探针（每条守卫都必须真的变红一次）")
    print("=" * 72)

    for name, path, old, new, test_path in MUTATIONS:
        # ⚠️ 按**字节**读写：`Path.write_text` 在 Windows 上会把 '\n' 翻译成 '\r\n'，
        #   于是"还原"之后文件内容一样、行尾却变了 —— 工作区凭空多出一堆 diff。
        original = path.read_bytes()
        if old.encode("utf-8") not in original:
            failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {path}")
            print(f"[SKIP] {name} —— 锚点没找到")
            continue
        try:
            _write_bytes_retry(path, original.replace(old.encode("utf-8"), new.encode("utf-8"), 1))
            code, out = _run(test_path)
        finally:
            _write_bytes_retry(path, original)

        if code == 0:
            failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
            print(f"[FAIL] {name} —— 守卫仍然绿")
            print(out[-1500:])
        else:
            print(f"[RED ] {name} → {test_path}")
            tail = [ln for ln in out.splitlines() if ln.strip()][-4:]
            for ln in tail:
                print(f"       {ln}")

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(MUTATIONS)} 条桶 A 迁移守卫全部成功变红过一次（变异已还原）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
