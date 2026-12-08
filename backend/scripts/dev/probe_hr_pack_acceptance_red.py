#!/usr/bin/env python
"""「接入验收守卫」的**自证红**探针（规约 :437-443 四条判据）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
接入验收守卫这一层最容易「看起来能用、其实不成立」：
名册其实来自写死的 Python 列表、条款其实由产品代码硬编码、
脱敏其实没走包声明的规则、转人工其实落到固定受理组、
产品代码里其实写着包声明的字面量 —— 而这些**都不会报错**，
只会让「换一个垂类不改产品代码」变成一句空话。

本脚本对**产品代码**做真实变异：改 → 跑守卫 → 必须变红 → 还原。
六条变异对应六条「接入会悄悄退化」的路：

  ① 名册里混进写死的岗位（名册不再是包的视图）
  ② 常驻条款不再补（合规层与包脱钩）
  ③ 脱敏不再执行（包声明的脱敏规则形同虚设）
  ④ 转人工受理组写死（受理组不再来自包）
  ⑤ 产品代码里出现包声明的字面量（判据 3 失效）
  ⑥ 启动期必须连上 Neo4j（判据 1 失效：最小部署起不来）

运行模式：
  * **默认（隔离副本）**：复制 `backend/{app,tests_e2e,scripts}` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
    ⚠️ `packs/` 在**仓库根**（不是 backend 下）⇒ 副本里也放在根下。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_hr_pack_acceptance_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。

⚠️ 两种模式都要**串行**跑（每条变异都要起一个真后端进程）。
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

TARGET_FILE = "tests_e2e/test_e2e_hr_pack_acceptance.py"
EMPLOYEES_REL = "app/packs/employees.py"
SAFETY_REL = "app/kernel/safety.py"
TOOLS_REL = "app/kernel/tools.py"
MAIN_REL = "app/main.py"
LEGACY_LITERAL_REL = "app/packs/_legacy_literals.py"


def _node(cls: str, name: str) -> str:
    return f"{TARGET_FILE}::{cls}::{name}"


#: 每条变异：(名称, [(相对路径, 原文, 替换), ...], 期望变红的用例)
MUTATIONS = [
    (
        "名册里混进写死的岗位（名册不再是包的视图）",
        [(
            EMPLOYEES_REL,
            "    return out\n",
            "    out[\"legacy_desk_agent\"] = EmployeeView(  # 变异: 写死的岗位\n"
            "        employee_id=\"legacy_desk_agent\",\n"
            "        display_name=\"遗留岗位\",\n"
            "    )\n"
            "    return out\n",
        )],
        _node("TestHttpAcceptance", "test_roster_is_exactly_the_pack_employees"),
    ),
    (
        "常驻条款不再补（合规层与包脱钩）",
        [(
            SAFETY_REL,
            "    for notice in safety.always_notices:\n",
            "    for notice in ():  # 变异: 不补常驻条款\n",
        )],
        _node("TestHttpAcceptance", "test_answer_carries_the_hr_always_notice"),
    ),
    (
        "脱敏不再执行（包声明的脱敏规则形同虚设）",
        [(
            SAFETY_REL,
            "    masked = rules.apply(text)\n",
            "    masked = text  # 变异: 不脱敏\n",
        )],
        _node("TestHttpAcceptance", "test_pack_phone_vector_is_masked_in_the_answer"),
    ),
    (
        "转人工受理组写死（受理组不再来自包）",
        [(
            TOOLS_REL,
            "    else:\n        group_id = groups[0].id if groups else \"\"\n",
            "    else:\n        group_id = \"legacy_desk\"  # 变异: 受理组写死\n",
        )],
        _node("TestHttpAcceptance", "test_transfer_lands_on_the_hr_group"),
    ),
    (
        "产品代码里出现包声明的字面量（判据 3 失效）",
        [(
            LEGACY_LITERAL_REL,
            "",
            "# 变异: 产品代码里写死了包声明的受理组 id\n"
            "LEGACY_GROUP_ID = \"hr_acc_desk\"\n",
        )],
        _node("TestProductCodeHasNoDomainLiterals", "test_app_code_has_zero_hr_pack_literals"),
    ),
    (
        "启动期必须连上 Neo4j（判据 1 失效：最小部署起不来）",
        [(
            MAIN_REL,
            "    _import_pack_graph()\n",
            "    from app.kg.queries import get_neo4j_driver\n"
            "    get_neo4j_driver().verify_connectivity()  # 变异: 启动必须连上 Neo4j\n"
            "    _import_pack_graph()\n",
        )],
        _node("TestStartupWithoutNeo4j", "test_process_is_alive_and_serving"),
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试（Windows 上偶发 OSError 22）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _run(test_nodeid: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{test_nodeid}",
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
    """复制一份可运行的 backend 到临时目录（工作树不动）。

    ⚠️ `packs/` 在**仓库根**（不是 backend 下）⇒ 副本里也放在根下，
    否则 IT 包找不到（红因会指向"路径缺失"而不是被测性质）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice2_hracc_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests_e2e", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def _apply(root: Path, edits: list[tuple[str, str, str]]) -> None:
    for rel, old, new in edits:
        path = root / "backend" / rel
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if old:
            if old not in text:
                raise RuntimeError(f"变异锚点没找到: {rel} :: {old[:60]!r}")
            text = text.replace(old, new, 1)
        else:
            text = new + text
        _write_bytes_retry(path, text.encode("utf-8"))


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
    print("=" * 72)
    print("「接入验收守卫」自证红探针")
    print(f"模式: {'就地变异' if args.in_place else '隔离副本'}")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    copy_root = None
    if not args.in_place:
        copy_root = _make_isolated_copy()
        print(f"隔离副本: {copy_root}")

    for idx, (name, edits, nodeid) in enumerate(mutations):
        print(f"\n[{idx + 1}/{len(mutations)}] {name}")
        target_root = BACKEND_ROOT if args.in_place else copy_root
        saved: dict[str, bytes] = {}
        try:
            for rel, _old, _new in edits:
                path = target_root / "backend" / rel
                if path.exists():
                    saved[rel] = path.read_bytes()
            _apply(target_root, edits)
            code, out = _run(nodeid, target_root / "backend")
        except Exception as exc:  # noqa: BLE001 - 探针自身出错也要报出来
            failures.append(f"[{idx}] {name}: 探针执行异常 {type(exc).__name__}: {exc}")
            print(f"  ❌ 探针执行异常: {type(exc).__name__}: {exc}")
            continue
        finally:
            if args.in_place:
                for rel, original in saved.items():
                    _write_bytes_retry(target_root / "backend" / rel, original)

        # ⚠️ 退出码语义（假红比假绿更坏）:
        #   0 = 绿（变异没打红 ⇒ 守卫不成立）
        #   1 = 红（有用例失败/出错）✓
        #   4 = 没有收集到用例（usage error）⇒ **算失败**，不算红
        #   5 = 没有收集到用例 ⇒ 同样算失败
        if code != 1:
            failures.append(f"[{idx}] {name}: 退出码 {code}（不是 1 ⇒ 没变红或不是正常的红）")
            print(f"  ❌ 退出码 {code}（期望 1）")
            print(out[-1500:])
            continue
        short = nodeid.split("::", 1)[1]
        if short not in out:
            failures.append(f"[{idx}] {name}: 变红了，但红因不是目标用例（{short}）")
            print(f"  ❌ 变红了但不是目标用例: {short}")
            print(out[-1500:])
            continue
        print("  ✅ 变红了（目标用例命中）")

    if copy_root is not None:
        shutil.rmtree(copy_root, ignore_errors=True)

    print("\n" + "=" * 72)
    if failures:
        print(f"❌ {len(failures)}/{len(mutations)} 条没打红:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"✅ {len(mutations)}/{len(mutations)} 条变异全部自证红")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
