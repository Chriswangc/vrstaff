#!/usr/bin/env python
"""「harness 作用域与身份」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
这一层最容易「看起来在守」：
  · 任务作用域绑成 `conversation:` 前缀 ⇒ 审批单挂到不存在的任务上；
  · 任务作用域不带 step_index ⇒ 幂等键与重入落点全错；
  · 身份上下文少一个字段 ⇒ 检索范围或审计悄悄空掉；
  · 权限层失败不降级 ⇒ 一条异常把整条任务链路炸掉。
这些**都不会自己报错** —— 症状是「审批批了但任务不动」或「检索结果怪怪的」。

本脚本对**真实产品代码**（`app/agent/actions/task.py`、`app/agent/tasks/task_context.py`）
做变异：改 → 跑守卫 → 必须变红 → 还原。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` 到临时目录，
    在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_harness_scope_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/tasks/test_harness_scope_guard.py"
TASK_SCOPE_REL = "app/agent/actions/task.py"
TASK_CONTEXT_REL = "app/agent/tasks/task_context.py"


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
        "任务作用域绑成会话前缀",
        TASK_SCOPE_REL,
        [(
            "        task_id=task_id,\n",
            '        task_id=f"conversation:{task_id}",  # 变异: 用会话前缀\n',
        )],
        "TestTaskActionScope::test_task_scope_is_not_the_conversation_scope",
    ),
    (
        "任务作用域丢掉 step_index",
        TASK_SCOPE_REL,
        [(
            "        step_index=step_index,\n",
            "        step_index=0,  # 变异: 步骤号丢失\n",
        )],
        "TestTaskActionScope::test_scope_binds_the_real_task_id",
    ),
    (
        "身份上下文少一个字段",
        TASK_CONTEXT_REL,
        [(
            '        "user_roles": roles,\n',
            "",
        )],
        "TestTaskContext::test_identity_for_has_the_four_fields",
    ),
    (
        "权限层失败不降级",
        TASK_CONTEXT_REL,
        [(
            "    except Exception as exc:  # noqa: BLE001\n"
            '        logger.error(\n'
            '            "[task_context] 计算 permitted_doc_ids 失败, 降级为仅公开文档: %s: %s",\n',
            "    except ZeroDivisionError as exc:  # 变异: 不降级\n"
            '        logger.error(\n'
            '            "[task_context] 计算 permitted_doc_ids 失败, 降级为仅公开文档: %s: %s",\n',
        )],
        "TestTaskContext::test_permission_failure_degrades_instead_of_raising",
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
    tmp = Path(tempfile.mkdtemp(prefix="slice3_harness_scope_"))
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
    print("「harness 作用域与身份」守卫 自证红探针")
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
    print(f"✅ {len(mutations)} 条「harness 作用域与身份」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
