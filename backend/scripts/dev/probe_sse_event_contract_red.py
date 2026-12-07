#!/usr/bin/env python
"""
「前端 SSE 事件契约」守卫的**自证红**探针（切片 4 · 4-8）。

为什么要写这个探针 —— 项目纪律：**每条新写的守卫都必须证明自己能红**。
一条「一绿就绿」的守卫不是保险，是**装饰**。

2026-12-08 实测挖到的缺陷（`frontend/src/stores/chatSseReducer.ts`）：
`role` / `employee` / `safety` 三个事件分支**后端从不下发** ⇒ 死分支。

守卫：`backend/tests/test_sse_event_contract_guard.py`

⭐ 变异必须**真的落地**且**语法合法**：
  · 只改注释里的措辞（性质还在）⇒ **打不到任何东西** ⇒ 那是 no-op 变异；
  · 变异后的代码必须是**能跑起来的合法 Python / TypeScript** ——
    语法错 ⇒ pytest 报 collection error ⇒ 退出码 **4 = no tests ran**
    ⇒ 那不是"红"，是**没跑到**（假红，比假绿更坏）。

⭐ 本探针默认跑在**隔离副本**里（临时目录；工作树一个字节都不动）。

用法:
    python backend/scripts/dev/probe_sse_event_contract_red.py
退出码:
    0 = 每条守卫都成功变红过一次（副本已删）
    4 = pytest no tests ran（**假红**，判失败）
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

#: 被测守卫文件（**相对副本根** —— 副本布局是 `<tmp>/backend/tests/...`）
GUARD_REL = "backend/tests/test_sse_event_contract_guard.py"

#: 被测守卫文件（**相对 pytest 的 cwd** = 副本的 backend/）
GUARD_FILE = "tests/test_sse_event_contract_guard.py"

#: 被变异的前端文件（相对副本根）
REDUCER_REL = "frontend/src/stores/chatSseReducer.ts"

#: 变异条目：(名称, 目标(相对副本根), [(原文, 替换), ...] 或 ("NEW", 内容), 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "前端把退役的 role 事件加回来（⇒ 死分支那条必须红）",
        REDUCER_REL,
        [(
            "  switch (data.type) {\n",
            "  switch (data.type) {\n"
            "    // 变异: 把已退役的 role 事件分支加回来\n"
            "    case 'role':\n"
            "      return { currentRole: { name: data.role, badge: data.badge } }\n",
        )],
        "test_frontend_handles_only_event_types_the_backend_emits",
    ),
    (
        "前端把退役的 employee 事件加回来（⇒ 退役类型那条必须红）",
        REDUCER_REL,
        [(
            "  switch (data.type) {\n",
            "  switch (data.type) {\n"
            "    // 变异: 把已退役的 employee 事件分支加回来\n"
            "    case 'employee':\n"
            "      return { activeEmployee: { employeeId: data.employee_id } }\n",
        )],
        "test_retired_event_types_are_not_handled_by_the_frontend",
    ),
    (
        "前端加一条**全新的**死分支（后端从不下发 ghost ⇒ 死分支那条必须红）",
        REDUCER_REL,
        [(
            "  switch (data.type) {\n",
            "  switch (data.type) {\n"
            "    // 变异: 全新的一条死分支\n"
            "    case 'ghost':\n"
            "      return null\n",
        )],
        "test_frontend_handles_only_event_types_the_backend_emits",
    ),
    (
        "后端悄悄换掉一种事件类型（⇒ 契约快照那条必须红）",
        "backend/app/api/chat.py",
        [(
            '"type": "reasoning"',
            '"type": "reasoning_v2"',
        )],
        "test_backend_emitted_event_types_match_the_contract_snapshot",
    ),
    (
        "扫描器改成永远扫不到（⇒ 扫描面自检那条必须红）",
        GUARD_REL,
        [(
            "_CASE_RE = re.compile(r\"case\\s+'([A-Za-z_][A-Za-z0-9_]*)'\\s*:\")",
            "_CASE_RE = re.compile(r\"case\\s+\\\"([A-Za-z_][A-Za-z0-9_]*)\\\"\\s*:\")",
        )],
        "test_scan_surface_is_real",
    ),
    (
        "事件分派面长出第三个文件（⇒ 分派面那条必须红）",
        "frontend/src/stores/sseExtraDispatch.ts",
        (
            "NEW",
            "export function extraDispatch(data: any) {\n"
            "  switch (data.type) {\n"
            "    case 'whatever':\n"
            "      return null\n"
            "  }\n"
            "  return null\n"
            "}\n",
        ),
        "test_event_dispatch_surface_has_not_grown",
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
       否则守卫里的 `REPO_ROOT` / `BACKEND_ROOT` / `FRONTEND_ROOT` 解析会落到别处,
       变异就会打在"守卫根本没看的地方"（探针自证绿 = 假证）。
    ⚠️ `frontend/src` **必须整棵复制** —— 守卫 R6 要扫**整个** src 树
       （"事件分派面不许长出第三个文件"）⇒ 少了它 ⇒ 守卫「红」是因为
       **环境缺件** ⇒ 那是**假红**。
    """
    tmp = Path(tempfile.mkdtemp(prefix="sse_event_contract_"))
    (tmp / "backend" / "tests").mkdir(parents=True)
    (tmp / "backend" / "app" / "api").mkdir(parents=True)

    shutil.copy2(BACKEND_ROOT / GUARD_REL.split("backend/", 1)[1], tmp / GUARD_REL)
    shutil.copy2(
        BACKEND_ROOT / "app" / "api" / "chat.py",
        tmp / "backend" / "app" / "api" / "chat.py",
    )
    shutil.copytree(
        REPO_ROOT / "frontend" / "src",
        tmp / "frontend" / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules"),
    )
    for rel in ("pyproject.toml", "backend/pyproject.toml"):
        src = REPO_ROOT / rel
        if src.is_file():
            dst = tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    return tmp


def _apply(root: Path, rel: str, payload) -> None:
    path = root / rel
    if isinstance(payload, tuple) and payload and payload[0] == "NEW":
        if path.exists():
            raise RuntimeError(f"新建型变异的目标已存在: {rel}")
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes_retry(path, payload[1].encode("utf-8"))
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
    print("「前端 SSE 事件契约」守卫 自证红探针（每条守卫都必须真的变红一次）")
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
            else:
                path.unlink(missing_ok=True)

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
            #   把它算成红 = 假红（比假绿更坏）。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            elif code in (4, 5):
                failures.append(f"{name}: pytest 退出码 {code}（no tests ran）⇒ 假红，不算自证红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 {code}）")
                print(out[-1500:])
            elif case not in out:
                failures.append(f"{name}: 变红了，但红的不是期望那条用例（期望 {case}）")
                print(f"[FAIL] {name} —— 红因指向了别的用例")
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
    print(f"✅ {len(mutations)} 条「前端 SSE 事件契约」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
