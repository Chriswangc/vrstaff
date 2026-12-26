#!/usr/bin/env python
"""S4 中心型多智能体编排守卫的**自证红**探针。

纪律：每条新守卫必须证明自己能红（退出码 4 = 没跑到 = 失败；exit 0 = 守卫生效）。

在**隔离副本**里逐一变异产品代码，跑对应守卫用例必须失败（红因可读），
副本用完即删，不碰工作区：

  1. 委派预算不再检查深度上限；
  2. 委派预算不再检查白名单；
  3. 委派预算不再检查次数/墙钟；
  4. 工具裁剪忽略智能体声明（专家拿到主管全部 server）；
  5. tools 节点不再解析 `[DISPATCH]`（委派链路断线）；
  6. 委派 SSE agent 事件 phase 改名（start 不可识别）；
  7. `run_subagent` 不再传 delegation_depth=1；
  8. `run_subagent` 的 trace span_meta 丢掉 parent_agent / 深度；
  9. 子运行线程 id 不再带 `:agent_id` 段；
  10. 专家也会绑 `dispatch_to_agent`（深度上限 1 的可见性兜底失效）；
  11. `_dispatch_to_agent` 不再校验白名单；
  12. `GET /api/agents` 能力视图的 tools 规格读空（静默为空回归）；
  13. 无人值守（task_id / ask_user_enabled=False）仍绑 `ask_user`。

用法：
    python backend/scripts/dev/probe_orchestration_red.py
退出码：0 = 每条变异都成功变红过一次。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

GUARD = "tests/test_multi_agent.py"

MUTATIONS = [
    (
        "预算不检查深度上限",
        "backend/app/agent/orchestration/budget.py",
        [("    if depth >= MAX_DELEGATION_DEPTH:", "    if False and depth >= MAX_DELEGATION_DEPTH:")],
        f"{GUARD}::TestDispatchBudget::test_depth_limit_is_checked_first",
    ),
    (
        "预算不检查白名单",
        "backend/app/agent/orchestration/budget.py",
        [("    if target_id not in tuple(whitelist):", "    if False and target_id not in tuple(whitelist):")],
        f"{GUARD}::TestDispatchBudget::test_missing_and_non_whitelisted_target_rejected",
    ),
    (
        "预算不检查次数/墙钟",
        "backend/app/agent/orchestration/budget.py",
        [
            (
                "    if b.exhausted(used=used, elapsed_seconds=elapsed_seconds):",
                "    if False and b.exhausted(used=used, elapsed_seconds=elapsed_seconds):",
            )
        ],
        f"{GUARD}::TestDispatchBudget::test_count_and_wall_clock_budget",
    ),
    (
        "工具裁剪忽略智能体声明",
        "backend/app/agent/tools/toolbinding.py",
        [
            (
                "    return tuple(sid for sid in agent.tools if sid in declared)",
                "    return tuple(s.id for s in pack.mcp_servers)",
            )
        ],
        f"{GUARD}::TestRunAgentIdentity::test_specialist_tool_subset_excludes_dispatch_and_write_ops",
    ),
    (
        "tools 节点不再解析 [DISPATCH]",
        "backend/app/agent/kernel/graph.py",
        [
            (
                '        if name == "dispatch_to_agent" and isinstance(content, str) and content.startswith("[DISPATCH]"):',
                '        if False and name == "dispatch_to_agent" and isinstance(content, str) and content.startswith("[DISPATCH]"):',
            )
        ],
        f"{GUARD}::TestDispatchEndToEnd::test_supervisor_delegates_and_child_output_passes_own_safety",
    ),
    (
        "委派 SSE 事件 phase 改名",
        "backend/app/agent/kernel/graph.py",
        [('                    "phase": "start",', '                    "phase": "begin",')],
        f"{GUARD}::TestDispatchEndToEnd::test_supervisor_delegates_and_child_output_passes_own_safety",
    ),
    (
        "子运行不再传 delegation_depth=1",
        "backend/app/agent/orchestration/runtime.py",
        [("        delegation_depth=1,\n", "        delegation_depth=0,\n")],
        f"{GUARD}::TestRunSubagentTrace::test_span_meta_carries_agent_hierarchy_and_thread_id",
    ),
    (
        "trace span_meta 丢掉父子层级",
        "backend/app/agent/orchestration/runtime.py",
        [
            (
                '                        "parent_agent": parent_agent_id,\n'
                '                        "delegation_depth": 1,',
                '                        "parent_agent": "",\n'
                '                        "delegation_depth": 0,',
            )
        ],
        f"{GUARD}::TestRunSubagentTrace::test_span_meta_carries_agent_hierarchy_and_thread_id",
    ),
    (
        "线程 id 不再带 agent 段",
        "backend/app/agent/orchestration/runtime.py",
        [('    return f"{base}:{agent_id}"', "    return base")],
        f"{GUARD}::TestRunSubagentTrace::test_span_meta_carries_agent_hierarchy_and_thread_id",
    ),
    (
        "专家也绑 dispatch_to_agent",
        "backend/app/agent/tools/builtin.py",
        [
            (
                "    if (\n"
                "        agent is not None\n"
                '        and getattr(agent, "role", "") == "supervisor"\n'
                '        and getattr(agent, "can_dispatch", ())\n'
                "        and ctx.delegation_depth < 1\n"
                "    ):",
                "    if (\n"
                "        agent is not None\n"
                "        and True\n"
                "        and True\n"
                "        and True\n"
                "    ):",
            )
        ],
        f"{GUARD}::TestRunAgentIdentity::test_specialist_tool_subset_excludes_dispatch_and_write_ops",
    ),
    (
        "_dispatch_to_agent 不校验白名单",
        "backend/app/agent/tools/builtin.py",
        [
            (
                "    if target_id not in allowed:",
                "    if False and target_id not in allowed:",
            )
        ],
        f"{GUARD}::TestDispatchEndToEnd::test_verifier_tool_guard_unit_rules",
    ),
    (
        "名册能力视图的 tools 规格读空",
        "backend/app/modules/tasks/router.py",
        [
            (
                '                specs = getattr(binding, "tool_specs", None) or {}',
                "                specs = {}",
            )
        ],
        f"{GUARD}::TestAgentsRosterApi::test_roster_and_capabilities_are_pack_derived",
    ),
    (
        "无人值守仍绑 ask_user",
        "backend/app/agent/kernel/graph.py",
        [
            (
                '        ask_user_enabled=bool(opts.ask_user_enabled and not state.get("task_id")),',
                "        ask_user_enabled=True,",
            )
        ],
        f"{GUARD}::TestRunAgentIdentity::test_unattended_run_does_not_bind_ask_user",
    ),
]


def _make_copy() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="s4_orchestration_red_"))
    shutil.copytree(
        BACKEND_ROOT / "app",
        tmp / "backend" / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        BACKEND_ROOT / "tests",
        tmp / "backend" / "tests",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copy2(BACKEND_ROOT / "alembic.ini", tmp / "backend" / "alembic.ini")
    shutil.copytree(
        BACKEND_ROOT / "alembic",
        tmp / "backend" / "alembic",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        REPO_ROOT / "packs" / "equipment_ops",
        tmp / "packs" / "equipment_ops",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return tmp


def _run(node: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            node,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            "--tb=line",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def main() -> int:
    failures: list[str] = []
    for name, target, replacements, node in MUTATIONS:
        tmp = _make_copy()
        try:
            path = tmp / target
            text = path.read_text(encoding="utf-8")
            hit = True
            for old, new in replacements:
                if old not in text:
                    failures.append(f"{name}: 锚点未命中: {old[:70]!r}")
                    hit = False
                    break
                text = text.replace(old, new, 1)
            if not hit:
                continue
            path.write_bytes(text.encode("utf-8"))
            code, out = _run(node, tmp / "backend")
            if code == 0:
                failures.append(f"{name}: 守卫没有变红（exit=0）\n{out[-400:]}")
            elif code == 4:
                failures.append(f"{name}: 假红（exit=4 no tests ran）: {out[-300:]}")
            else:
                first_fail = next(
                    (ln for ln in out.splitlines() if ln.startswith("FAILED") or "Error" in ln),
                    out[-160:],
                )
                print(f"[OK] {name} → 守卫变红 (exit={code}) :: {first_fail[:140]}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        for f in failures:
            print(f"[FAIL] {f}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
