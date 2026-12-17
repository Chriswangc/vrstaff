#!/usr/bin/env python
"""「承重墙小矩阵」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

本轮（2026-12-07 切片 4 · 4-4c）新增的守卫：
  · `tests/test_wall_matrix_guard.py` —— 16 条
    （R1 名单在单一真相源 + 五面齐全 + 不许有第二个真相源 /
      R2 每一面都有条目 + 「小矩阵」真的是小的 /
      R3 `--suite wall` 运行档存在 + 过滤在分片之前 /
      R4 CI 真的跑 `--suite wall` /
      R5 承重墙档接回了 **PR 门禁**（if 条件含 pull_request）+ 手动入口还在）

本脚本对**承重墙名单**（`scripts/dev/wall_scopes.py`）与 **ci.yml** 做真实变异：
改 ⇒ 跑守卫 ⇒ 必须变红 → 还原 → 记录红因。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  · 「某一面有条目」改成「某一面 0 条」才算破坏；
  · 「名单只有一处」改成「名单出现第二处」才算破坏；
  · 「CI 跑 --suite wall」改成「CI 不跑」才算破坏。
  只改注释里的措辞（性质还在）**打不红任何东西** ⇒ 那是 no-op 变异。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。
  为什么必须隔离：`wall_scopes.py` 与 `ci.yml` 是**共享资产**，
  就地跑会让并行跑的 CI 校验读到被改坏的内容。

用法：
    python backend/scripts/dev/probe_wall_matrix_red.py
退出码：0 = 每条守卫都成功变红过一次（副本已删除）。
⚠️ 退出码 4（pytest no tests ran）= **假红**，判失败。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

#: 被测守卫文件
GUARD_FILE = "tests/test_wall_matrix_guard.py"

#: ⭐ 承重墙名单文件（**单一真相源**）—— 变异目标之一
#: ⚠️ 路径相对**副本根**（不是 backend/）⇒ 它在 `backend/scripts/dev/` 下。
SCOPES_FILE = "backend/scripts/dev/wall_scopes.py"

#: 每条变异：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "R1: 承重墙名单从「单一真相源」变成第二份（别的模块又定义了一份）",
        # ⚠️ 必须写在**别的文件**里 ⇒ 守卫的判据是「**别的**模块里有第二份」。
        #   （写在 wall_scopes.py 自己内部 ⇒ 它不算「第二个真相源」⇒ 变异打空。）
        # ⭐ payload 形状 = (内容, None) ⇒ 「新建文件」型变异。
        "backend/scripts/dev/_wall_scopes_copy.py",
        (
            '"""变异用的第二份承重墙名单。"""\n'
            "WALL_SCOPES = []  # 变异: 第二个真相源\n"
            "WALL_NAMES = ()  # 变异: 第二个真相源\n",
            None,
        ),
        "TestWallScopeIsSingleSource::test_no_other_module_declares_a_wall_list",
    ),
    (
        "R2: 合规层那一面被从名单里删掉（那面墙不再被 CI 验）",
        SCOPES_FILE,
        [(
            '    ("合规层", ("app/agent/kernel/safety",)),\n',
            "",
        )],
        "TestWallScopeIsSingleSource::test_the_module_declares_the_same_five_walls",
    ),
    (
        "R2: 内核工具循环那一面被从名单里删掉",
        SCOPES_FILE,
        [(
            '    ("内核工具循环", ("app/agent/kernel/",)),\n',
            "",
        )],
        "TestWallScopeIsSingleSource::test_the_module_declares_the_same_five_walls",
    ),
    (
        "R2: 承重墙口径被写宽到接近全量（「小矩阵」名不副实）",
        SCOPES_FILE,
        [(
            '    ("合规层", ("app/agent/kernel/safety",)),',
            '    ("合规层", ("app/",)),',
        )],
        "TestEveryWallHasMutations::test_wall_entries_are_a_small_share_of_the_registry",
    ),
    (
        "R3: 承重墙过滤被摘掉（--suite wall 不再筛）",
        # ⚠️ 必须改 `is_wall_entry` —— `_select_entries` 调的是**它**
        #   （改 `wall_of` 内部的 `if frag in rel` 打不到：那条路只在
        #    `wall_of` 被直接调用时才走到）。
        SCOPES_FILE,
        [(
            "    return wall_of(entry[1]) is not None",
            "    return True  # 变异: 承重墙过滤被摘掉",
        )],
        "TestSuiteWallRunMode::test_select_entries_filters_by_wall",
    ),
    (
        "R3: --suite 参数被摘掉（运行档不存在）",
        "backend/scripts/dev/verify_e2e_catches_regressions.py",
        [(
            '    parser.add_argument(\n        "--suite",',
            '    parser.add_argument(  # 变异: --suite 参数被摘掉\n        "--suite-disabled",',
        )],
        "TestSuiteWallRunMode::test_suite_argument_exists",
    ),
    (
        "R4: CI 不再跑承重墙档（承重墙小矩阵没被接回门禁）",
        ".github/workflows/ci.yml",
        [(
            "            --suite wall \\\n",
            "",
        )],
        "TestCIRunsTheWallSuite::test_ci_runs_the_wall_suite",
    ),
    (
        "R4: CI 的变异有效性 job 整个没了",
        ".github/workflows/ci.yml",
        [(
            "  test-guard-effectiveness:",
            "  test-guard-effectiveness-REMOVED:",
        )],
        "TestCIRunsTheWallSuite::test_ci_guard_effectiveness_job_still_exists",
    ),
    (
        "R5: PR 门禁被摘掉（承重墙档退回「只在手动时跑」）",
        ".github/workflows/ci.yml",
        [(
            # ⚠️ 锚点必须**唯一** —— 这个 if 条件与 `test-e2e-fullstack` 的**逐字相同**
            #   ⇒ 只锚那两行会打到**别的 job** 头上 ⇒ 守卫照样绿 ⇒ 变异打空。
            #   ⇒ 把**独有的那行注释**一起锚上 ⇒ 命中处唯一。
            "    #     守卫 `tests/test_wall_matrix_guard.py::R5` 直接读**这个 if 条件**。\n"
            "    if: >-\n"
            "      github.event_name == 'workflow_dispatch' ||\n"
            "      (github.event_name == 'pull_request' && (github.base_ref == 'master' || github.base_ref == 'dev'))",
            "    #     守卫 `tests/test_wall_matrix_guard.py::R5` 直接读**这个 if 条件**。\n"
            "    if: >-\n"
            "      github.event_name == 'workflow_dispatch'",
        )],
        "TestWallSuiteIsARealGate::test_guard_effectiveness_runs_on_pull_request",
    ),
    (
        "R5: 手动触发入口被摘掉（重算预算 / 自证红时没法按需跑）",
        ".github/workflows/ci.yml",
        [(
            "    #     守卫 `tests/test_wall_matrix_guard.py::R5` 直接读**这个 if 条件**。\n"
            "    if: >-\n"
            "      github.event_name == 'workflow_dispatch' ||\n"
            "      (github.event_name == 'pull_request' && (github.base_ref == 'master' || github.base_ref == 'dev'))",
            "    #     守卫 `tests/test_wall_matrix_guard.py::R5` 直接读**这个 if 条件**。\n"
            "    if: >-\n"
            "      (github.event_name == 'pull_request' && (github.base_ref == 'master' || github.base_ref == 'dev'))",
        )],
        "TestWallSuiteIsARealGate::test_the_gate_condition_keeps_manual_trigger",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ Windows 上偶发 `OSError: [Errno 22] Invalid argument` ——
       一次失败就把文件留在"被变异"的状态 ⇒ 写文件必须**重试到成功**,
       且调用方必须把"写失败"当**致命**处理。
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
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ 副本布局必须与**真实布局同构** ——
       否则守卫里的 `REPO_ROOT` / `BACKEND_ROOT` 解析会落到别处，
       变异就会打在"守卫根本没看的地方"（探针自证绿 = 假证）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice4_wall_matrix_"))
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
    workflows = REPO_ROOT / ".github" / "workflows"
    if workflows.is_dir():
        shutil.copytree(workflows, tmp / ".github" / "workflows")
    # 领域包在仓库根（不复制它 ⇒ 副本里"包清单不存在"⇒ 那是假红）
    for rel_dir in ("packs", "specs"):
        src = REPO_ROOT / rel_dir
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / rel_dir,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    return tmp


def _apply(root: Path, rel: str, payload) -> None:
    path = root / rel
    # ⭐ 「新建文件」型变异：payload 是 (内容, None) ⇒ 写一个新文件。
    #   （R1 的变异是「别的模块里又定义了一份名单」⇒ 必须**新建**那个文件。）
    if isinstance(payload, tuple) and len(payload) == 2 and payload[1] is None:
        content = payload[0]
        if path.exists():
            raise RuntimeError(f"要新建的文件已存在: {rel}")
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes_retry(path, content.encode("utf-8"))
        return
    original = path.read_text(encoding="utf-8")
    mutated = original
    for old, new in payload:
        if old not in mutated:
            raise RuntimeError(f"锚点没找到（目标文件变了？）: {rel}\n{old!r}")
        mutated = mutated.replace(old, new, 1)
    if mutated == original:
        raise RuntimeError(f"锚点命中了但内容没变（no-op 变异）: {rel}")
    _write_bytes_retry(path, mutated.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--only",
        default="",
        help="只跑序号在逗号分隔列表里的变异（如 '0,1'）",
    )
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    print("=" * 72)
    print("「承重墙小矩阵」守卫 自证红探针（每条守卫都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, rel, payload, case in mutations:
            path = tmp_root / rel
            # ⚠️ 「新建文件」型变异：文件原本**不存在** ⇒ 快照是 None
            #   ⇒ 还原 = 删掉它（不是写回）。
            existed = path.exists()
            original = path.read_bytes() if existed else None
            try:
                _apply(tmp_root, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                if original is not None:
                    _write_bytes_retry(path, original)
                elif path.exists():
                    path.unlink()
                continue
            code, out = _run(case, cwd, GUARD_FILE)
            if original is not None:
                _write_bytes_retry(path, original)
            elif path.exists():
                path.unlink()

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
            #   把它算成红 = 假红（比假绿更坏）。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红，不算自证红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-4:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「承重墙小矩阵」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
