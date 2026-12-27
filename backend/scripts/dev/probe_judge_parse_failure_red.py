#!/usr/bin/env python
"""「LLM 评审输出不可解析」守卫的**自证红**探针（质量闭环 M2-b，决策 D13）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
M2-b 把 `evaluate_l4` 的「解析失败静默填 0.5」改成显式错误，并让门禁对它否决。
⇒ 每一环都要单独证明「退回旧口径，守卫会红」：

  · 判官退回 0.5 兜底            ⇒ 显式错误那条必须红
  · 门禁不再因评审未生效而否决    ⇒ 否决那条必须红
  · composite 不再重新归一化      ⇒ 剔除后仍是 0~1 刻度那条必须红
  · 评审未生效却不从 composite 剔除 ⇒ 同上那条必须红（0 冒充低分）

⚠️ 变异必须破坏「**被测性质的逆命题**」：只改注释打不红任何东西 ⇒ 那是 no-op 变异。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。

用法：
    python backend/scripts/dev/probe_judge_parse_failure_red.py
退出码：0 = 每条判据都成功变红过一次（副本已删除）。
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

#: 被变异的产品文件（相对副本根）
TARGET_JUDGE = "backend/app/evaluation/llm_judge.py"
TARGET_RUNNER = "backend/app/evaluation/runner.py"
T_JUDGE = "tests/test_llm_judge_prompt.py"
T_RUNNER = "tests/test_evaluation_runner.py"

#: 变异条目：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "判官退回 0.5 兜底（解析失败又变成一个分数）",
        TARGET_JUDGE,
        [
            (
                "        return {\n"
                '            "passed": None,\n'
                '            "score": None,\n'
                '            "checks": dict.fromkeys(_DIMS),\n'
                '            "comments": "",\n'
                '            "error": JUDGE_ERROR_UNPARSEABLE,\n'
                '            "error_detail": raw[:120],\n'
                "        }\n",
                "        return {  # 变异: 退回 0.5 兜底\n"
                '            "passed": False,\n'
                '            "score": 0.5,\n'
                '            "checks": dict.fromkeys(_DIMS, 0.5),\n'
                '            "comments": "LLM Judge 解析失败",\n'
                "        }\n",
            )
        ],
        f"{T_JUDGE}::test_parse_failure_is_an_explicit_error_not_a_score",
    ),
    (
        "门禁不再因评审未生效而否决",
        TARGET_RUNNER,
        [
            (
                "    if failing_judge_parse:\n        veto_reasons.append(\n",
                "    if False:  # 变异: 评审否决项被摘掉\n        veto_reasons.append(\n",
            )
        ],
        f"{T_RUNNER}::test_run_ci_gate_judge_parse_failure_vetoes",
    ),
    (
        "composite 不再重新归一化（剔除一层后满分只剩 0.8）",
        TARGET_RUNNER,
        [
            (
                "    ) / sum(weights.values())\n",
                "    )  # 变异: 不除以权重总和\n",
            )
        ],
        f"{T_RUNNER}::test_single_evaluation_drops_unparseable_judge_and_renormalizes",
    ),
    (
        "评审未生效却不从 composite 剔除（拿 0 冒充低分）",
        TARGET_RUNNER,
        [
            (
                '            weights.pop("l4")\n',
                "            pass  # 变异: 不剔除 l4\n",
            )
        ],
        f"{T_RUNNER}::test_single_evaluation_drops_unparseable_judge_and_renormalizes",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试（Windows 上偶发 OSError；写失败必须当**致命**处理）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _run(nodeid: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            nodeid,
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

    ⚠️ 副本布局必须与**真实布局同构**，`packs/` 必须一起复制 ——
       合法编号集合是**从包现算**的 ⇒ 少了 packs/ ⇒ 守卫红是因为环境缺件 ⇒ 假红。
    """
    tmp = Path(tempfile.mkdtemp(prefix="judge_parse_red_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    for rel_dir in ("packs",):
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
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异（如 '0,1'）")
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
    print("「LLM 评审输出不可解析」守卫 自证红探针（每条判据都必须真的变红一次）")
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
            code, out = _run(case, cwd)
            _write_bytes_retry(path, original)

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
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
        print(f"❌ {len(failures)} 条判据没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「LLM 评审输出不可解析」判据全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
