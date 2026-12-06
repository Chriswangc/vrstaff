#!/usr/bin/env python
"""「拓展只读 + 包驱动」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
这一层最容易「看起来能用、其实不成立」：写接口挂回来了、库里又有了第二份
server 定义、启动期又播种了、列表里混进了包里没有的 server、风险档出现
第二份、绑定岗位不是包里的声明、前端又出现写入口 —— 而这些**都不会报错**，
只会让「拓展页是只读的」「server 的真相在包里」变成一句空话。

本脚本对**产品代码**（`app/api/extensions.py` / `app/main.py`）、
**前端源码**（`frontend/src/api/extensions.ts` / `components/ExtensionManager.tsx`）
做真实变异：改 → 跑守卫 → 必须变红 → 还原。

八条变异对应八条「只读 / 包驱动」悄悄失效的路：
  ① 挂回写路由（新建扩展）
  ② 产品代码里又出现 `extensions` 表的读写（第二份真相源）
  ③ 启动期又播种 server
  ④ 列表里出现包里没有的 server
  ⑤ 风险档出现第二份（界面显示一份、ActionBus 读另一份）
  ⑥ 绑定岗位不是包里的声明
  ⑦ 前端 API 又出现写调用
  ⑧ 前端页面又出现写入口

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` +
    `frontend/src/` 到临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_extension_readonly_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/test_extension_readonly_pack_guard.py"
EXT_REL = "app/api/extensions.py"
MAIN_REL = "app/main.py"
API_TS_REL = "frontend/src/api/extensions.ts"
PAGE_TSX_REL = "frontend/src/components/ExtensionManager.tsx"


def _node(name: str) -> str:
    """用例的 node id（**不带**文件名 —— 文件名由运行器拼）。"""
    return name


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "写路由挂回来了（POST /api/extensions）",
        EXT_REL,
        [(
            '@router.get("", response_model=dict)\n',
            '@router.post("", response_model=dict)  # 变异: 挂回写路由\n',
        )],
        _node("test_only_list_and_probe_routes_exist"),
        TARGET_FILE,
    ),
    (
        "产品代码里又写了 extensions 表（第二份真相源）",
        EXT_REL,
        [(
            "    conn.executescript(_PROBE_SCHEMA)\n",
            '    conn.executescript("CREATE TABLE IF NOT EXISTS extensions (id TEXT PRIMARY KEY);")\n',
        )],
        _node("test_product_code_never_writes_the_extensions_table"),
        TARGET_FILE,
    ),
    (
        "启动期又播种 server",
        MAIN_REL,
        [(
            "    #    ⇒ 这里不再注册任何 server；启动期只做**包工具发现**（见 `_import_pack_tools`）。\n",
            "    #    ⇒ 这里不再注册任何 server；启动期只做**包工具发现**（见 `_import_pack_tools`）。\n"
            "    ensure_builtin_mcp_servers()  # 变异: 启动期又播种\n",
        )],
        _node("test_startup_does_not_seed_any_server"),
        TARGET_FILE,
    ),
    (
        "列表里出现包里没有的 server",
        EXT_REL,
        [(
            "    return rows\n",
            '    rows.append({"id": "ghost_server", "name": "幽灵", "description": "",\n'
            '                 "type": "mcp", "builtin": False, "risk": "READ",\n'
            '                 "bound_roles": [], "config": {}, "status": "unknown",\n'
            '                 "status_detail": "", "probed_at": None})  # 变异: 混入幽灵 server\n'
            "    return rows\n",
        )],
        _node("test_every_row_comes_from_the_pack"),
        TARGET_FILE,
    ),
    (
        "风险档出现第二份（界面显示 WRITE，ActionBus 读包里的那一份）",
        EXT_REL,
        [(
            '                "risk": binding.risk,\n',
            '                "risk": "WRITE",  # 变异: 风险档出现第二份\n',
        )],
        _node("test_risk_has_exactly_one_source"),
        TARGET_FILE,
    ),
    (
        "绑定岗位不是包里的声明",
        EXT_REL,
        [(
            '                "bound_roles": list(roles.get(binding.server_id) or []),\n',
            '                "bound_roles": [],  # 变异: 绑定岗位与包脱钩\n',
        )],
        _node("test_bound_roles_come_from_the_pack_declaration"),
        TARGET_FILE,
    ),
    (
        "前端 API 又出现写调用",
        API_TS_REL,
        [(
            "export async function listExtensions() {",
            "export async function createExtension() { return {} }  // 变异: 写接口回来了\n"
            "export async function listExtensions() {",
        )],
        _node("test_frontend_api_has_no_write_calls"),
        TARGET_FILE,
    ),
    (
        "前端页面又出现写入口",
        PAGE_TSX_REL,
        [(
            "export default function ExtensionManager() {",
            "const openCreate = () => {}  // 变异: 又出现了创建入口\n"
            "export default function ExtensionManager() {",
        )],
        _node("test_frontend_page_has_no_write_entry_points"),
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
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ `packs/` 在**仓库根**、`frontend/` 也在仓库根 ⇒ 副本里保持同样的
    相对位置，否则守卫会 FileNotFoundError（红因指向"路径缺失"而不是被测性质）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice2_extreadonly_"))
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
    touched: dict[str, bytes] = {}
    print("=" * 72)
    print("「拓展只读 + 包驱动」守卫 自证红探针")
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
            path = _resolve(root, rel_path)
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
    print(f"✅ {len(mutations)} 条「拓展只读 + 包驱动」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
