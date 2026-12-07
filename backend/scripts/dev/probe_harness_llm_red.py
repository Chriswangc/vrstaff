#!/usr/bin/env python
"""「harness LLM 侧」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
harness 的 LLM 侧最容易「看起来在守」：
  · 初始化器不重试 ⇒ 坏计划被收下 / 无限重试；
  · 初始化器不校验步数 ⇒ 超长计划被收下；
  · JSON 解析被架空 ⇒ 解析不出来也被当成"有计划"；
  · 验收解析失败时放行 ⇒ 没验就当过了；
  · 自由文本收尾被接受 ⇒ 步骤没有结果也判通过；
  · 预算触顶不失败 ⇒ 打转的步永远跑不完；
  · 暂停被当成失败 ⇒ 等审批的步被误判为失败。
这些**都不会自己报错** ⇒ 只会让"harness 有预算、有验收"变成一句空话。

本脚本对**真实产品代码**（`app/tasks/harness_llm.py`）做变异：改 → 跑守卫 → 必须变红 → 还原。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` 到临时目录，
    在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_harness_llm_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/tasks/test_harness_llm_guard.py"
HARNESS_LLM_REL = "app/tasks/harness_llm.py"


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
        "初始化器不再重试一次",
        HARNESS_LLM_REL,
        [(
            "    for attempt in range(2):\n",
            "    for attempt in range(1):  # 变异: 不再重试\n",
        )],
        "TestInitializer::test_two_invalid_plans_give_up_with_problems",
    ),
    (
        "初始化器不再校验步数上限",
        HARNESS_LLM_REL,
        [(
            "            plan, found = validate_plan(raw, max_steps=max_steps)\n",
            "            plan, found = validate_plan(raw, max_steps=999)  # 变异: 放宽步数\n",
        )],
        "TestInitializer::test_too_many_steps_is_rejected",
    ),
    (
        "JSON 解析被架空",
        HARNESS_LLM_REL,
        [(
            '    start = cleaned.find("{")\n',
            '    start = cleaned.find("[")  # 变异: 找不到 JSON 对象\n',
        )],
        "TestJsonExtraction::test_plain_json",
    ),
    (
        "验收解析不出来时放行",
        HARNESS_LLM_REL,
        [(
            '        return False, "验收输出无法解析为 JSON（判定不通过）"\n',
            '        return True, "（变异: 解析不出来也放行）"  # type: ignore[return-value]\n',
        )],
        "TestAcceptance::test_unparseable_output_fails_closed",
    ),
    (
        "自由文本收尾被当成完成",
        HARNESS_LLM_REL,
        [(
            '                ok=False,\n                reason="步骤没有以 finish_step 结束（模型给了自由文本）",\n',
            '                ok=True,  # 变异: 自由文本也算完成\n'
            '                reason="步骤没有以 finish_step 结束（模型给了自由文本）",\n',
        )],
        "TestWorker::test_free_text_finish_fails_the_step",
    ),
    (
        "步内预算触顶不再失败",
        HARNESS_LLM_REL,
        [(
            "        if not verdict.ok:\n",
            "        if False:  # 变异: 预算触顶不失败\n",
        )],
        "TestWorker::test_budget_ceiling_fails_the_step_with_reason",
    ),
    (
        "收尾那次调用绕过预算",
        HARNESS_LLM_REL,
        [(
            "            tool_calls += 1\n",
            "            tool_calls += 1\n"
            "            if name == FINISH_STEP_TOOL:  # 变异: 收尾不计入预算\n"
            "                return WorkerResult(\n"
            "                    ok=True,\n"
            "                    summary=str(sink.get(\"summary\") or \"\"),\n"
            "                    notes=(),\n"
            "                    artifacts=(),\n"
            "                    tool_calls=tool_calls,\n"
            "                )\n",
        )],
        "TestWorker::test_finish_step_cannot_bypass_the_budget",
    ),
    (
        "审批暂停被当成失败",
        HARNESS_LLM_REL,
        [(
            "        if should_pause is not None and should_pause():\n",
            "        if False:  # 变异: 暂停不再生效\n",
        )],
        "TestWorker::test_pause_is_not_failure",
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
    tmp = Path(tempfile.mkdtemp(prefix="slice3_harness_llm_"))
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
    print("「harness LLM 侧」守卫 自证红探针")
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
    print(f"✅ {len(mutations)} 条「harness LLM 侧」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
