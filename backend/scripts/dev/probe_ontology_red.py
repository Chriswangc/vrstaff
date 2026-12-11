#!/usr/bin/env python
"""「本体模块」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
本体模块最容易「看起来在守」的地方（全部**不会自己报错**）：

  · 端点漏挂权限码 / 读权限能写 ⇒ 越权改本体, 审计里看不出是谁放的行;
  · zones 的 AO 用户 id 闸被摘 ⇒ 语义不明的 4xx, 界面只能猜;
  · AO 拒了 VRstaff 的凭据被透传成 403 ⇒ 前端把"凭据配错"演成"你没权限";
  · 全量重建的三道闸被摘 ⇒ 一条命令把人工编辑全毁掉, 且没有任何报错;
  · 快照失败仍继续生成 ⇒ 兜底形同虚设;
  · ingestion 调用带上了凭据头 ⇒ 把服务账号 token 发给一个无鉴权服务;
  · loader 的 `ontology.connection` 校验被摘 ⇒ 界面上"空"与"没配"分不清;
  · 本体模块里冒出 DDL / dbx ⇒ VRstaff 开始自建本体表, 两份真相源漂移;
  · 术语编辑面冒出 `synonyms` ⇒ 凭空多出一个 AO 根本不认的面;
  · 凭据默认值被写死 ⇒ 真实 token 进 git。

本脚本对**真实产品代码**做变异：改 → 跑守卫 → 必须变红 → 还原。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `alembic/` + `packs/` 等到
    临时目录, 在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异, 跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_ontology_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次；1 = 有守卫没能自证红。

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

API_ONTOLOGY = "app/api/ontology.py"
SERVICE = "app/ontology/service.py"
CLIENT = "app/ontology/client.py"
SNAPSHOTS = "app/ontology/snapshots.py"
LOADER = "app/packs/loader.py"
CONFIG = "app/config.py"
PACK_YAML = "packs/it_support/pack.yaml"

T_API = "tests/test_ontology_api.py"
T_CLIENT = "tests/test_ontology_client.py"
T_PACK = "tests/test_ontology_pack_schema.py"
T_GUARD = "tests/test_ontology_guard.py"
T_PARITY = "tests/test_permission_catalog_parity.py"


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


#: 每条变异：(名称, 目标相对**仓库根**的路径, [(原文, 替换), ...], 守卫文件, 期望变红的用例)
MUTATIONS: list[tuple[str, str, list[tuple[str, str]], str, str]] = [
    (
        "端点漏挂权限码",
        f"backend/{API_ONTOLOGY}",
        [(
            "def list_terms(request: Request, user: UserContext = READ) -> Response:",
            "def list_terms(request: Request) -> Response:  # 变异: 权限被摘掉",
        )],
        T_GUARD,
        "test_every_endpoint_requires_a_permission",
    ),
    (
        "写权限降级成读权限",
        f"backend/{API_ONTOLOGY}",
        [(
            'WRITE = Depends(require_permission("ontology:manage"))',
            'WRITE = Depends(require_permission("ontology:read"))  # 变异',
        )],
        T_GUARD,
        "test_read_permission_cannot_write",
    ),
    (
        "读权限被升级成写权限",
        f"backend/{API_ONTOLOGY}",
        [(
            'READ = Depends(require_permission("ontology:read"))',
            'READ = Depends(require_permission("ontology:manage"))  # 变异',
        )],
        T_GUARD,
        "test_read_permission_cannot_write",
    ),
    (
        "zones 的 AO 用户 id 闸被摘掉",
        f"backend/{API_ONTOLOGY}",
        [(
            "    blocked = _require_user_id()\n    if blocked is not None:\n        return blocked\n"
            "    return _proxy(\"GET\", \"/api/zones\"",
            "    blocked = _require_user_id()\n    if False:  # 变异: 闸被摘掉\n"
            "        return blocked\n    return _proxy(\"GET\", \"/api/zones\"",
        )],
        T_API,
        "test_zones_without_user_id_returns_explicit_503",
    ),
    (
        "AO 拒凭据被透传成 403",
        f"backend/{API_ONTOLOGY}",
        [(
            "    if resp.status in (401, 403):",
            "    if resp.status in ():  # 变异: 凭据被拒原样透传",
        )],
        T_API,
        "test_ao_rejecting_our_credentials_is_502_not_403",
    ),
    (
        "AO 5xx 被原样透传",
        f"backend/{API_ONTOLOGY}",
        [(
            "    if resp.status >= 500:",
            "    if False:  # 变异: 5xx 不翻译",
        )],
        T_API,
        "test_ao_5xx_is_translated_to_502",
    ),
    (
        "全量重建的二次确认被摘掉",
        f"backend/{SERVICE}",
        [("        if not confirm:", "        if False:  # 变异: 确认闸被摘掉")],
        T_API,
        "test_rebuild_requires_explicit_confirm",
    ),
    (
        "全量重建的快照闸被摘掉",
        f"backend/{SERVICE}",
        [(
            "        if snapshot is None:",
            "        if False:  # 变异: 快照闸被摘掉",
        )],
        T_API,
        "test_rebuild_requires_a_known_snapshot",
    ),
    (
        "全量重建的新鲜度闸被摘掉",
        f"backend/{SERVICE}",
        [(
            "        if snapshot.age_seconds > self._rebuild_ttl:",
            "        if False:  # 变异: 新鲜度闸被摘掉",
        )],
        T_API,
        "test_rebuild_rejects_a_stale_snapshot",
    ),
    (
        "快照失败仍然继续生成",
        f"backend/{SERVICE}",
        # ⭐ 必须**两道闸一起摘**: `_snapshot_before_generate` 有两道兜底
        #   （`resp.ok` 与 `saved is None`）。只摘第一道时第二道会接住
        #   ⇒ 行为没变 ⇒ 守卫仍然绿（那就是变异写错了, 不是守卫松）。
        [(
            "        if not resp.ok:\n"
            "            raise GenerationFailed(\n"
            "                f\"生成前导出快照失败（AO 返回 {resp.status}）, 已中止生成\"\n"
            "            )",
            "        if False:  # 变异: 快照失败也继续生成\n"
            "            raise GenerationFailed(\n"
            "                f\"生成前导出快照失败（AO 返回 {resp.status}）, 已中止生成\"\n"
            "            )",
        ), (
            "        if saved is None:  # pragma: no cover - snapshot=True 时不会为 None",
            "        if False:  # 变异: 快照没落盘也继续",
        )],
        T_API,
        "test_snapshot_failure_blocks_generation",
    ),
    (
        "AO 正在编译时仍允许再触发",
        f"backend/{SERVICE}",
        [(
            '        if state["running"]:',
            "        if False:  # 变异: 单飞闸被摘掉",
        )],
        T_API,
        "test_generation_is_refused_while_ao_is_compiling",
    ),
    (
        "凭据头发错",
        f"backend/{CLIENT}",
        [(
            "            request_headers[AUTH_HEADER] = self._api_token",
            '            request_headers[AUTH_HEADER] = "wrong"  # 变异',
        )],
        T_CLIENT,
        "test_api_calls_carry_the_api_key_and_never_leak_it_in_errors",
    ),
    (
        "ingestion 调用带上了凭据头",
        f"backend/{CLIENT}",
        [(
            "        if base != \"ingestion\":",
            "        if True:  # 变异: 无鉴权服务也发凭据",
        )],
        T_CLIENT,
        "test_ingestion_calls_carry_no_credentials",
    ),
    (
        "loader 的 ontology.connection 校验被摘掉",
        f"backend/{LOADER}",
        [(
            '    if ontology.get("enabled") is True and not (ontology.get("connection") or "").strip():',
            '    if False and ontology.get("enabled") is True:  # 变异: 校验被摘掉',
        )],
        T_PACK,
        "test_enabled_without_connection_is_rejected",
    ),
    (
        "本体模块里冒出 DDL",
        f"backend/{SNAPSHOTS}",
        [(
            "logger = logging.getLogger(__name__)",
            'logger = logging.getLogger(__name__)\n_DDL = "CREATE TABLE ontology_terms (id text)"  # 变异',
        )],
        T_GUARD,
        "test_ontology_code_has_no_ddl",
    ),
    (
        "本体模块连上了业务库",
        f"backend/{SERVICE}",
        [(
            "logger = logging.getLogger(__name__)",
            "logger = logging.getLogger(__name__)\nfrom app.storage import dbx  # noqa: F401  # 变异",
        )],
        T_GUARD,
        "test_ontology_code_does_not_touch_the_business_database",
    ),
    (
        "术语编辑面冒出 synonyms",
        f"backend/{API_ONTOLOGY}",
        [(
            'router = APIRouter(prefix="/api/ontology", tags=["ontology"])',
            'router = APIRouter(prefix="/api/ontology", tags=["ontology"])\n'
            'SYNONYMS = "synonyms"  # 变异',
        )],
        T_GUARD,
        "test_no_synonyms_anywhere_in_the_ontology_module",
    ),
    (
        "凭据默认值被写死进源码",
        f"backend/{CONFIG}",
        [(
            '    AO_API_TOKEN: str = ""',
            '    AO_API_TOKEN: str = "nvapi-leaked-token"  # 变异',
        )],
        T_GUARD,
        "test_ao_credentials_default_to_empty",
    ),
    (
        "包把本体工具塞进 tools.builtin",
        PACK_YAML,
        [(
            "tools:\n  mcp_servers:",
            "tools:\n  builtin: [workspace]  # 变异\n  mcp_servers:",
        )],
        T_GUARD,
        "test_pack_does_not_smuggle_ontology_into_builtin_tools",
    ),
    (
        "Alembic 迁移里出现本体表",
        "@alembic_newest",
        [(
            "revision = ",
            'ontology_table = "ontology_terms"  # 变异\nrevision = ',
        )],
        T_GUARD,
        "test_no_alembic_migration_mentions_ontology",
    ),
    (
        "权限目录里摘掉 ontology:read",
        "backend/app/api/admin.py",
        [(
            '            ("perm_ontology_read", "ontology:read", "查看本体语义层", "ontology"),\n',
            "",
        )],
        T_PARITY,
        "test_every_system_permission_code_exists_in_the_catalog",
    ),
    (
        "缺码闸又判错了变量",
        "backend/app/api/admin.py",
        [(
            "                if role_pid is None:",
            "                if pid is None:  # 变异: 又判成残留变量",
        )],
        T_PARITY,
        "test_seed_does_not_crash_when_a_code_is_missing",
    ),
    (
        "editor 丢了本体的读写权限",
        "backend/app/rbac.py",
        [(
            '        "workflow:manage",\n'
            "        # ⭐ 本体两档（与 admin 同口径, 见上面 admin 段的说明）:\n"
            "        #   本体编辑是**内容维护**不是审批 ⇒ editor 能读也能改。\n"
            '        "ontology:read",\n'
            '        "ontology:manage",\n',
            '        "workflow:manage",\n',
        )],
        T_GUARD,
        "test_system_role_matrix_matches_the_documented_split",
    ),
    (
        "viewer 越权拿到本体读权限",
        "backend/app/rbac.py",
        [(
            '    "viewer": {\n        "doc:read:public",\n        "task:read",\n',
            '    "viewer": {\n        "doc:read:public",\n        "task:read",\n'
            '        "ontology:read",  # 变异: 越权给只读角色\n',
        )],
        T_GUARD,
        "test_system_role_matrix_matches_the_documented_split",
    ),
]


def _resolve_target(root: Path, rel: str) -> Path | None:
    """把变异目标解析成实际路径（`@alembic_newest` = 最新一个迁移文件）。"""
    if rel != "@alembic_newest":
        return root / rel
    versions = root / "backend" / "alembic" / "versions"
    files = sorted(versions.glob("*.py"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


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
    tmp = Path(tempfile.mkdtemp(prefix="ontology_probe_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts", "alembic"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    packs_src = REPO_ROOT / "packs"
    if packs_src.is_dir():
        shutil.copytree(
            packs_src,
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    return tmp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-place", action="store_true", help="就地变异（默认隔离副本）")
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异")
    parser.add_argument("--verbose", action="store_true", help="变红时也打印完整输出")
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
    print("「本体模块」守卫 自证红探针")
    print(f"模式: {'就地变异' if args.in_place else '隔离副本'}")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.in_place:
        root = REPO_ROOT
        cwd = BACKEND_ROOT
    else:
        tmp_root = _make_isolated_copy()
        root = tmp_root
        cwd = tmp_root / "backend"

    try:
        for name, rel_path, edits, guard_file, case in mutations:
            path = _resolve_target(root, rel_path)
            if path is None or not path.is_file():
                failures.append(f"{name}: 目标文件不存在 → {rel_path}")
                print(f"[SKIP] {name} —— 目标文件不存在")
                continue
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
                code, out = _run(case, cwd, guard_file)
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)
            # ⚠️ pytest 退出码 4 = no tests ran ⇒ 那是「没跑到」, 不是「红」。
            # ⚠️⚠️ 还要防**收集失败**：`ERROR: not found` / 退出码 5 也是「没跑到」——
            #   本探针第一版把它们算成了红（假红）⇒ 这里一律判失败。
            not_run = (
                code in (4, 5)
                or "ERROR: not found" in out
                or "no tests ran" in out
                or "errors during collection" in out.lower()
            )
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1200:])
            elif not_run:
                failures.append(
                    f"{name}: 守卫**没跑到**（退出码 {code}）⇒ 假红，必须先修隔离副本"
                )
                print(f"[FAIL] {name} —— 没跑到测试（退出码 {code}）")
                print("---- 完整输出 ----")
                print(out)
                print("---- 输出结束 ----")
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
                for ln in tail:
                    print(f"       {ln}")
            if args.verbose and not (code == 0 or not_run):
                print(out[-3000:])
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if root == REPO_ROOT:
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
    print(f"✅ {len(mutations)} 条「本体模块」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
