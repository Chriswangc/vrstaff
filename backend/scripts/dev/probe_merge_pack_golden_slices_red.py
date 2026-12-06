#!/usr/bin/env python
"""「分片合并」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
`test_merge_pack_golden_slices.py` 守的是**账目纪律**：
  ① 48 条按**逐条 id** 齐不齐；
  ② 门禁结论来自**唯一口径**（`runner.run_ci_gate`）；
  ③ 不许把**不同档**的片混在一起。

这类守卫最容易变成**装饰**：脚本里少一个判断，它照样绿。

本脚本对**合并脚本**做真实变异：改脚本 → 跑守卫 → 必须变红 → 还原。

四种变异对应四种「账目会说谎」的路径：
  ① **少一条也照样出总账**（漏跑检查被关掉 + 取行容错）⇒ 分母被悄悄缩小
  ② **重复的 id 也照样出总账**（重复检查被关掉）
  ③ **自己另算一套指标**（不再喂回 `run_ci_gate`）⇒ 第二份口径
  ④ **`mode` 写死成 real-llm**（离线档的片合并 ⇒ 产物声称「内容结论」）

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_merge_pack_golden_slices_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/evaluation/test_merge_pack_golden_slices.py"
MERGE_REL = "scripts/dev/merge_pack_golden_slices.py"


def _node(cls: str, name: str) -> str:
    return f"{cls}::{name}"


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
#:
#: ⚠️ 锚点只取**短且唯一**的代码行（不嵌长中文提示串）：
#:    长提示串里带引号/换行，锚点一改就"找不到" ⇒ 探针会假装验过了。
MUTATIONS = [
    (
        "少一条也照样出总账（漏跑检查被关掉）",
        MERGE_REL,
        [
            (
                '    if missing or extra:\n',
                '    if False:  # 变异: 不再拒绝缺漏\n',
            ),
            (
                '    ordered_raw = [raw_by_id[cid] for cid in expected]\n',
                '    ordered_raw = [\n'
                '        raw_by_id.get(cid) or next(iter(raw_by_id.values()))\n'
                '        for cid in expected\n'
                '    ]  # 变异: 缺一条就拿别的顶上\n',
            ),
        ],
        _node("TestMergeAccounting", "test_a_missing_case_is_refused"),
        TARGET_FILE,
    ),
    (
        "重复的 id 也照样出总账",
        MERGE_REL,
        [
            (
                '            if cid in raw_by_id:\n',
                '            if False:  # 变异: 不查重复\n',
            )
        ],
        _node("TestMergeAccounting", "test_a_duplicated_case_is_refused"),
        TARGET_FILE,
    ),
    (
        "自己另算一套指标（不再喂回 run_ci_gate）",
        MERGE_REL,
        [
            (
                '    gate = run_ci_gate(ordered_raw)\n'
                '    metrics = dict(gate.get("gate") or {})\n',
                '    # 变异: 自己另算一套口径\n'
                '    _ok = sum(1 for r in ordered_raw if (r.get("pack") or {}).get("passed"))\n'
                '    metrics = {"disclaimer_coverage": 100.0, "pack_passed": _ok}\n'
                '    gate = {"passed": True, "gate": metrics, "veto_reasons": []}\n',
            )
        ],
        _node(
            "TestMergeSingleCaliber",
            "test_the_gate_verdict_matches_run_ci_gate_on_the_same_rows",
        ),
        TARGET_FILE,
    ),
    (
        "mode 写死成 real-llm（离线档也声称内容结论）",
        MERGE_REL,
        [
            (
                '    mode = modes.pop()\n'
                '    content_concluded = mode == "real-llm"\n',
                '    mode = "real-llm"  # 变异: 写死\n'
                '    content_concluded = True\n',
            )
        ],
        _node(
            "TestMergeSingleCaliber",
            "test_the_merged_mode_is_derived_from_the_slices",
        ),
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
    tmp = Path(tempfile.mkdtemp(prefix="slice1_merge_slices_"))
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
    # ⚠️ `packs/` 必须一起复制（域包随包走 ⇒ 守卫要读包声明）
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
    print("「分片合并」守卫 自证红探针")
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
    print(f"✅ {len(mutations)} 条「分片合并」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
