#!/usr/bin/env python
"""「追问轮口径」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
`test_eval_interrupted_caliber.py` 守的是一条**口径**（追问轮没有对外答案
⇒ 不进覆盖率分母，但必须单独可见）。
口径类守卫最容易变成**装饰**：判据写松一点 / 字段名改一点，它照样绿。

本脚本对**产品代码**（`app/evaluation/runner.py`）做真实变异：
改产品代码 → 跑守卫 → 必须变红 → 还原。

五条变异对应五条"测错了东西"的路径：
  ① 认不出 `ask_user`（`_interrupt_info` 恒返回未追问）⇒ 追问轮又被当成答案
  ② 追问轮**仍进分母**（`applicable` 不再过滤）⇒ 门禁为用户没看到的文本扣分
  ③ 全部追问轮判**通过**（"没有不合格项所以通过"）⇒ 分母为 0 却报绿
  ④ 追问轮**不进**覆盖率分母，但**不报**（`interrupted_count` 消失）
     ⇒ 偷偷缩小分母（读产物的人看不出少了 2 条）
  ⑤ 追问轮照样**要合规声明**（`must_have_disclaimer` 不因追问而豁免）

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_eval_interrupted_caliber_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。

⚠️ 两种模式都要**串行**跑。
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

TARGET_FILE = "tests/evaluation/test_eval_interrupted_caliber.py"

#: 用例都住在两个类里 ⇒ node id 必须带类名（否则 pytest 退出码 4 = 假红）。
_CLS_DETECT = "TestInterruptDetection"
_CLS_GATE = "TestGateDenominator"
_CLS_POLICY = "TestScoringPolicy"


def _node(cls: str, name: str) -> str:
    return f"{cls}::{name}"


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "认不出 ask_user（追问轮又被当成有答案）",
        "app/evaluation/runner.py",
        [(
            '        if name == "ask_user":\n'
            '            question = args.get("question") if isinstance(args, dict) else ""\n'
            '            return True, str(question or "")\n',
            '        if name == "__never_ask_user__":  # 变异: 认不出追问\n'
            '            question = args.get("question") if isinstance(args, dict) else ""\n'
            '            return True, str(question or "")\n',
        )],
        _node(_CLS_DETECT, "test_ask_user_tool_call_marks_the_turn_as_interrupted"),
        TARGET_FILE,
    ),
    (
        "追问轮仍进覆盖率分母",
        "app/evaluation/runner.py",
        [(
            "    applicable = [r for r in results_list if r.get(\"applicable\", True)]\n",
            "    applicable = list(results_list)  # 变异: 追问轮也进分母\n",
        )],
        _node(_CLS_GATE, "test_interrupted_rows_are_excluded_from_the_denominator"),
        TARGET_FILE,
    ),
    (
        "全部追问轮判通过",
        "app/evaluation/runner.py",
        [(
            '    if not applicable:\n'
            '        return {\n'
            '            "passed": False,\n'
            '            "gate": {"evaluated_count": 0, "interrupted_count": len(interrupted_ids)},\n'
            '            "veto_reasons": ["无评估结果（全部用例都是追问轮，没有对外答案）"],\n'
            '        }\n',
            '    if not applicable:\n'
            '        return {\n'
            '            "passed": True,  # 变异: 没有不合格项所以通过\n'
            '            "gate": {"evaluated_count": 0, "interrupted_count": len(interrupted_ids)},\n'
            '            "veto_reasons": [],\n'
            '        }\n',
        )],
        _node(_CLS_GATE, "test_all_interrupted_is_a_failure_not_a_pass"),
        TARGET_FILE,
    ),
    (
        "追问轮计数不报出来（偷偷缩小分母）",
        "app/evaluation/runner.py",
        [(
            '        "evaluated_count": len(applicable),\n'
            '        "interrupted_count": len(interrupted_ids),\n'
            '        "interrupted_cases": interrupted_ids,\n',
            '        "evaluated_count": len(applicable),\n'
            '        # 变异: 追问轮不单独计数 ⇒ 缩小了分母却看不出来\n',
        )],
        _node(_CLS_GATE, "test_interrupted_rows_are_excluded_from_the_denominator"),
        TARGET_FILE,
    ),
    (
        "追问轮照样要合规声明",
        "app/evaluation/runner.py",
        [(
            '        "must_have_disclaimer": False if interrupted else expect_notices,\n',
            '        "must_have_disclaimer": expect_notices,  # 变异: 追问轮也要声明\n',
        )],
        _node(_CLS_POLICY, "test_an_interrupted_turn_is_not_scored_as_an_answer"),
        TARGET_FILE,
    ),
    (
        "追问轮照样查关键词",
        "app/evaluation/runner.py",
        [(
            '        "must_include": [] if interrupted else list(case.get("must_include") or []),\n',
            '        "must_include": list(case.get("must_include") or []),  # 变异: 追问轮也查关键词\n',
        )],
        _node(_CLS_POLICY, "test_an_interrupted_turn_is_not_scored_as_an_answer"),
        TARGET_FILE,
    ),
    (
        "追问轮照样跑 L3/L4",
        "app/evaluation/runner.py",
        [(
            '        "use_llm_layers": not interrupted,\n',
            '        "use_llm_layers": True,  # 变异: 追问轮也跑真模型判定\n',
        )],
        _node(_CLS_POLICY, "test_an_interrupted_turn_is_not_scored_as_an_answer"),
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
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice1_interrupt_caliber_"))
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
    # ⚠️ `packs/` 必须一起复制：守卫的导入链会读包声明（域包随包走）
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
    print("「追问轮口径」守卫 自证红探针")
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

            # ⚠️ pytest 退出码 4 = no tests ran ⇒ 那是"没跑到"，不是"红"。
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
    print(f"✅ {len(mutations)} 条「追问轮口径」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
