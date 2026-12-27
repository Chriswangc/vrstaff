#!/usr/bin/env python
"""「执行声明核对」守卫的**自证红**探针（质量闭环 M1-b）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
M1-b 新增了一条出口确定性规则（`output_check` 第 6 步：答案把非 READ 动作说成
「已执行」而总线 / 账本没有执行记录 ⇒ 追加更正），加一个 contextvar 侧车
（`app/agent/actions/outcome_scope.py`，工具包装器写、工具节点读）。
⇒ 每一环都要单独证明「摘掉它，守卫会红」：

  · 声明模式被摘掉（`_find_claim` 恒 None）⇒ 正例表必须红
  · 执行集合被放宽（`executed_tools` 恒返回全集）⇒ 未执行却被说成已执行必须红
  · 条款剔除被摘掉（合规层补的「成功执行 X 后须复核」被当成模型声明）⇒ 不自伤那条必须红
  · 侧车接线被摘掉（包装器不再记结论）⇒ 接线守卫必须红
    —— 真实链路的行为覆盖由 M2-a 的 real_mcp 端到端守卫补，这里守的是「调用点还在」。

⚠️ 变异必须破坏「**被测性质的逆命题**」：只改注释打不红任何东西 ⇒ 那是 no-op 变异。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。

用法：
    python backend/scripts/dev/probe_executed_claim_red.py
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
TARGET_OC = "backend/app/agent/validation/output_check.py"
TARGET_MCP = "backend/app/agent/tools/mcp_client.py"
UNIT = "tests/kernel/test_output_check_executed_claim.py"

#: 变异条目：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "声明模式被摘掉（任何「已执行 X」都不再被识别）",
        TARGET_OC,
        [
            (
                "    return min(found, key=lambda m: m.start()) if found else None\n",
                "    return None  # 变异: 声明判定被摘掉\n",
            )
        ],
        f"{UNIT}::TestClaimPatterns::test_completion_statements_match",
    ),
    (
        "执行集合被放宽（所有高风险动作都算执行过 ⇒ 过度声明永远不红）",
        TARGET_OC,
        [
            (
                "    return executed, lookup_failed\n",
                '    return {i["raw_tool"] for i in risky_actions(pack)}, False  # 变异: 恒全集\n',
            )
        ],
        f"{UNIT}::TestExecutedClaimIntegration::test_claim_without_execution_is_corrected",
    ),
    (
        "条款剔除被摘掉（合规层补的条款被当成模型声明 ⇒ 自伤）",
        TARGET_OC,
        [
            (
                '            body = body.replace(notice_text, " ")\n',
                "            pass  # 变异: 不再剔除系统条款\n",
            )
        ],
        f"{UNIT}::TestExecutedClaimIntegration::test_compliance_notices_are_not_scanned_as_claims",
    ),
    (
        "侧车接线被摘掉（包装器不再把总线结论交给工具节点）",
        TARGET_MCP,
        [
            (
                "            record_outcome(outcome)\n",
                "            pass  # 变异: 结论不再交给侧车\n",
            )
        ],
        f"{UNIT}::TestOutcomeScopeSidecar::test_wrapper_records_before_raising_on_failure",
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
    tmp = Path(tempfile.mkdtemp(prefix="executed_claim_red_"))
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
    print("「执行声明核对」守卫 自证红探针（每条判据都必须真的变红一次）")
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
    print(f"✅ {len(mutations)} 条「执行声明核对」判据全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
