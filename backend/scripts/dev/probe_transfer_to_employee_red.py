#!/usr/bin/env python
"""「身份档与转接」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
身份档这一层最容易「看起来能用、其实不成立」：转接返回对了、身份没写回；
上限没生效；转接目标不受限 —— 而这些**都不会报错**，只会静默劣化。

本脚本对**产品代码**（`app/kernel/tools.py` / `app/kernel/graph.py`）做真实变异：
改产品代码 → 跑守卫 → 必须变红 → 还原。

六条变异对应六条「身份语义会悄悄失效」的路��：
  ① 绑定条件失效（没岗位也绑工具）
  ② 绑定被摘掉（有岗位却不绑）
  ③ 转接目标集合放宽（员工也能转任意岗位）
  ④ `chief` 保留 id 被过滤掉（转不回主管）
  ⑤ 转接上限失效（可无限转接）
  ⑥ 转接成功但**不写回** `current_employee`（静默的身份漂移）

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_transfer_to_employee_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/kernel/test_transfer_to_employee.py"
TOOLS_REL = "app/kernel/tools.py"
GRAPH_REL = "app/kernel/graph.py"


def _node(cls: str, name: str) -> str:
    return f"{cls}::{name}"


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "绑定条件失效（没岗位也绑 transfer_to_employee）",
        TOOLS_REL,
        [(
            "    if ctx.pack.employees:\n",
            "    if True:  # 变异: 绑定条件失效\n",
        )],
        _node("TestToolBinding", "test_not_bound_when_pack_has_no_employees"),
        TARGET_FILE,
    ),
    (
        "绑定被摘掉（有岗位也不绑）",
        TOOLS_REL,
        [(
            "    if ctx.pack.employees:\n",
            "    if False:  # 变异: 绑定被摘掉\n",
        )],
        _node("TestToolBinding", "test_bound_when_pack_has_employees"),
        TARGET_FILE,
    ),
    (
        "转接目标集合放宽（员工也能转任意岗位）",
        TOOLS_REL,
        [(
            "            return {t for t in emp.handoff_to if t == CHIEF_ID or t in all_ids}\n",
            "            return set(all_ids)  # 变异: 目标集合放宽\n",
        )],
        _node("TestAllowedTargets", "test_employee_can_only_transfer_to_declared_targets"),
        TARGET_FILE,
    ),
    (
        "chief 保留 id 被过滤掉（转不回主管）",
        TOOLS_REL,
        [(
            "            return {t for t in emp.handoff_to if t == CHIEF_ID or t in all_ids}\n",
            "            return {t for t in emp.handoff_to if t in all_ids}  # 变异: 丢掉 chief\n",
        )],
        _node("TestTransferToolBehavior", "test_chief_is_a_valid_target_when_declared"),
        TARGET_FILE,
    ),
    (
        "转接上限失效（可无限转接）",
        TOOLS_REL,
        [(
            "    if ctx.transfer_count >= ctx.max_transfers:\n"
            "        return (\n"
            "            f\"[TOOL_ERROR] 本轮转接次数已用尽（上限 {ctx.max_transfers}）—— \"\n"
            "            \"请直接作答并说明还需要谁协助。\"\n"
            "        )\n",
            "    if False:  # 变异: 上限失效\n"
            "        return (\n"
            "            f\"[TOOL_ERROR] 本轮转接次数已用尽（上限 {ctx.max_transfers}）—— \"\n"
            "            \"请直接作答并说明还需要谁协助。\"\n"
            "        )\n",
        )],
        _node("TestTransferToolBehavior", "test_transfer_limit_is_enforced"),
        TARGET_FILE,
    ),
    (
        "转接成功但不写回 current_employee（静默身份漂移）",
        GRAPH_REL,
        [(
            "        result[\"current_employee\"] = (\n"
            "            \"\" if transfer_employee_target == \"chief\" else transfer_employee_target\n"
            "        )\n",
            "        pass  # 变异: 不写回身份\n",
        )],
        _node("TestToolsNodeWritesIdentity", "test_state_gets_new_identity"),
        TARGET_FILE,
    ),
]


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
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice1_identity_"))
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
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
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
    touched: dict[str, bytes] = {}
    print("=" * 72)
    print("「身份档与转接」守卫 自证红探针")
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
        for name, rel_path, edits, case, guard_file in mutations:
            path = root / rel_path
            original = path.read_bytes()
            touched.setdefault(rel_path, original)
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
                code, out = _run(case, cwd, guard_file)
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
        for rel_path, original_bytes in touched.items():
            p = root / rel_path
            try:
                now = p.read_bytes()
            except OSError:
                failures.append(f"{rel_path}: 收尾自检读不到文件 ⇒ 请人工核对")
                continue
            if now != original_bytes:
                failures.append(f"{rel_path}: 收尾自检发现文件**未被还原** ⇒ 请人工核对")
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
    print(f"✅ {len(mutations)} 条「身份档与转接」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
