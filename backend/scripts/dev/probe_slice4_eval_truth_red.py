#!/usr/bin/env python
"""「评估集真相源」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

本轮（2026-12-07 切片 4 · 4-4a）新增的守卫：
  · `tests/test_slice4_eval_truth_guard.py` —— 14 条
    （R1 遗留评估集不许复活 / R2 答案文本套件真相源=包 /
      R3 动作守门套件真相源=仓库级 json / R4 判定层金标=教学包副本 /
      R5 退役脚本不许复活 / R6 扫描面自检）

本脚本对**产品代码 / 数据文件**做真实变异（不是改测试）：
变异 → 跑守卫 → 必须变红 → 还原 → 记录红因。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  把"条款没带就判红"改成"条款没带也算带"才算破坏；
  改成 `tuple(x)` → `list(x)` 那种**仍然是拷贝**的改动打不红任何东西。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。
  为什么必须隔离：多条变异是「**新增文件** / **删除文件**」
  （例如把已删的遗留评估集复活）⇒ 就地跑会真的动工作树。

用法：
    python backend/scripts/dev/probe_slice4_eval_truth_red.py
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
GUARD_FILE = "tests/test_slice4_eval_truth_guard.py"

#: 每条变异：
#:   (名称, 动作, 目标(相对副本根), 内容, 期望变红的用例, 守卫文件)
#:
#: 动作三选一：
#:   "replace" —— 把目标文件里的 [旧, 新] 替换掉（锚点必须逐字命中）
#:   "write"   —— 写一个新文件（用于"复活"被删的东西）
#:   "delete"  —— 删一个文件（用于"副本没了"）
#:
#: ⚠️ 锚点必须**逐字**取自产品代码（脚本会逐条校验锚点存在，找不到就报 SKIP
#:   而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    # ---------- R1: 遗留评估集复活 ----------
    (
        "R1: 复活已删除的遗留答案文本黄金集",
        "write",
        "specs/evaluation-golden-set.json",
        '{"golden_set": [], "task_cases": []}\n',
        "TestRetiredEvalSetsDoNotComeBack::test_retired_eval_sets_do_not_exist_in_specs",
        GUARD_FILE,
    ),
    (
        "R1: 复活已删除的多跳评估集",
        "write",
        "specs/evaluation-multihop-set.json",
        '{"multihop_set": []}\n',
        "TestRetiredEvalSetsDoNotComeBack::test_retired_eval_sets_do_not_exist_in_specs",
        GUARD_FILE,
    ),
    (
        "R1: 复活已删除的派单注入评估集",
        "write",
        "specs/dispatch-injection-golden-set.json",
        '{"cases": []}\n',
        "TestRetiredEvalSetsDoNotComeBack::test_retired_eval_sets_do_not_exist_in_specs",
        GUARD_FILE,
    ),
    (
        "R1: 产品代码又引用了已删除的遗留评估集文件名",
        "replace",
        "backend/app/evaluation/runner.py",
        [
            (
                'TASK_CASES_PATH = spec_file("task-action-golden-set.json")',
                'TASK_CASES_PATH = spec_file("evaluation-golden-set.json")',
            ),
        ],
        "TestRetiredEvalSetsDoNotComeBack::test_no_code_references_the_retired_file_names",
        GUARD_FILE,
    ),
    # ---------- R2: 答案文本套件的真相源分叉 ----------
    (
        "R2: specs/ 下又出现第二份带 golden_set 的 json",
        "write",
        "specs/another-golden-set.json",
        '{"golden_set": []}\n',
        "TestAnswerTextSuiteTruthSourceIsThePack::test_no_other_json_in_specs_carries_a_golden_set",
        GUARD_FILE,
    ),
    (
        "R2: runner 不再从包读黄金集",
        "replace",
        "backend/app/evaluation/runner.py",
        [
            (
                "    from app.evaluation.pack_golden import load_pack_golden_set\n"
                "\n"
                "    return load_pack_golden_set(pack)\n",
                "    import json\n"
                "\n"
                '    with open(TASK_CASES_PATH, encoding="utf-8") as f:\n'
                "        data = json.load(f)\n"
                '    return data.get("golden_set", [])  # 变异: 不再从包读\n',
            ),
        ],
        "TestAnswerTextSuiteTruthSourceIsThePack::test_runner_reads_the_pack_golden_set",
        GUARD_FILE,
    ),
    # ---------- R3: 动作守门套件的真相源分叉 / 混装 ----------
    (
        "R3: 动作守门套件的真相源被指向别的文件",
        "replace",
        "backend/app/evaluation/runner.py",
        [
            (
                'TASK_CASES_PATH = spec_file("task-action-golden-set.json")',
                'TASK_CASES_PATH = spec_file("another-task-suite.json")',
            ),
        ],
        "TestTaskActionSuiteTruthSource::test_runner_points_at_the_repo_level_task_suite",
        GUARD_FILE,
    ),
    (
        "R3: 动作守门套件又混进了 golden_set 段",
        "replace",
        "specs/task-action-golden-set.json",
        [
            (
                '"task_cases"',
                '"golden_set": [], "task_cases"',
            ),
        ],
        "TestTaskActionSuiteTruthSource::test_task_suite_exists_and_holds_only_task_cases",
        GUARD_FILE,
    ),
    (
        "R3: specs/ 下又出现第二份带 task_cases 的 json",
        "write",
        "specs/another-task-suite.json",
        '{"task_cases": []}\n',
        "TestTaskActionSuiteTruthSource::test_no_other_json_in_specs_carries_task_cases",
        GUARD_FILE,
    ),
    (
        "R3: 动作守门套件的负向用例被删光",
        "replace",
        "specs/task-action-golden-set.json",
        [
            ('"expect_gate": "fail"', '"expect_gate": "pass"'),
        ],
        "TestTaskActionSuiteTruthSource::test_task_suite_keeps_negative_cases",
        GUARD_FILE,
    ),
    # ---------- R4: 判定层金标不在教学包里 ----------
    (
        "R4: 判定层金标副本不在教学包里（被搬走）",
        "delete",
        "backend/app/learn/l5_typed_judgment/_impl/golden_set.json",
        None,
        "TestJudgmentGoldenSetIsSelfContained::test_judgment_golden_set_lives_inside_the_teaching_package",
        GUARD_FILE,
    ),
    (
        "R4: 判定层基准读回了产品侧路径",
        "replace",
        "backend/app/evaluation/judgment_bench.py",
        [
            (
                "    Path(__file__).resolve().parents[1]\n",
                "    Path(__file__).resolve().parent\n",
            ),
        ],
        "TestJudgmentGoldenSetIsSelfContained::test_judgment_bench_reads_the_teaching_copy",
        GUARD_FILE,
    ),
    (
        "R4: 产品侧又放了一份判定层金标",
        "write",
        "backend/app/evaluation/golden_set.json",
        '{"golden_set": []}\n',
        "TestJudgmentGoldenSetIsSelfContained::test_product_evaluation_dir_has_no_second_judgment_golden_set",
        GUARD_FILE,
    ),
    # ---------- R5: 退役脚本复活 / 冻结标记被抹 ----------
    (
        "R5: 退役的一次性迁移脚本又回来了",
        "write",
        "backend/scripts/dev/migrate_golden_set_to_pack.py",
        "# 变异: 一次性脚本复活\n",
        "TestRetiredDevScriptsDoNotComeBack::test_retired_dev_scripts_do_not_exist",
        GUARD_FILE,
    ),
    (
        "R5: 退役的基线测量脚本又回来了",
        "write",
        "backend/scripts/dev/measure_slice0_baseline.py",
        "# 变异: 基线脚本复活\n",
        "TestRetiredDevScriptsDoNotComeBack::test_retired_dev_scripts_do_not_exist",
        GUARD_FILE,
    ),
    (
        "R5: 切片 0 基线表不再声明自己已冻结（会被当成现状表）",
        "replace",
        "docs/baseline/slice0-baseline.md",
        [
            (
                "冻结为「切片 0 的对照起点」，不再刷新",
                "随代码一起刷新",
            ),
        ],
        "TestRetiredDevScriptsDoNotComeBack::test_the_frozen_baseline_table_still_declares_itself_frozen",
        GUARD_FILE,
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
       否则守卫里的 `REPO_ROOT` 解析会落到别处，
       变异就会打在"守卫根本没看的地方"（探针自证绿 = 假证）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice4_eval_truth_"))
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
    # ⚠️ 领域包在**仓库根**的 `packs/`（不是 backend/ 下）—— 不复制它，
    #   副本里的测试会因为"包清单不存在"而 ERROR（那是假红）。
    for rel_dir in ("packs", "specs"):
        src = REPO_ROOT / rel_dir
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / rel_dir,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    # ⚠️ 冻结标记那条用例要读它 ⇒ 必须复制
    baseline = REPO_ROOT / "docs" / "baseline" / "slice0-baseline.md"
    if baseline.exists():
        (tmp / "docs" / "baseline").mkdir(parents=True, exist_ok=True)
        shutil.copy2(baseline, tmp / "docs" / "baseline" / "slice0-baseline.md")
    return tmp


def _apply(root: Path, action: str, rel: str, payload) -> None:
    path = root / rel
    if action == "write":
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes_retry(path, str(payload).encode("utf-8"))
        return
    if action == "delete":
        if not path.exists():
            raise RuntimeError(f"要删的文件不存在: {path}")
        path.unlink()
        return
    if action == "replace":
        original = path.read_text(encoding="utf-8")
        mutated = original
        for old, new in payload:
            if old not in mutated:
                raise RuntimeError(f"锚点没找到（产品代码变了？）: {rel}\n{old!r}")
            # ⭐ 替换**全部**出现处 —— 只替第一处常常打不红（例：套件里有多条
            #   负向用例，替掉一条还剩两条 ⇒ 守卫照样绿）。
            mutated = mutated.replace(old, new)
        if mutated == original:
            raise RuntimeError(f"锚点命中了但内容没变（no-op 变异）: {rel}")
        _write_bytes_retry(path, mutated.encode("utf-8"))
        return
    raise RuntimeError(f"未知动作: {action}")


def _snapshot(root: Path, rel: str) -> bytes | None:
    """记下目标文件的原始字节（不存在 ⇒ None）。"""
    path = root / rel
    return path.read_bytes() if path.exists() else None


def _restore(root: Path, rel: str, original: bytes | None) -> None:
    """把目标文件还原成原始状态（原本不存在 ⇒ 删掉它）。"""
    path = root / rel
    if original is None:
        if path.exists():
            path.unlink()
        return
    _write_bytes_retry(path, original)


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
    print("「评估集真相源」守卫 自证红探针（每条守卫都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    root = tmp_root
    cwd = tmp_root / "backend"

    try:
        for name, action, rel, payload, case, guard_file in mutations:
            # ⭐ 每条变异之间**必须还原** —— 否则变异会**累积**：
            #   前一条把 `TASK_CASES_PATH = ...` 改了，后一条的锚点就没了
            #   （症状是"锚点没找到"，看起来像代码变了，实际是探针自己的错）。
            original = _snapshot(root, rel)
            try:
                _apply(root, action, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                _restore(root, rel, original)
                continue
            code, out = _run(case, cwd, guard_file)
            _restore(root, rel, original)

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
    print(f"✅ {len(mutations)} 条「评估集真相源」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
