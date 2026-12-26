#!/usr/bin/env python
"""S4 三处校验（领域闸 / 出口校验 / 执行后复核）守卫的**自证红**探针。

纪律：每条新守卫必须证明自己能红（退出码 4 = 没跑到 = 失败；exit 0 = 守卫生效）。

在**隔离副本**里逐一变异产品代码，跑对应守卫用例必须失败（并核对**红因**不是
"没跑到"），失败后还原副本（副本用完即删，不碰工作区）：

  1. 领域闸跳过契约规则判定 ⇒ 超温 set_load 不再被 `domain:` 拒绝；
  2. 领域闸跳过控制层联锁 ⇒ 约束允许的动作也不被 INTERLOCKED 拦；
  3. 领域闸不再拦截空动作 id ⇒ 未声明动作的写操作被放行；
  4. 出口校验不再核对数值依据 ⇒ 无依据读数不被标记 numeric_mismatch；
  5. 出口校验不再做高风险证据降级 ⇒ 缺证据的高风险结论不被降级；
  6. 执行后复核把 mismatch 当 ok ⇒ 状态不符不升级任务；
  7. 崩溃恢复对账不再排除已有事件 ⇒ 对账不幂等；
  8. 任务升级恒返回 False ⇒ mismatch 不把任务置 FAILED；
  9. ActionBus 不写复核事件 ⇒ 复核结果不落 `ops.verification_events`；
  10. ActionBus 跳过领域闸 ⇒ 写操作不再走 `domain:` 拒绝；
  11. ActionBus 把 INTERLOCKED 并进 DENIED ⇒ 联锁状态不可区分。

用法：
    python backend/scripts/dev/probe_validation_red.py
退出码：0 = 每条变异都成功变红过一次（且红因可读）。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

GUARD_GATE = "tests/test_action_gate.py"
GUARD_OUTPUT = "tests/test_output_check.py"
GUARD_POST = "tests/test_post_check.py"

MUTATIONS = [
    (
        "领域闸跳过契约规则判定",
        "backend/app/agent/validation/action_gate.py",
        [
            (
                "    if not verdict.allow or mech_blocking:",
                "    if False and (not verdict.allow or mech_blocking):",
            )
        ],
        f"{GUARD_GATE}::TestContractRuleGate::test_over_temp_denies_set_load_with_constraint_and_evidence",
    ),
    (
        "领域闸跳过控制层联锁",
        "backend/app/agent/validation/action_gate.py",
        [
            (
                '    if ctrl.status == "INTERLOCKED":',
                '    if False and ctrl.status == "INTERLOCKED":',
            )
        ],
        f"{GUARD_GATE}::TestControlInterlockLayer::test_interlock_rejects_even_when_constraints_allow",
    ),
    (
        "领域闸不拦截空动作 id",
        "backend/app/agent/validation/action_gate.py",
        [("    if not normalized_id:", "    if False and not normalized_id:")],
        f"{GUARD_GATE}::TestFailClosed::test_missing_action_id_is_denied",
    ),
    (
        "出口校验不再核对数值依据",
        "backend/app/agent/validation/output_check.py",
        [
            (
                "            if not any(abs(value - k) < 0.05 for k in known_numbers):",
                "            if False:",
            )
        ],
        f"{GUARD_OUTPUT}::TestNumericClaims::test_ungrounded_reading_appends_data_notice",
    ),
    (
        "出口校验不再做高风险证据降级",
        "backend/app/agent/validation/output_check.py",
        [
            (
                "            if not has_citation and not has_evidence:",
                "            if False:",
            )
        ],
        f"{GUARD_OUTPUT}::TestHighRiskConclusion::test_risky_action_without_evidence_is_downgraded",
    ),
    (
        "执行后复核把 mismatch 当 ok",
        "backend/app/agent/validation/post_check.py",
        [
            (
                "    else:\n        verdict = VERDICT_MISMATCH",
                "    else:\n        verdict = VERDICT_OK",
            )
        ],
        f"{GUARD_POST}::TestRunPostCheckVerdicts::test_mismatch_when_actual_differs",
    ),
    (
        "对账不再排除已有复核事件（不幂等）",
        "backend/app/agent/validation/post_check.py",
        [
            (
                '        "AND NOT EXISTS (SELECT 1 FROM ops.verification_events v "\n'
                '        "WHERE v.action_id = a.id::text) "\n',
                "",
            )
        ],
        f"{GUARD_POST}::TestReconcileVerifications::test_backfills_missing_event_and_is_idempotent",
    ),
    (
        "任务升级恒返回 False（mismatch 不升级任务）",
        "backend/app/agent/validation/post_check.py",
        [
            (
                "        return bool(\n"
                "            repo.compare_and_set_status(\n"
                '                task_id, from_status=current, to_status="FAILED", actor="post_check", reason=reason\n'
                "            )\n"
                "        )",
                "        return False  # probe mutation",
            )
        ],
        f"{GUARD_POST}::TestVerificationEvents::test_mismatch_recorded_makes_task_failed",
    ),
    (
        "ActionBus 不写复核事件",
        "backend/app/agent/actions/bus.py",
        [
            (
                '        if verdict and verdict != "skipped" and outcome.action_id is not None:',
                '        if False and verdict and verdict != "skipped" and outcome.action_id is not None:',
            )
        ],
        f"{GUARD_POST}::TestActionBusPostCheckIntegration::test_ok_path_records_event_and_attaches_verdict",
    ),
    (
        "ActionBus 跳过领域闸",
        "backend/app/agent/actions/bus.py",
        [
            (
                "        if req.action_id:\n            decision = self._domain_gate(req.action_id, req.args)",
                "        if False and req.action_id:\n            decision = self._domain_gate(req.action_id, req.args)",
            )
        ],
        f"{GUARD_POST}::TestActionBusPostCheckIntegration::test_domain_gate_denied_skips_execution_and_verification",
    ),
    (
        "ActionBus 把 INTERLOCKED 并进 DENIED",
        "backend/app/agent/actions/bus.py",
        [
            (
                "                gate_status = (\n"
                "                    STATUS_INTERLOCKED\n"
                '                    if decision.status == "INTERLOCKED"\n'
                "                    else STATUS_DENIED\n"
                "                )",
                "                gate_status = STATUS_DENIED",
            )
        ],
        f"{GUARD_POST}::TestActionBusPostCheckIntegration::test_interlock_status_is_distinct_from_denied",
    ),
]


def _make_copy() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="s4_validation_red_"))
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
