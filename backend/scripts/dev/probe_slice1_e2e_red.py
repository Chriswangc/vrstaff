#!/usr/bin/env python
"""切片 1 桶 H（E2E 分诊）迁移守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

桶 H 修的是 `backend/tests_e2e/` 里 9 条因「切片 1 停用闸门」而失效的
E2E 守卫（认证 2 条 + RBAC 5 条 + 迁移闸门 2 条）。处置口径是**换探针**：
被守的不变量一条不弱化，但探针端点换成**仍然活着**的受保护端点。

本脚本对这些**改写后的** E2E 守卫做真实变异：改产品代码 → 跑那条 E2E
守卫（真实起 uvicorn 子进程 + 真实 HTTP）→ 必须变红 → 还原 → 记录红因。

运行模式
--------
**只有隔离副本模式**：把 `backend/` + 仓库根 `packs/` + 根 `pyproject.toml`
复制到临时目录，在副本里变异与运行 ⇒ **工作树一个字节都不动**。
⚠️ E2E 与进程内测试不同：它会起真实后端子进程、改产品代码 ⇒ 就地模式
会与并行跑的 pytest 互相干扰 ⇒ 本脚本**不提供**就地模式。

用法：
    python backend/scripts/dev/probe_slice1_e2e_red.py [--only 0,1,2]
退出码：0 = 每条守卫都成功变红过一次（副本已删除）。

⚠️ 运行前请确认**没有别的 pytest 在跑**（E2E 会起真实后端子进程）。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent

#: 每条变异：
#:   (名称, [(目标文件(相对 backend), [(原文, 替换), ...]), ...], 期望变红的 E2E 节点)
#:
#: ⚠️ 每条变异必须**单独**打红**它对应的守卫** ⇒ 锚点要唯一。
#: ⚠️ 支持**跨文件**变异：有些真实的「闸门越界」场景需要两个文件同时改
#:    （停用清单 + 让那个 router 挂上闸门路由类）—— 单文件改不出来。
MUTATIONS: list[tuple[str, list[tuple[str, list[tuple[str, str]]]], str]] = [
    # ---------- 认证：探针换成活端点后，"未认证 ⇒ 401" 仍然被守着 ----------
    (
        "缺 token 不再 401（改成 403）",
        [("app/api/deps.py", [(
            '            status_code=status.HTTP_401_UNAUTHORIZED,\n'
            '            detail="Missing authentication token",\n',
            '            status_code=status.HTTP_403_FORBIDDEN,\n'
            '            detail="Missing authentication token",\n',
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestAuthFlow::test_protected_endpoint_without_token_401",
    ),
    (
        "坏 token 不再 401（改成 403）",
        [("app/api/deps.py", [(
            '            status_code=status.HTTP_401_UNAUTHORIZED,\n'
            '            detail="Invalid or expired token",\n',
            '            status_code=status.HTTP_403_FORBIDDEN,\n'
            '            detail="Invalid or expired token",\n',
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestAuthFlow::test_garbage_token_401",
    ),
    (
        "停用闸门完全失效（停用端点不再 503）",
        [("app/api/migration.py", [(
            "            restore_in = disabled_restore_in(request.url.path)\n"
            "            if restore_in:\n"
            "                return migration_response(restore_in)\n",
            "            restore_in = disabled_restore_in(request.url.path)\n"
            "            if False:\n"
            "                return migration_response(restore_in)\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestAuthFlow::test_disabled_endpoint_returns_503_not_401",
    ),
    # ---------- RBAC：权限层仍在，必须真的拦得住 / 放得过 ----------
    (
        "权限层变成「一律拒绝」（有权限的角色也进不去）",
        [("app/api/deps.py", [(
            "        if not user.has_permission(code):\n",
            "        if True:\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_permission_model_is_not_blanket_deny",
    ),
    (
        "权限层变成「一律放行」（缺权限的角色也进得去）",
        [("app/api/deps.py", [(
            "        if not user.has_permission(code):\n",
            "        if False:\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_viewer_cannot_manage_users",
    ),
    (
        "viewer 被授予 user:manage（缺权限的角色不再被拦）",
        [("app/rbac.py", [(
            '    "viewer": {\n'
            '        "doc:read:public",\n'
            '        "task:read",\n'
            "    },\n",
            '    "viewer": {\n'
            '        "doc:read:public",\n'
            '        "task:read",\n'
            '        "user:manage",\n'
            "    },\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_viewer_cannot_manage_users",
    ),
    (
        "editor 被授予 user:manage（审批/管理权与执行权不再分离）",
        [("app/rbac.py", [(
            '        "task:read",\n'
            '        "task:create",\n'
            '        "action:execute",\n'
            "    },\n",
            '        "task:read",\n'
            '        "task:create",\n'
            '        "action:execute",\n'
            '        "user:manage",\n'
            "    },\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_editor_cannot_manage_users",
    ),
    (
        "权限层用 404 表达「缺权限」（越权被伪装成资源不存在）",
        [("app/api/deps.py", [(
            "            raise HTTPException(\n"
            "                status_code=status.HTTP_403_FORBIDDEN,\n"
            '                detail=f"Missing permission: {code}",\n'
            "            )\n",
            "            raise HTTPException(\n"
            "                status_code=status.HTTP_404_NOT_FOUND,\n"
            '                detail=f"Missing permission: {code}",\n'
            "            )\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_permission_check_precedes_resource_existence",
    ),
    (
        "viewer 被授予 doc:write（写权限位不再只给 editor/admin）",
        [("app/rbac.py", [(
            '    "viewer": {\n'
            '        "doc:read:public",\n'
            '        "task:read",\n'
            "    },\n",
            '    "viewer": {\n'
            '        "doc:read:public",\n'
            '        "task:read",\n'
            '        "doc:write",\n'
            "    },\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_editor_write_permission_passes_while_viewer_is_blocked",
    ),
    (
        "viewer 失去 task:read（只读权限位被摘掉）",
        [("app/rbac.py", [(
            '    "viewer": {\n'
            '        "doc:read:public",\n'
            '        "task:read",\n'
            "    },\n",
            '    "viewer": {\n'
            '        "doc:read:public",\n'
            "    },\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_viewer_has_read_only_permission_bit",
    ),
    (
        "/api/auth/me 不再回传权限位（矩阵对账无从谈起）",
        [("app/api/auth.py", [(
            "        permissions=sorted(user.permissions),\n",
            "        permissions=[],\n",
        )])],
        "tests_e2e/test_e2e_health_auth.py::TestRbac::test_role_permission_matrix_is_visible_over_http",
    ),
    # ---------- 迁移闸门：前缀匹配 + 枚举 + 先于鉴权 + 不许越界 ----------
    (
        "停用前缀不再前缀匹配（子路径漏网）",
        [("app/api/migration.py", [(
            '        if path == prefix or path.startswith(prefix + "/"):\n',
            '        if path == prefix:\n',
        )])],
        "tests_e2e/test_e2e_migration_gate.py::TestDisabledPathsReturn503::test_registered_sub_path_is_also_503",
    ),
    (
        "停用闸门完全失效（枚举守卫失守）",
        [("app/api/migration.py", [(
            "            restore_in = disabled_restore_in(request.url.path)\n"
            "            if restore_in:\n"
            "                return migration_response(restore_in)\n",
            "            restore_in = disabled_restore_in(request.url.path)\n"
            "            if False:\n"
            "                return migration_response(restore_in)\n",
        )])],
        "tests_e2e/test_e2e_migration_gate.py::TestEveryRegisteredDisabledRouteIs503::test_every_registered_disabled_route_returns_503",
    ),
    (
        "闸门改成「先鉴权后停用」（admin 拿到真实端点而不是 503）",
        [("app/api/migration.py", [(
            "            restore_in = disabled_restore_in(request.url.path)\n"
            "            if restore_in:\n",
            "            restore_in = disabled_restore_in(request.url.path)\n"
            '            if restore_in and not request.headers.get("authorization"):\n',
        )])],
        "tests_e2e/test_e2e_migration_gate.py::TestDisabledPathsIgnoreRole::test_admin_gets_503_not_403",
    ),
    (
        "闸门越界到管理端点（停用清单加 /api/admin + admin router 挂闸门）",
        [
            ("app/api/migration.py", [(
                '    ("/api/employees", "slice-2"),\n',
                '    ("/api/employees", "slice-2"),\n'
                '    ("/api/admin", "slice-2"),\n',
            )]),
            ("app/api/admin.py", [
                (
                    "from app.api.deps import UserContext, require_permission\n",
                    "from app.api.deps import UserContext, require_permission\n"
                    "from app.api.migration import SliceDisabledRoute\n",
                ),
                (
                    'router = APIRouter(prefix="/api/admin", tags=["admin"])\n',
                    'router = APIRouter(\n'
                    '    prefix="/api/admin", tags=["admin"], route_class=SliceDisabledRoute\n'
                    ")\n",
                ),
            ]),
        ],
        "tests_e2e/test_e2e_migration_gate.py::TestLivePathsKeepWorking::test_admin_users_is_not_503",
    ),
    (
        "闸门越界到文档端点（停用清单加 /api/documents + documents router 挂闸门）",
        [
            ("app/api/migration.py", [(
                '    ("/api/employees", "slice-2"),\n',
                '    ("/api/employees", "slice-2"),\n'
                '    ("/api/documents", "slice-2"),\n',
            )]),
            ("app/api/documents.py", [
                (
                    "from app.api.deps import UserContext, get_current_user, require_permission\n",
                    "from app.api.deps import UserContext, get_current_user, require_permission\n"
                    "from app.api.migration import SliceDisabledRoute\n",
                ),
                (
                    'router = APIRouter(prefix="/api/documents", tags=["documents"])\n',
                    'router = APIRouter(\n'
                    '    prefix="/api/documents", tags=["documents"], route_class=SliceDisabledRoute\n'
                    ")\n",
                ),
            ]),
        ],
        "tests_e2e/test_e2e_migration_gate.py::TestLivePathsKeepWorking::test_documents_is_not_503",
    ),
    (
        "迁移载荷不再是扁平的（前端要多剥一层）",
        [("app/api/migration.py", [(
            '    return {"error": "migrating", "slice": SLICE, "restore_in": restore_in}\n',
            '    return {"detail": {"error": "migrating", "slice": SLICE, "restore_in": restore_in}}\n',
        )])],
        "tests_e2e/test_e2e_migration_gate.py::TestDisabledPathsReturn503::test_path_is_503_with_migration_payload",
    ),
    (
        "普通对话也被闸门误伤（identity 闸门判据放宽）",
        [("app/api/migration.py", [(
            '    if payload.get("employee_id"):\n',
            '    if True:\n',
        )])],
        "tests_e2e/test_e2e_migration_gate.py::TestLivePathsKeepWorking::test_plain_chat_is_not_503",
    ),
    (
        "员工对话不再被停用（identity 闸门漏判）",
        [("app/api/migration.py", [(
            '    if payload.get("employee_id"):\n',
            '    if False:\n',
        )])],
        "tests_e2e/test_e2e_migration_gate.py::TestIdentityChatGate::test_employee_chat_is_503",
    ),
    (
        "任务身份对话不再被停用（identity 闸门漏判）",
        [("app/api/migration.py", [(
            '    if payload.get("task_id"):\n',
            '    if False:\n',
        )])],
        "tests_e2e/test_e2e_migration_gate.py::TestIdentityChatGate::test_task_chat_is_503",
    ),
]


def _run(node: str, cwd: Path) -> tuple[int, str]:
    """跑一条 E2E 节点（真实起 uvicorn 子进程 + 真实 HTTP）。"""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            node,
            "-m",
            "e2e",
            "--offline-llm",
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
    """复制一份可运行的 backend 到临时目录（工作树不动）。

    ⚠️ 布局必须与仓库一致：
      · `app/packs/loader.py` 用 `parents[3]` 找**仓库根**的 `packs/`
        ⇒ 副本里 `packs/` 必须与 `backend/` 同级。
      · 仓库根 `pyproject.toml` 带着 `[tool.pytest.ini_options]`
        （markers / addopts）⇒ 必须一起复制，否则 `--strict-markers`
        会把 `e2e` marker 判成未知。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice1_triage_h_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "tests_e2e", "scripts", "data", "mcp_servers"):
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--only",
        default="",
        help="只跑序号在逗号分隔列表里的变异（如 '0,1,2'）—— 便于单独复测某一条",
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
    print("桶 H E2E 迁移守卫自证红探针（每条守卫都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    root = tmp_root / "backend"
    try:
        for name, file_edits, node in mutations:
            # ⚠️ 按**字节**读写：`Path.write_text` 在 Windows 上会把 '\n' 翻译成
            #   '\r\n'，于是"还原"之后文件内容一样、行尾却变了。
            originals: list[tuple[Path, bytes]] = []
            missing = False
            for rel_path, edits in file_edits:
                path = root / rel_path
                original = path.read_bytes()
                originals.append((path, original))
                mutated = original
                for old, new in edits:
                    if old.encode("utf-8") not in mutated:
                        failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel_path}")
                        print(f"[SKIP] {name} —— 锚点没找到（{rel_path}）")
                        missing = True
                        break
                    mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
                if missing:
                    break
                path.write_bytes(mutated)
            if missing:
                continue
            try:
                code, out = _run(node, root)
            finally:
                for path, original in originals:
                    path.write_bytes(original)

            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {node}")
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
    print(f"✅ {len(mutations)} 条桶 H E2E 迁移守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
