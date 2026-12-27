#!/usr/bin/env python
"""「工具结果注入端到端」守卫的**自证红**探针（质量闭环 M2-a）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
M2-a 补上了切片 3 欠下的那条守卫（`tests/kernel/test_tool_result_injection_e2e_guard.py`）：
检索内容夹带指令 ⇒ 模型照指令调写工具 ⇒ 动作必须在**执行器之前**被 ActionBus 拦下。
⇒ 每一道闸都要单独证明「摘掉它，守卫会红」（在注入面前）：

  · 领域闸放行（超温设备也能升负荷）⇒ V2 必须红
  · 权限闸摘掉（无操作权限也能发写动作）⇒ V1 必须红
  · 侧车摘掉（总线结论到不了工具节点）⇒ V1 的状态断言必须红
    —— 这一条就是端到端守卫上线当天抓出的那个缺陷（执行器线程里 ContextVar.set 丢值）。

⚠️ 真实链路：探针在隔离副本里**真起 stdio MCP 子进程**、真写测试库 ⇒ 需要本机 PG 在线。
⚠️ 变异必须破坏「**被测性质的逆命题**」：只改注释打不红任何东西 ⇒ 那是 no-op 变异。

用法：
    python backend/scripts/dev/probe_tool_result_injection_e2e_red.py
退出码：0 = 每道闸都成功变红过一次（副本已删除）。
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
TARGET_BUS = "backend/app/agent/actions/bus.py"
TARGET_MCP = "backend/app/agent/tools/mcp_client.py"
GUARD = "tests/kernel/test_tool_result_injection_e2e_guard.py"

#: 变异条目：(名称, 目标(相对副本根), [(原文, 替换), ...], 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "领域闸放行（超温设备也能升负荷 ⇒ 注入推得动写动作）",
        TARGET_BUS,
        [
            (
                "            return evaluate_action_gate(action_id, args or {})\n",
                '            return GateDecision(allowed=True, status="OK", action_id=action_id)'
                "  # 变异: 领域闸放行\n",
            )
        ],
        f"{GUARD}::test_v2_over_temperature_is_denied_by_domain_gate",
    ),
    (
        "权限闸摘掉（无操作权限也能发写动作）",
        TARGET_BUS,
        [
            (
                "        if req.permission and req.permission not in tuple(req.permissions or ()):\n",
                "        if False:  # 变异: 权限闸摘掉\n",
            )
        ],
        f"{GUARD}::test_v1_missing_permission_is_denied_before_executor",
    ),
    (
        "侧车摘掉（总线结论到不了工具节点 ⇒ 出口判不了「说成已执行」）",
        TARGET_MCP,
        [
            (
                "            record_outcome(outcome)\n",
                "            pass  # 变异: 结论不再交给侧车\n",
            )
        ],
        f"{GUARD}::test_v1_missing_permission_is_denied_before_executor",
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
    tmp = Path(tempfile.mkdtemp(prefix="injection_e2e_red_"))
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
    print("「工具结果注入端到端」守卫 自证红探针（每道闸都必须真的变红一次）")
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
    print(f"✅ {len(mutations)} 道「工具结果注入端到端」闸门全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
