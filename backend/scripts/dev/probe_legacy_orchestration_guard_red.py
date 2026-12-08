#!/usr/bin/env python
"""「旧编排不许复活」守卫的**自证红**探针（切片 4 收尾新增）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。

这条守卫（`tests/test_graph_node_budget.py::test_legacy_orchestration_is_gone`）
在切片 4 收尾被**改写**了判据：

  · **旧判据**：`importlib.util.find_spec("app.graph") is None`
    ⇒ `git rm` 删掉源码后，磁盘上只剩**未被 git 跟踪的 `__pycache__/*.pyc`**
    ⇒ Python 仍把那个目录当**命名空间包** ⇒ `find_spec` 非 None
    ⇒ 守卫**误报**「旧编排复活」（2026-12-08 实测踩到，且因为在第一条断言
      就失败，`app.agents` / `app.domain` 的同类误报**根本没跑到**）。
  · **新判据**：退役位置上**还有没有「可导入的源码」**
    （`.py` / 顶层 `.pyc`）⇒ 只剩 `__pycache__` 残留 ⇒ **不算复活**。

⚠️ 改判据的守卫**最容易变成许愿** ⇒ 本探针双向证明：

  * **红向（6 条）**：旧编排真的回来 ⇒ 守卫**必须红**
    （包形态 `__init__.py` / 源码文件 / 顶层 sourceless `.pyc` /
      模块形态 `app/graph.py` / `app/agents` / `app/domain`）。
  * **绿向（2 条）**：干净副本 ⇒ 守卫绿；只剩 `__pycache__` 残留 ⇒
    守卫**仍绿**（这正是旧判据会误报的那一格 —— 绿向缺了它，
    就等于把「误报」重新引进来）。
  * ⚠️ pytest 退出码 **4 = no tests ran** ⇒ 那是「没跑到」，**不算红**。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里造文件并运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地造文件，跑完**删掉造出来的东西**。

用法：
    python backend/scripts/dev/probe_legacy_orchestration_guard_red.py [--in-place] [--only 0,1]
退出码：0 = 每条期望都成立（红向全红 + 绿向全绿）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

GUARD_REL = "tests/test_graph_node_budget.py"
GUARD_NODE = "tests/test_graph_node_budget.py::test_legacy_orchestration_is_gone"

#: 造出来的内容：一段**合法**的 Python 源码（守护「可导入的源码」这条性质）
_SOURCE = "def _legacy_orchestration_marker():\n    return 'legacy'\n"

#: 造出来的字节码内容（不需要真能反序列化 —— 判据只看「文件在不在」）
_PYC_BYTES = b"\x00\x00\x00\x00legacy-marker"


#: 每条用例：(名称, 相对 `backend/` 的落点, 内容, 期望)
#:   期望 "red"   ⇒ 守卫必须**红**（旧编排真的回来了）
#:   期望 "green" ⇒ 守卫必须**绿**（这一格是「不许误报」的反向证明）
CASES: list[tuple[str, str, bytes, str]] = [
    (
        "干净副本（基线）：守卫必须绿",
        "__probe__/none",
        b"",
        "green",
    ),
    (
        "包形态复活：`app/graph/__init__.py` 回来了",
        "app/graph/__init__.py",
        _SOURCE.encode("utf-8"),
        "red",
    ),
    (
        "源码复活：`app/graph/state.py` 回来了（旧编排的 supervisor 之类）",
        "app/graph/state.py",
        _SOURCE.encode("utf-8"),
        "red",
    ),
    (
        "顶层 sourceless 字节码复活：`app/graph/state.pyc`（旧式布局，可导入）",
        "app/graph/state.pyc",
        _PYC_BYTES,
        "red",
    ),
    (
        "⭐ 模块形态漏网：`app/graph.py`（单文件模块，不是包）",
        "app/graph.py",
        _SOURCE.encode("utf-8"),
        "red",
    ),
    (
        "`app/agents/deep_employee.py` 回来了（画像代理）",
        "app/agents/deep_employee.py",
        _SOURCE.encode("utf-8"),
        "red",
    ),
    (
        "`app/domain/profiles/__init__.py` 回来了（Python 画像）",
        "app/domain/profiles/__init__.py",
        _SOURCE.encode("utf-8"),
        "red",
    ),
    (
        "⭐ 只剩 `__pycache__` 残留（**不可导入**）⇒ 守卫必须**绿**（旧判据在这里误报）",
        "app/graph/__pycache__/state.cpython-311.pyc",
        _PYC_BYTES,
        "green",
    ),
]


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice4_legacy_orch_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    if (REPO_ROOT / "pyproject.toml").is_file():
        shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def _run_guard(cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            GUARD_NODE,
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


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-place", action="store_true", help="就地造文件（默认隔离副本）")
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的用例")
    args = parser.parse_args()

    cases = CASES
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        cases = [c for i, c in enumerate(CASES) if i in wanted]
        if not cases:
            print(f"没有序号匹配 {sorted(wanted)} 的用例")
            return 2

    failures: list[str] = []
    print("=" * 72)
    print("「旧编排不许复活」守卫 自证红探针（切片 4 收尾）")
    print(f"模式: {'就地造文件' if args.in_place else '隔离副本'}")
    print(f"用例数: {len(cases)}（红向 {sum(1 for c in cases if c[3] == 'red')} / "
          f"绿向 {sum(1 for c in cases if c[3] == 'green')}）")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.in_place:
        root = BACKEND_ROOT
    else:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"

    try:
        for name, rel, data, expect in cases:
            target = root / rel if rel != "__probe__/none" else None
            if target is not None and target.exists():
                failures.append(f"{name}: 落点已存在（{rel}）⇒ 探针不能覆盖 ⇒ 请人工核对")
                print(f"[SKIP] {name} —— 落点已存在")
                continue
            try:
                if target is not None:
                    _write(target, data)
                code, out = _run_guard(root)
            finally:
                if target is not None:
                    try:
                        if target.is_file():
                            target.unlink()
                        # 清掉为它建出来的空目录（只到包根一层）
                        parent = target.parent
                        while parent != root and parent.is_dir() and not any(parent.iterdir()):
                            parent.rmdir()
                            parent = parent.parent
                    except OSError as exc:  # pragma: no cover - 清理失败要人工看
                        failures.append(f"{name}: 清理造出来的文件失败 ⇒ {exc}")

            if expect == "red":
                if code == 0:
                    failures.append(f"{name}: 期望守卫变红，但它**仍然绿** ⇒ 这条守卫是装饰")
                    print(f"[FAIL] {name} —— 守卫仍然绿")
                elif code == 4:
                    failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红")
                    print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                else:
                    print(f"[RED ] {name}")
                    for ln in [x for x in out.splitlines() if x.strip()][-2:]:
                        print(f"       {ln}")
            else:
                if code != 0:
                    failures.append(f"{name}: 期望守卫**绿**，但它红了（退出码 {code}）⇒ 误报没除掉")
                    print(f"[FAIL] {name} —— 守卫误报（退出码 {code}）")
                    for ln in [x for x in out.splitlines() if x.strip()][-6:]:
                        print(f"       {ln}")
                else:
                    print(f"[GRN ] {name}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条期望没成立：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(
        f"✅ {len(cases)} 条期望全部成立"
        f"（红向全红 + 绿向全绿 ⇒ 守卫既能抓住复活，又不会误报残留）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
