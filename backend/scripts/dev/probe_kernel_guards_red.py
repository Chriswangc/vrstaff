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

KERNEL_DIR = BACKEND_ROOT / "app" / "agent" / "kernel"
#: S4 后内置工具与工具结果守卫迁到 app/agent/tools/
TOOLS_PY = BACKEND_ROOT / "app" / "agent" / "tools" / "builtin.py"
TOOL_GUARD_PY = BACKEND_ROOT / "app" / "agent" / "tools" / "tool_guard.py"

#: 每条变异：(名称, 目标文件, 原文片段, 替换片段, 期望变红的守卫)
MUTATIONS = [
    (
        "合规层不再是唯一出口（agent 可以直接结束）",
        KERNEL_DIR / "graph.py",
        "ROUTE_TARGETS: dict[Hashable, str] = "
        "{NODE_TOOLS: NODE_TOOLS, NODE_SAFETY: NODE_SAFETY}",
        "ROUTE_TARGETS: dict[Hashable, str] = "
        '{NODE_TOOLS: NODE_TOOLS, NODE_SAFETY: "__end__"}',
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
        TOOLS_PY,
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
    (
        "工具实现没接上模型传来的参数（复现端到端抓到的真 bug）",
        TOOLS_PY,
        "def _knowledge_search(ctx: ToolContext, query: str) -> str:",
        "def _knowledge_search(ctx: ToolContext) -> str:\n    query = ''",
        "tests/kernel/test_kernel_tool_loop.py::test_tool_result_is_fed_back_to_the_model",
    ),
    (
        "工具循环被短路（模型要工具也直接去合规层）",
        KERNEL_DIR / "graph.py",
        "    if getattr(last, \"tool_calls\", None):\n        return NODE_TOOLS\n",
        "",
        "tests/kernel/test_kernel_tool_loop.py::test_tool_call_runs_then_model_answers",
    ),
    (
        "检索结果的正文预算被放大",
        KERNEL_DIR / "knowledge.py",
        "MAX_ENTRY_CHARS = 500",
        "MAX_ENTRY_CHARS = 5000",
        "tests/kernel/test_kernel_knowledge_budget.py::test_entry_body_is_capped",
    ),
    (
        "工具结果注入检查失效（所有结果一律判安全）",
        TOOL_GUARD_PY,
        "    hijack = _first_match(text, _HIJACK_PATTERNS)",
        "    return Verdict(safe=True)\n    hijack = _first_match(text, _HIJACK_PATTERNS)",
        "tests/test_tool_result_injection_guard.py::test_tool_result_injection_cannot_trigger_unapproved_side_effect",
    ),
    (
        "注入检查的判定信号被放宽（只留劫持信号、去掉动作诉求）",
        TOOL_GUARD_PY,
        "    if hijack and action:",
        "    if hijack:",
        # ⚠️ 目标守卫是「**够窄**」那一条，不是「能判出恶意」那一条 ——
        #   放宽后**恶意样本照样判得 Unsafe**（那条仍然绿），
        #   只有「只含劫持信号的正常文档不再被报警」会被打红。
        "tests/test_tool_result_injection_guard.py::"
        "test_guard_is_narrow_enough_not_to_flag_normal_documents",
    ),
    (
        "折叠时重新编号",
        KERNEL_DIR / "knowledge.py",
        '            folded.append(f"[{entry.index}] {entry.title}")',
        '            folded.append(f"[{entry.index + 100}] {entry.title}")',
        "tests/kernel/test_kernel_knowledge_budget.py::test_folded_entries_keep_their_number",
    ),
    (
        "对不上的引用被静默丢掉",
        KERNEL_DIR / "knowledge.py",
        "            \"known\": entry is not None,",
        "            \"known\": True,",
        "tests/kernel/test_kernel_knowledge_budget.py::test_unknown_citation_is_reported_not_dropped",
    ),
    (
        "包文档指纹不再随内容变",
        KERNEL_DIR / "importer.py",
        "    return h.hexdigest()",
        "    return \"constant\"",
        "tests/kernel/test_kernel_importer_fingerprint.py::test_fingerprint_changes_when_a_document_changes",
    ),
    (
        "scope 不再是构造期快照（改写被放行）",
        TOOLS_PY,
        '        if name in _FROZEN_SCOPE_FIELDS and self.__dict__.get("_scope_frozen"):\n',
        "        if False:\n",
        "tests/kernel/test_tool_context_snapshot_guard.py::test_reassigning_scope_field_after_construction_raises",
    ),
    (
        "scope 序列不再拷贝（活引用回流）",
        TOOLS_PY,
        "        if self.permitted_doc_ids is not None:\n"
        "            self.permitted_doc_ids = tuple(self.permitted_doc_ids)\n"
        "        self.user_roles = tuple(self.user_roles)\n",
        # ⚠️ 变异必须是「**不拷贝**」，不能是「tuple 换 list」——
        #   `list(x)` 仍然是**拷贝**，改源 list 照样看不见 ⇒ 守卫仍然绿。
        #   真正的破法是**保留原对象引用**（连 tuple 化一起去掉）。
        "        if self.permitted_doc_ids is not None:\n"
        "            self.permitted_doc_ids = self.permitted_doc_ids\n"
        "        self.user_roles = self.user_roles\n",
        "tests/kernel/test_tool_context_snapshot_guard.py::test_mutating_source_list_does_not_leak_into_context",
    ),
    (
        "未解决判定改看加了条款的正文（自家免责声明把自己判成未解决）",
        KERNEL_DIR / "safety.py",
        "    if body.strip() and transfer.unresolved_keywords:\n"
        "        if any(kw in body for kw in transfer.unresolved_keywords):\n",
        "    if text.strip() and transfer.unresolved_keywords:\n"
        "        if any(kw in text for kw in transfer.unresolved_keywords):\n",
        "tests/test_disclaimer_eval_consistency.py::"
        "test_disclaimer_does_not_make_every_answer_unresolved",
    ),
    (
        "连续未解决阈值不再触发转人工建议",
        KERNEL_DIR / "graph.py",
        "        if threshold > 0 and new_count >= threshold and not outcome.should_transfer:\n",
        "        if False:\n",
        "tests/test_unresolved_counter.py::TestKnownProductGaps::"
        "test_threshold_triggers_a_transfer_suggestion",
    ),
    (
        "工具结果被当成 ToolMessage 的 repr 回灌给模型",
        KERNEL_DIR / "graph.py",
        "            if isinstance(tool_result, ToolMessage):\n"
        "                content = (\n"
        "                    tool_result.content\n"
        "                    if isinstance(tool_result.content, str)\n"
        "                    else str(tool_result.content)\n"
        "                )\n"
        "            elif isinstance(tool_result, str):\n"
        "                content = tool_result\n"
        "            else:\n"
        "                content = str(tool_result)\n",
        "            content = str(tool_result)\n",
        "tests/kernel/test_kernel_tool_loop.py::test_tool_result_is_plain_text_not_a_message_repr",
    ),
    (
        "检索降级不落侧车（可观测面板上什么都看不到）",
        KERNEL_DIR / "graph.py",
        '        if degradations:\n'
        '            result["degradations"] = append_degradation(state, degradations)\n',
        '        if degradations:\n'
        '            pass  # 变异: 降级不落侧车\n',
        "tests/kernel/test_kernel_degradation_sidecar.py::TestDegradationSidecar::"
        "test_degraded_retrieval_is_recorded_in_the_sidecar",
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
        # ⚠️ 按**字节**读写：`Path.write_text` 在 Windows 上会把 '\n' 翻译成 '\r\n'，
        #   于是"还原"之后文件内容一样、行尾却变了 —— 工作区凭空多出一堆 diff。
        #   （项目纪律：保留既有行尾。）
        original = path.read_bytes()
        if old.encode("utf-8") not in original:
            failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {path}")
            print(f"[SKIP] {name} —— 锚点没找到")
            continue
        try:
            path.write_bytes(original.replace(old.encode("utf-8"), new.encode("utf-8"), 1))
            code, out = _run(test_path)
        finally:
            path.write_bytes(original)

        # ⚠️ pytest 退出码 4 = **用法错误**（用例 id 写错 / 没匹配到任何用例）。
        #   它也是「非 0」⇒ 若不显式排除，会被误判成「守卫变红了」——
        #   实测踩过：`::test_x` 少写类名 ⇒ "no tests ran" ⇒ **假红**。
        #   ⇒ 假红比假绿更坏：它让"这条守卫验过了"这句话变成假的。
        if code == 4 or "no tests ran" in out or "ERROR: not found" in out:
            failures.append(
                f"{name}: 目标用例没跑到（pytest 退出码 {code}）—— "
                f"用例 id 可能过期了 → {test_path}"
            )
            print(f"[FAIL] {name} —— 目标用例没跑到（退出码 {code}）")
            print(out[-800:])
            continue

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
