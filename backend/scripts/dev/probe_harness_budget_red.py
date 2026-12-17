#!/usr/bin/env python
"""「harness 纯函数内核」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
harness 这一层最容易「看起来在守」：
  · 预算触顶判据被改成永远通过 ⇒ 任务卡死/打转都不报；
  · 续跑点算错（跳到下一步）⇒ 崩溃重启后**静默跳过**一步；
  · 验收的「重做一次」被架空 ⇒ 不通过的任务被当成通过；
  · 审批「批准」按拒绝处理 ⇒ 批完的动作永远不重入；
  · 初始化器的校验被放宽 ⇒ 没有验收标准的计划也被收下。
这些**都不会自己报错** ⇒ 只会让「harness 有预算、有续跑」变成一句空话。

本脚本对**真实产品代码**（`app/agent/tasks/harness.py`）做变异：改 → 跑守卫 → 必须变红 → 还原。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` 到临时目录，
    在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_harness_budget_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。

⚠️ 两种模式都要**串行**跑。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

TARGET_FILE = "tests/tasks/test_harness_budget_guard.py"
HARNESS_REL = "app/agent/tasks/harness.py"


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试（Windows 上偶发 OSError 22）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _restore(path: Path, original: bytes, mutated: bytes) -> str | None:
    """把产品文件还原成 `original`; 返回一条告警文案（None = 干净还原）。"""
    current = path.read_bytes()
    if current == original:
        return None
    if current != mutated:
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


#: 每条变异：(名称, 目标相对路径, [(原文, 替换), ...], 期望变红的用例)
MUTATIONS = [
    (
        "工具调用触顶判据被架空",
        HARNESS_REL,
        [(
            "    if tool_calls > budget.max_tool_calls:\n",
            "    if False:  # 变异: 工具调用触顶不再判失败\n",
        )],
        "TestBudgetCeiling::test_tool_call_ceiling_is_explicit_and_named",
    ),
    (
        "时长触顶判据被架空",
        HARNESS_REL,
        [(
            "    if elapsed_seconds > budget.max_seconds:\n",
            "    if False:  # 变异: 时长触顶不再判失败\n",
        )],
        "TestBudgetCeiling::test_duration_ceiling_is_explicit_and_named",
    ),
    (
        "步数上限被放宽",
        HARNESS_REL,
        [(
            "MAX_STEPS = 10\n",
            "MAX_STEPS = 999  # 变异: 步数上限被放宽\n",
        )],
        "TestBudgetCeiling::test_step_ceiling_is_explicit_and_named",
    ),
    (
        "续跑点算错（只找失败的步）",
        HARNESS_REL,
        [(
            "        if s.status != STEP_PASSED:\n",
            "        if s.status == STEP_FAILED:  # 变异: 续跑点算错\n",
        )],
        "TestResume::test_resume_picks_first_unfinished_step",
    ),
    (
        "验收的「重做一次」被架空",
        HARNESS_REL,
        [(
            "    if not retry_used:\n",
            "    if True:  # 变异: 重做次数被忽略\n",
        )],
        "TestAcceptance::test_second_failure_fails_the_step",
    ),
    (
        "审批「批准」被当成拒绝",
        HARNESS_REL,
        [(
            '    if decision == "approved":\n',
            "    if False:  # 变异: 批准被当成拒绝\n",
        )],
        "TestApprovalBranch::test_approved_reenters_current_step",
    ),
    (
        "初始化器不再要求非空验收标准",
        HARNESS_REL,
        [(
            "        if not acceptance:\n",
            "        if False:  # 变异: 验收标准不再必填\n",
        )],
        "TestPlanValidation::test_empty_acceptance_is_rejected",
    ),
    (
        "步骤状态白名单被架空",
        HARNESS_REL,
        [(
            "        if status not in STEP_STATUSES:\n",
            "        if False:  # 变异: 未知状态被静默收下\n",
        )],
        "TestPlanValidation::test_unknown_step_status_is_rejected",
    ),
    (
        "步骤序号重复不被拒绝",
        HARNESS_REL,
        [(
            "    if duplicates:\n",
            "    if False:  # 变异: 重复序号被静默收下\n",
        )],
        "TestPlanValidation::test_duplicate_step_index_is_rejected",
    ),
    (
        "步骤序号乱序不被拒绝",
        HARNESS_REL,
        [(
            "    if indices != sorted(indices):\n",
            "    if False:  # 变异: 乱序序号被静默收下\n",
        )],
        "TestPlanValidation::test_out_of_order_step_index_is_rejected",
    ),
]


def _run(test_nodeid: str, cwd: Path, guard_file: str) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{guard_file}::{test_nodeid}",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的仓库到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice3_harness_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    return tmp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-place", action="store_true", help="就地变异（默认隔离副本）")
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异")
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    concurrent: list[str] = []
    print("=" * 72)
    print("「harness 纯函数内核」守卫 自证红探针")
    print(f"模式: {'就地变异' if args.in_place else '隔离副本'}")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.in_place:
        root = BACKEND_ROOT
        cwd = BACKEND_ROOT
    else:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"
        cwd = root

    try:
        for name, rel_path, edits, case in mutations:
            path = root / rel_path
            original = path.read_bytes()
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel_path}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(path, mutated)
                code, out = _run(case, cwd, TARGET_FILE)
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)

            # ⚠️ pytest 退出码 4 = no tests ran ⇒ 那是「没跑到」，不是「红」。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1200:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1200:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if root == BACKEND_ROOT:
        print("ℹ️ 就地模式：产品文件已按**字节**还原（若下方有告警，请人工核对）")
    else:
        print("ℹ️ 隔离模式：工作树**一个字节都没动** ⇒ 跳过收尾自检")

    print()
    print("=" * 72)
    if concurrent:
        print(f"⚠️  {len(concurrent)} 个文件在探针运行期间被外部改动 ⇒ 已跳过还原:")
        for c in concurrent:
            print(f"   - {c}")
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「harness 纯函数内核」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
