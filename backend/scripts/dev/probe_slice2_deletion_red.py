#!/usr/bin/env python
"""「切片 2 · 2e 删除清单」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
删除清单这一层最容易「看起来删了」：
  · 死旋钮被塞回配置里；
  · 演示 MCP server 的脚本被放回去；
  · 代码里又引用起被删掉的脚本（文件没了，引用还在 ⇒ 运行时才炸）；
  · 前端又画起手绘头像 / 又写死一整套办公室坐姿像；
  · tokens.css 里又出现按岗位分叉的颜色；
  · 变异注册表里又有一条锚在**已删文件**上（no-op ⇒ 静默失效）。
这些**都不会自己报错** ⇒ 只会让「删除清单已经完成」变成一句空话。

本脚本对**真实产品代码**做变异：改 → 跑守卫 → 必须变红 → 还原。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `mcp_servers/` +
    `packs/` + `frontend/src/` 到临时目录，在副本里变异与运行 ——
    **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_slice2_deletion_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/test_slice2_deletion_guard.py"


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


def _restore(path: Path, original: bytes | None, mutated: bytes | None) -> str | None:
    """把产品文件还原成 `original`; 返回一条告警文案（None = 干净还原）。

    ⚠️ `original is None` ⇒ 这个文件是探针**新建**的 ⇒ 还原 = 删掉它。
    """
    if original is None:
        if path.exists():
            path.unlink()
        return None
    current = path.read_bytes()
    if current == original:
        return None
    if mutated is not None and current != mutated:
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


#: 每条变异：(名称, 目标相对路径, [(原文, 替换), ...], 期望变红的用例)
#: ⚠️ 原文为 "" ⇒ 该文件由探针**新建**。
MUTATIONS = [
    (
        "死旋钮被塞回配置里",
        "app/config.py",
        [(
            "    LLM_PRICE_CURRENCY: str = \"CNY\"\n",
            "    LLM_PRICE_CURRENCY: str = \"CNY\"\n"
            "    CHIEF_CONSULT_ENABLED: bool = False  # 变异: 死旋钮复活\n",
        )],
        "test_config_has_no_dead_orchestration_knobs",
    ),
    (
        "演示 MCP server 脚本被放回去",
        "mcp_servers/finance_server.py",
        [("", "# 变异: 演示 server 复活\n")],
        "test_demo_mcp_servers_are_gone",
    ),
    (
        "代码里又引用起被删掉的脚本",
        "scripts/dev/_probe_ref.py",
        [("", "SCRIPT = 'ops_server.py'  # 变异: 引用已删脚本\n")],
        "test_no_code_references_the_deleted_files",
    ),
    (
        "前端又画起手绘头像",
        "frontend/src/components/EmployeeAvatar.tsx",
        [(
            "/** FNV-1a 32 位哈希 —— 确定性, 跨会话稳定 */\n",
            "const EMPLOYEE_AVATARS = { it_support: null }  // 变异: 注册表复活\n"
            "/** FNV-1a 32 位哈希 —— 确定性, 跨会话稳定 */\n",
        )],
        "test_frontend_has_no_role_specific_art_assets",
    ),
    (
        "前端又写死一整套办公室坐姿像",
        "frontend/src/assets/office/people.tsx",
        [(
            "/** 一名办公室员工的坐姿像零件 */\n",
            "const OFFICE_PEOPLE = { it_support: null }  // 变异: 坐姿像注册表复活\n"
            "/** 一名办公室员工的坐姿像零件 */\n",
        )],
        "test_frontend_has_no_role_specific_art_assets",
    ),
    (
        "tokens.css 里又出现岗位色",
        "frontend/src/styles/tokens.css",
        [(
            "  --office-person-fallback-cloth: #8A93A3;\n",
            "  --office-person-fallback-cloth: #8A93A3;\n"
            "  --emp-it-support: #8A93A3;  /* 变异: 岗位色复活 */\n",
        )],
        "test_tokens_have_no_role_specific_colors",
    ),
    (
        "变异注册表里又有一条锚在已删文件上",
        "scripts/dev/verify_e2e_catches_regressions.py",
        [(
            'BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx"',
            'BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar_GONE.tsx"',
        )],
        "test_mutation_registry_targets_all_exist",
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
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ `packs/` 与 `frontend/` 在**仓库根** ⇒ 副本里保持同样的相对位置,
    否则守卫会 FileNotFoundError（红因指向"路径缺失"而不是被测性质）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice2_deletion_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts", "mcp_servers"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    for rel in ("packs", "frontend/src"):
        src = REPO_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    return tmp


def _resolve(root: Path, rel_path: str) -> Path:
    """相对路径 → 副本里的绝对路径（`packs/`、`frontend/` 在仓库根）。"""
    if rel_path.startswith(("packs/", "frontend/")):
        return root.parent / rel_path
    return root / rel_path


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
    touched: dict[str, bytes | None] = {}
    print("=" * 72)
    print("「切片 2 · 2e 删除清单」守卫 自证红探针")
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
            path = _resolve(root, rel_path)
            original: bytes | None = path.read_bytes() if path.exists() else None
            touched.setdefault(rel_path, original)
            mutated = original
            missing = False
            for old, new in edits:
                if old == "":
                    mutated = new.encode("utf-8")
                    continue
                if mutated is None or old.encode("utf-8") not in mutated:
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
        for rel_path, original_bytes in touched.items():
            p = _resolve(root, rel_path)
            if original_bytes is None:
                if p.exists():
                    failures.append(f"{rel_path}: 收尾自检发现探针新建的文件**没删掉** ⇒ 请人工核对")
                continue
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
    print(f"✅ {len(mutations)} 条「删除清单」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
