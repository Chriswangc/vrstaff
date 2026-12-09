#!/usr/bin/env python
"""「自定义工作流模式」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
工作流模式最容易「看起来在守」：
  · 工作流模式**偷偷**又去调了初始化器 ⇒ 用户以为"按我写的步骤跑"，其实步骤是模型现编的；
  · 建任务时**不落快照** ⇒ 之后编辑工作流，已建任务的步骤悄悄变了；
  · **不校验**工作流是否停用 ⇒ 停用的流程照样被新任务选中；
  · 写工作流**不校验权限** ⇒ 没有 `workflow:manage` 的人也能改流程；
  · **跳过定义校验** ⇒ 空验收标准的步骤存得进去，跑起来才炸；
  · 执行说明**不进**工作者提示词 ⇒ 用户写的"怎么做"被丢掉；
  · 删除保护被摘掉 ⇒ 被引用的工作流被硬删，审计链断掉；
  · 包隔离失效 ⇒ 别的包的工作流漏进当前包。

这些**都不会自己报错** —— 症状是「界面看着对，行为悄悄不对」。

本脚本对**真实产品代码**做变异：改 → 跑守卫 → 必须变红 → 还原。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到临时目录，
    在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_workflow_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/tasks/test_workflow_guard.py"
WORKFLOW_REL = "app/tasks/workflow.py"
HARNESS_RUN_REL = "app/tasks/harness_run.py"
HARNESS_LLM_REL = "app/tasks/harness_llm.py"
REPO_PY_REL = "app/tasks/repo.py"
API_TASKS_REL = "app/api/tasks.py"
API_WORKFLOWS_REL = "app/api/workflows.py"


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
        "工作流模式偷偷又去调初始化器",
        HARNESS_RUN_REL,
        [(
            '    if (task.get("workflow_id") or "").strip():\n'
            "        return _plan_from_workflow(task, actor=actor)\n",
            "    if False:  # 变异: 工作流模式也去调初始化器\n"
            "        return _plan_from_workflow(task, actor=actor)\n",
        )],
        "TestWorkflowModeRun::test_initializer_is_never_called",
    ),
    (
        "建任务时不落快照",
        REPO_PY_REL,
        [(
            '                workflow_snapshot_json or "",\n',
            '                "",  # 变异: 快照不落库\n',
        )],
        "TestCreateTaskWithWorkflow::test_task_carries_the_frozen_snapshot",
    ),
    (
        "编辑工作流时顺手改写已建任务的快照",
        REPO_PY_REL,
        [(
            '        cur = conn.execute(\n'
            '            """\n'
            "            UPDATE workflows\n"
            "               SET name = ?, description = ?, steps_json = ?, default_employee_id = ?,\n",
            '        conn.execute(\n'
            '            "UPDATE tasks SET workflow_snapshot_json = ? WHERE workflow_id = ?",\n'
            '            (json.dumps({"steps": [{"index": 1, "title": "改写后的标题", '
            '"acceptance": "x"}]}), workflow_id),\n'
            '        )\n'
            '        conn.commit()\n'
            "        cur = conn.execute(\n"
            '            """\n'
            "            UPDATE workflows\n"
            "               SET name = ?, description = ?, steps_json = ?, default_employee_id = ?,\n",
        )],
        "TestSnapshot::test_task_snapshot_is_independent_of_later_edits",
    ),
    (
        "不校验工作流是否已停用",
        API_TASKS_REL,
        [(
            '    if not row.get("active"):\n',
            "    if False:  # 变异: 停用的工作流也能建任务\n",
        )],
        "TestCreateTaskWithWorkflow::test_disabled_workflow_is_refused",
    ),
    (
        "写工作流不校验权限",
        API_WORKFLOWS_REL,
        [(
            'Depends(require_permission("workflow:manage"))',
            'Depends(require_permission("task:read"))  # 变异: 权限被摘掉',
        )],
        "TestWorkflowApi::test_create_requires_workflow_manage",
    ),
    (
        "跳过工作流定义校验",
        WORKFLOW_REL,
        [(
            "    if problems or plan is None:\n        return None, problems\n",
            "    if False:  # 变异: 定义校验被跳过\n        return None, problems\n",
        )],
        "TestDefinitionValidation::test_empty_acceptance_is_rejected",
    ),
    (
        "执行说明不进工作者提示词",
        HARNESS_LLM_REL,
        [(
            "    return f\"本步执行说明：{text or '(无)'}\"\n",
            '    return "本步执行说明：(无)"  # 变异: 丢掉执行说明\n',
        )],
        "TestWorkerPrompt::test_current_step_instructions_reach_the_worker",
    ),
    (
        "删除保护被摘掉",
        API_WORKFLOWS_REL,
        [(
            "    if used:\n",
            "    if False:  # 变异: 引用保护被摘掉\n",
        )],
        "TestWorkflowApi::test_delete_is_protected_once_referenced",
    ),
    (
        "包隔离失效",
        API_WORKFLOWS_REL,
        [(
            "    pack_id = _active_pack_id()\n    rows = repo.list_workflows(pack_id)\n",
            '    pack_id = ""  # 变异: 包隔离失效\n    rows = repo.list_workflows(pack_id)\n',
        )],
        "TestWorkflowApi::test_list_is_scoped_to_the_active_pack",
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
    tmp = Path(tempfile.mkdtemp(prefix="workflow_probe_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    # ⭐ packs/ 也要复制: 领域包是**当前激活包**的来源,
    #   隔离副本里没有它 ⇒ 任务运行的岗位解析会炸（那是假红, 不是真红）。
    packs_src = REPO_ROOT / "packs"
    if packs_src.is_dir():
        shutil.copytree(
            packs_src,
            tmp / "packs",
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
    print("「自定义工作流模式」守卫 自证红探针")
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
    print(f"✅ {len(mutations)} 条「自定义工作流模式」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
