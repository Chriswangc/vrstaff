#!/usr/bin/env python
"""内核守卫的**自证红**探针 —— 证明每条新守卫真的能变红。

为什么要有这个脚本
------------------
项目纪律：「**每条新守卫必须证明自己能红**，并记录红因」。
原因很朴素：一条永远绿的守卫不是"保险"，是**装饰** ——
它让人以为某个性质被守着，而实际上没人守。
最容易写出这种假守卫的三种情况：

  1. 断言写成了"存在某个 X"（而不是"只有 X"）⇒ 删掉 X 也绿；
  2. 扫描范围写错（路径不存在 / 扫到空目录）⇒ 恒绿；
  3. 判据空转（一条 state 更新都没扫到）⇒ 恒绿。

本脚本对每条内核守卫做一次**真实变异**：
改产品代码 → 跑那条守卫 → 必须变红 → 还原 → 记录红因。

用法：
    python backend/scripts/dev/probe_kernel_guards_red.py
退出码：0 = 每条守卫都成功变红过一次（变异已还原）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

KERNEL_DIR = BACKEND_ROOT / "app" / "kernel"

#: 每条变异：(名称, 目标文件, 原文片段, 替换片段, 期望变红的守卫)
MUTATIONS = [
    (
        "合规层不再是唯一出口（agent 可以直接结束）",
        KERNEL_DIR / "graph.py",
        "ROUTE_TARGETS = {NODE_TOOLS: NODE_TOOLS, NODE_SAFETY: NODE_SAFETY}",
        'ROUTE_TARGETS = {NODE_TOOLS: NODE_TOOLS, NODE_SAFETY: "__end__"}',
        "tests/kernel/test_kernel_graph_shape.py::test_safety_is_the_only_exit",
    ),
    (
        "内核里多出一个业务节点",
        KERNEL_DIR / "graph.py",
        '    g.add_node(NODE_SAFETY, safety_node)\n',
        '    g.add_node(NODE_SAFETY, safety_node)\n    g.add_node("pre_retrieve", agent_node)\n',
        "tests/kernel/test_kernel_graph_shape.py::test_graph_has_exactly_three_business_nodes",
    ),
    (
        "安全参数进了工具的 args_schema",
        KERNEL_DIR / "tools.py",
        "    query: str = Field(description=\"要检索的问题或关键词（用用户的原话，不要改写）\")",
        "    query: str = Field(description=\"要检索的问题或关键词（用用户的原话，不要改写）\")\n"
        "    permitted_doc_ids: list[str] | None = Field(default=None)",
        "tests/kernel/test_kernel_tools_contract.py::test_no_tool_exposes_security_parameters",
    ),
    (
        "常驻条款不再被保证（合规层不补条款）",
        KERNEL_DIR / "safety.py",
        "    for notice in safety.always_notices:\n"
        "        if not _contains(text, notice.text):\n"
        "            text = _append(text, notice.text)\n"
        "            result.added_notice_ids.append(notice.id)\n"
        "            checks[\"notice_added\"] = True\n",
        "    for notice in safety.always_notices:\n"
        "        pass\n",
        "tests/kernel/test_kernel_compliance.py::test_always_notice_is_appended_to_every_answer",
    ),
    (
        "脱敏规则不生效（答案原样返回）",
        KERNEL_DIR / "safety.py",
        "    masked = rules.apply(text)\n",
        "    masked = text\n",
        "tests/kernel/test_kernel_compliance.py::test_sensitive_number_is_masked_and_explained",
    ),
    (
        "条款幂等被破坏（每次过闸都追加）",
        KERNEL_DIR / "safety.py",
        "    needle = text.strip()\n"
        "    if not needle:\n"
        "        return False\n"
        "    return needle in answer\n",
        "    needle = text.strip()\n"
        "    if not needle:\n"
        "        return False\n"
        "    return False\n",
        "tests/kernel/test_kernel_compliance.py::test_compliance_is_idempotent_across_repeated_passes",
    ),
    (
        "状态里出现未声明的键（节点返回了 schema 之外的键）",
        KERNEL_DIR / "graph.py",
        '    result: dict = {\n        "messages": new_messages,\n',
        '    result: dict = {\n        "messages": new_messages,\n        "undeclared_key": 1,\n',
        "tests/kernel/test_kernel_state_keys.py::test_kernel_state_updates_only_use_declared_keys",
    ),
    (
        "内核里出现领域字面量",
        KERNEL_DIR / "prompt.py",
        "TOOL_GUIDE = \"\"\"\\\n",
        "TOOL_GUIDE = \"\"\"\\\n支付网关\n",
        "tests/kernel/test_kernel_no_domain_literals.py::test_no_domain_literals_in_product_code",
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


def main() -> int:
    failures: list[str] = []
    print("=" * 72)
    print("内核守卫自证红探针（每条守卫都必须真的变红一次）")
    print("=" * 72)

    for name, path, old, new, test_path in MUTATIONS:
        original = path.read_text(encoding="utf-8")
        if old not in original:
            failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {path}")
            print(f"[SKIP] {name} —— 锚点没找到")
            continue
        try:
            path.write_text(original.replace(old, new, 1), encoding="utf-8")
            code, out = _run(test_path)
        finally:
            path.write_text(original, encoding="utf-8")

        if code == 0:
            failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
            print(f"[FAIL] {name} —— 守卫仍然绿")
            print(out[-1500:])
        else:
            print(f"[RED ] {name} → {test_path}")
            tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
            for ln in tail:
                print(f"       {ln}")

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(MUTATIONS)} 条内核守卫全部成功变红过一次（变异已还原）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
