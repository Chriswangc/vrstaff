#!/usr/bin/env python
"""「CI 评测口径」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

本轮（2026-12-07 切片 4 · 4-4b）新增的守卫：
  · `tests/test_ci_eval_caliber_guard.py` —— 9 条
    （R1 两个套件都在 CI 里 / R2 包黄金集离线档跑批在 CI 里 /
      R3 已退役的套件/评估集/脚本不许回 CI / R4 变异有效性 job 还在）

本脚本对 **ci.yml** 做真实变异（不是改测试）：改 CI ⇒ 跑守卫
⇒ 必须变红 → 还原 → 记录红因。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  把"CI 跑这个套件"改成"CI 不跑"才算破坏；
  只改注释里的措辞（命令还在）**打不红任何东西** ⇒ 那是 no-op 变异。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。
  为什么必须隔离：ci.yml 是**共享资产**，就地跑会让并行跑的 CI 校验读到被改坏的内容。

用法：
    python backend/scripts/dev/probe_ci_eval_caliber_red.py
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
GUARD_FILE = "tests/test_ci_eval_caliber_guard.py"

#: 每条变异：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自 ci.yml（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "R1: CI 不再跑答案文本套件的结构检查",
        ".github/workflows/ci.yml",
        [(
            "          python -m app.evaluation.runner --dry-run\n",
            "          echo 'dry-run 已下线'\n",
        )],
        "TestBothEvaluationSuitesRunInCI::test_answer_text_suite_dry_run_is_in_ci",
    ),
    (
        "R1: CI 不再跑动作守门套件",
        ".github/workflows/ci.yml",
        [(
            "          python -m app.evaluation.runner --suite task\n",
            "          echo 'task suite 已下线'\n",
        )],
        "TestBothEvaluationSuitesRunInCI::test_action_guard_suite_is_in_ci",
    ),
    (
        "R2: CI 不再跑包黄金集的离线档跑批",
        ".github/workflows/ci.yml",
        [(
            "          python scripts/dev/run_pack_golden.py --mode offline \\\n",
            "          echo '离线档已下线' \\\n",
        )],
        "TestPackGoldenOfflineRunIsInCI::test_offline_pack_golden_run_is_in_ci",
    ),
    (
        "R2: 离线档的产物写回工作树（不写 runner.temp）",
        ".github/workflows/ci.yml",
        [(
            '            --out "${{ runner.temp }}/pack-golden-offline.json"\n',
            '            --out "docs/baseline/slice1-pack-golden-offline.json"\n',
        )],
        "TestPackGoldenOfflineRunIsInCI::test_offline_run_writes_to_a_temp_path",
    ),
    (
        "R3: CI 又跑起已退役的多跳套件",
        ".github/workflows/ci.yml",
        [(
            "          python -m app.evaluation.runner --suite task\n",
            "          python -m app.evaluation.runner --suite multihop\n",
        )],
        "TestRetiredEvalArtifactsAreNotInCI::test_retired_suite_names_are_not_executed",
    ),
    (
        "R3: CI 又引用了已删除的遗留评估集",
        ".github/workflows/ci.yml",
        [(
            "          python -m app.evaluation.runner --suite task\n",
            "          python -m app.evaluation.runner --suite task --set specs/evaluation-golden-set.json\n",
        )],
        "TestRetiredEvalArtifactsAreNotInCI::test_retired_eval_set_files_are_not_referenced",
    ),
    (
        "R3: CI 又引用了已退役的基线脚本",
        ".github/workflows/ci.yml",
        [(
            "          python -m app.evaluation.runner --suite task\n",
            "          python scripts/dev/measure_slice0_baseline.py --check\n",
        )],
        "TestRetiredEvalArtifactsAreNotInCI::test_retired_dev_scripts_are_not_referenced",
    ),
    (
        "R4: 变异有效性 job 整个没了",
        ".github/workflows/ci.yml",
        [(
            "  test-guard-effectiveness:",
            "  test-guard-effectiveness-REMOVED:",
        )],
        "TestGuardEffectivenessJobStillExists::test_job_exists",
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
    tmp = Path(tempfile.mkdtemp(prefix="slice4_ci_caliber_"))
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
    original = path.read_text(encoding="utf-8")
    mutated = original
    for old, new in payload:
        if old not in mutated:
            raise RuntimeError(f"锚点没找到（ci.yml 变了？）: {rel}\n{old!r}")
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
    print("「CI 评测口径」守卫 自证红探针（每条守卫都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, rel, payload, case in mutations:
            path = tmp_root / rel
            original = path.read_bytes()
            try:
                _apply(tmp_root, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd, GUARD_FILE)
            _write_bytes_retry(path, original)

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
    print(f"✅ {len(mutations)} 条「CI 评测口径」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
