#!/usr/bin/env python
"""「终测标尺表」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

本轮（2026-12-07 切片 4 · 4-5）新增的守卫：
  · `tests/test_slice4_final_baseline_guard.py` —— 11 条
    （R1 表与实测一致 / R2 起点列不许漂 / R3 未跑项逐项在场 /
      R4 MD 与 JSON 不许分叉 / R5 反向自检（判据本身能报出问题）/
      R6 生成器可重跑 + 不引用已退役评估集）

本脚本对**生成器**与**终点表**做真实变异：改 ⇒ 跑守卫 ⇒ 必须变红
→ 还原 → 记录红因。

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  · 「表与实测一致」改成「永远一致」才算破坏；
  · 「起点抄本与冻结表一致」改成「抄本写别的数」才算破坏；
  · 「未跑项逐项在场」改成「那一节被删」才算破坏；
  · 「MD 与 JSON 同源」改成「两份各说各话」才算破坏。
  只改注释里的措辞（性质还在）**打不红任何东西** ⇒ 那是 no-op 变异。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。
  为什么必须隔离：终点表与生成器是**共享资产**，
  就地跑会让并行跑的 CI 校验读到被改坏的内容。

用法：
    python backend/scripts/dev/probe_slice4_final_baseline_red.py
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

#: 被测守卫文件
GUARD_FILE = "tests/test_slice4_final_baseline_guard.py"

#: 生成器（终点表的唯一口径出处）
RULER_FILE = "backend/scripts/dev/measure_slice4_final.py"

#: 终点表（人看的）
MD_FILE = "docs/baseline/slice4-final-baseline.md"

#: 终点表（机器读的）
JSON_FILE = "docs/baseline/slice4-final-baseline.json"

#: 每条变异：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "R5: 「过期」判据被摘掉（表写什么都算一致 ⇒ R1 变成许愿）",
        RULER_FILE,
        [(
            "        if want != got:\n"
            "            problems.append(f\"{prefix}：生成产物写 {want!r}，实测是 {got!r} ⇒ 表已过期\")",
            "        if False:  # 变异: 过期判据被摘掉\n"
            "            problems.append(f\"{prefix}：生成产物写 {want!r}，实测是 {got!r} ⇒ 表已过期\")",
        )],
        "test_check_reports_a_tampered_artifact",
    ),
    (
        "R2: 起点抄本被改成一个冻结表里没有的数（起点漂了）",
        RULER_FILE,
        [(
            '    "mutation_matrix": "1232 条",',
            '    "mutation_matrix": "1233 条",  # 变异: 起点抄本漂了',
        )],
        "test_slice0_start_column_matches_the_frozen_snapshot",
    ),
    (
        "R2: 起点抄本被改成「在冻结表**别处**出现过」的数（弱判据会放过它）",
        RULER_FILE,
        [(
            # ⚠️ 31 在冻结表里**出现过**（§2 口径说明的「状态键」行写着「规约写 31、实测 32」）
            #   ⇒ 只判「在文里出现过」的弱判据会**放行**它
            #   ⇒ 判据必须**定位到 §1 实测基线那张表的对应行** ⇒ 这里才红。
            '    "state_keys": "32",',
            '    "state_keys": "31",  # 变异: 起点抄本漂了（弱判据会放过）',
        )],
        "test_slice0_start_column_matches_the_frozen_snapshot",
    ),
    (
        "R3: 「未跑 / 不作结论」那一节被删（没做的测量被从结论里抹掉）",
        MD_FILE,
        [(
            "## 3. 未跑 / 不作结论（这一节**不许**被删小）",
            "## 3. 结论（这一节**不许**被删小）  # 变异: 未跑那一节被删",
        )],
        # ⚠️ 期望变红的用例是**「整节被删」那条**（判标题在不在）——
        #   「逐项在场」那条只查项名，项名还在表里 ⇒ 它**本来就该绿**
        #   ⇒ 挂错守卫 = 变异打空（本轮实测踩到，已改）。
        "test_not_measured_section_cannot_be_dropped_entirely",
    ),
    (
        "R4: JSON 与 MD 各说各话（两份产物分叉）",
        JSON_FILE,
        [(
            # ⚠️ 替换串**必须仍是合法 JSON** —— 早先那版带了 `# 变异: …` 注释
            #   ⇒ JSON 解析直接炸 ⇒ 守卫「红」是因为**文件坏了**，不是它抓到了分叉
            #   ⇒ 那是**假红**（比假绿更坏）⇒ 这里只改数字。
            '"business_nodes": 3,',
            '"business_nodes": 99,',
        )],
        "test_markdown_and_json_agree",
    ),
    (
        "R7: 表里指向的文件被改成不存在的名字（表在指路到虚空）",
        MD_FILE,
        [(
            "`tests/test_llm_call_budget.py`",
            "`tests/kernel/test_llm_call_budget_guard.py`",  # 变异: 指到一个不存在的文件
        )],
        "test_referenced_files_in_the_table_exist",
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
       否则守卫里的 `REPO_ROOT` / `BACKEND_ROOT` 解析会落到别处,
       变异就会打在"守卫根本没看的地方"（探针自证绿 = 假证）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice4_final_baseline_"))
    (tmp / "backend").mkdir()
    # ⚠️ `tests_e2e` **必须**一起复制 —— 测量器要跑
    #   `pytest tests_e2e/ --collect-only` ⇒ 少了它 ⇒ 测量器直接 SystemExit
    #   ⇒ 守卫「红」是因为**环境缺件**，不是它抓到了变异 ⇒ 那是**假红**。
    for rel in ("app", "tests", "tests_e2e", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    for rel_dir in ("packs", "specs", "docs"):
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
    print("「终测标尺表」守卫 自证红探针（每条守卫都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, rel, payload, case in mutations:
            path = tmp_root / rel
            original = path.read_bytes() if path.exists() else None
            try:
                _apply(tmp_root, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                if original is not None:
                    _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd, GUARD_FILE)
            if original is not None:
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
    print(f"✅ {len(mutations)} 条「终测标尺表」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
