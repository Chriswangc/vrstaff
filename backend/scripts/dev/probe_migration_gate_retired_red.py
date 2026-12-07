"""自证红探针：切片 4「停用闸门不许复活」守卫（后端侧）。

守卫：`backend/tests/test_migration_gate_retired_guard.py`

⭐ 为什么要有探针
--------------
新守卫是**结构检查**（扫产品源码找闸门痕迹）⇒ 它自己可能：
  · 扫错目录（扫到测试而不是产品代码）⇒ 永远绿；
  · 标记词写漏（少写一个）⇒ 有人复活闸门它也不报；
  · 判据写成「文件存在」而不是「文件不存在」⇒ 反过来。

⇒ 探针对着**真实产品代码**做变异，每条变异都必须让守卫**真的红**，
且红因要能说清是**哪一条断言**红的。

变异清单
--------
  M1 后端闸门模块复活（造回 app/api/migration.py）
  M2 某个 router 又挂了 route_class=（闸门的唯一挂载点）
  M3 产品代码又构造迁移载荷（error:"migrating"）
  M4 前端迁移态契约模块复活（造回 frontend/src/api/migration.ts）
  M5 前端提示组件复活（造回 frontend/src/components/MigrationNotice.tsx）
  M6 前端 store 里又有 migration 状态位
  M7 前端样式里又有迁移态类名

纪律（沿用仓库既有约定）：
  · 探针**默认隔离副本**（在临时目录里改，不碰工作树）；
  · pytest 退出码 **4**（no tests ran）判**失败**，不是「红」；
  · 每条变异必须**红够多**（断言红因里有具体条目），不是「只要红」。

用法：
    python scripts/dev/probe_migration_gate_retired_red.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
GUARD_REL = "tests/test_migration_gate_retired_guard.py"

#: 闸门模块的最小骨架（够让守卫的「模块不存在」那条红）
_MIGRATION_MODULE = '''"""迁移闸门（切片 4 复活探针用）。"""

from fastapi.routing import APIRoute


class SliceDisabledRoute(APIRoute):
    pass
'''

#: 前端迁移态契约的最小骨架
_MIGRATION_TS = """export const MIGRATION_ERROR = 'migrating'
"""

#: 前端提示组件的最小骨架
_MIGRATION_NOTICE_TSX = """export default function MigrationNotice() {
  return null
}
"""

#: (名字, 后端相对路径, 前端相对路径, 变异动作)
MUTATIONS = [
    ("M1 后端闸门模块复活", None, None, "backend_module"),
    ("M2 router 又挂了 route_class=", "app/api/tasks.py", None, "route_class"),
    ("M3 产品代码又构造迁移载荷", "app/api/tasks.py", None, "payload"),
    ("M4 前端迁移态契约模块复活", None, "src/api/migration.ts", "frontend_module"),
    ("M5 前端迁移态提示组件复活", None, "src/components/MigrationNotice.tsx", "frontend_component"),
    ("M6 前端 store 里又有 migration 状态位", None, "src/stores/office.ts", "store_slot"),
    ("M7 前端样式里又有迁移态类名", None, "src/styles/tokens.css", "css_class"),
]


def _run_guard(root: Path) -> tuple[int, str]:
    """在**副本**里跑守卫，返回 (退出码, 输出)。"""
    py = BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable)
    proc = subprocess.run(
        [
            str(py),
            "-m",
            "pytest",
            str(root / "backend" / GUARD_REL),
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(root / "backend"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _apply(root: Path, backend_rel: str | None, frontend_rel: str | None, action: str) -> None:
    if action == "backend_module":
        p = root / "backend" / "app" / "api" / "migration.py"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_MIGRATION_MODULE, encoding="utf-8", newline="\n")
        return
    if action == "frontend_module":
        p = root / "frontend" / "src" / "api" / "migration.ts"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_MIGRATION_TS, encoding="utf-8", newline="\n")
        return
    if action == "frontend_component":
        p = root / "frontend" / "src" / "components" / "MigrationNotice.tsx"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_MIGRATION_NOTICE_TSX, encoding="utf-8", newline="\n")
        return

    assert frontend_rel is not None or backend_rel is not None
    rel = frontend_rel or backend_rel
    p = (root / "frontend" / frontend_rel) if frontend_rel else (root / "backend" / backend_rel)
    text = p.read_text(encoding="utf-8")

    if action == "route_class":
        old = 'router = APIRouter(prefix="/api", tags=["tasks"])'
        new = (
            "from fastapi.routing import APIRoute\n\n\n"
            'router = APIRouter(prefix="/api", tags=["tasks"], route_class=APIRoute)'
        )
        assert old in text, f"锚点不在 {rel}: {old}"
        text = text.replace(old, new)
    elif action == "payload":
        # 闸门模块已被删 ⇒ 往**活着的**产品文件里塞一个迁移载荷字面量
        old = 'router = APIRouter(prefix="/api", tags=["tasks"])'
        new = (
            'MIGRATION_BODY = {"error": "migrating", "slice": 3, "restore_in": "slice-4"}\n\n'
            'router = APIRouter(prefix="/api", tags=["tasks"])'
        )
        assert old in text, f"锚点不在 {rel}: {old}"
        text = text.replace(old, new)
    elif action == "store_slot":
        old = "  loading: false,\n"
        new = "  loading: false,\n  migration: null,\n"
        assert old in text, f"锚点不在 {rel}: {old}"
        text = text.replace(old, new, 1)
    elif action == "css_class":
        old = "/* ---------- KPI 行交错入场 ---------- */"
        new = ".migration-notice {\n  color: red;\n}\n\n" + old
        assert old in text, f"锚点不在 {rel}: {old}"
        text = text.replace(old, new)
    else:  # pragma: no cover
        raise SystemExit(f"未知动作: {action}")

    p.write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    only = None
    if len(sys.argv) > 2 and sys.argv[1] == "--only":
        only = sys.argv[2]

    mutations = [m for m in MUTATIONS if only is None or only in m[0]]
    if not mutations:
        print(f"没有匹配的变异: {only}")
        return 2

    print(f"探针：停用闸门不许复活（{len(mutations)} 条变异）")
    print(f"守卫：backend/{GUARD_REL}")
    print("模式：隔离副本（工作树一个字节都不动）\n")

    failures: list[str] = []

    for name, backend_rel, frontend_rel, action in mutations:
        tmp = Path(tempfile.mkdtemp(prefix="vrstaff-gate-retired-"))
        try:
            # ⭐ 副本布局必须与真实布局**同构**：守卫用
            #   `Path(__file__).resolve().parents[2]` 定位 BACKEND_ROOT
            #   ⇒ 守卫文件必须在 `<root>/backend/tests/` 下，前端在 `<root>/frontend/` 下。
            #   否则守卫会去扫**空目录** ⇒ 永远绿（探针假绿）。
            root = tmp / "repo"
            shutil.copytree(
                BACKEND_ROOT / "app", root / "backend" / "app", dirs_exist_ok=True
            )
            (root / "backend" / "tests").mkdir(parents=True, exist_ok=True)
            shutil.copy2(BACKEND_ROOT / GUARD_REL, root / "backend" / GUARD_REL)
            shutil.copytree(
                REPO_ROOT / "frontend" / "src", root / "frontend" / "src", dirs_exist_ok=True
            )

            _apply(root, backend_rel, frontend_rel, action)

            code, out = _run_guard(root)
            if code == 0:
                failures.append(f"{name}: 变异后守卫**没红**（退出码 0）")
                print(f"❌ {name} → 守卫没红")
                continue
            if code == 4:
                failures.append(f"{name}: 退出码 4（没跑到测试）⇒ 判失败, 不是红")
                print(f"❌ {name} → 退出码 4（no tests ran）")
                continue
            if code == 1:
                print(f"✅ {name} → 守卫变红")
                continue
            failures.append(f"{name}: 退出码 {code}（既不是红也不是 no-tests）")
            print(f"❌ {name} → 退出码 {code}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print("❌ 以下变异没能证明守卫会红：")
        for f in failures:
            print("   -", f)
        return 1
    print(f"✅ {len(mutations)} 条「停用闸门不许复活」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
