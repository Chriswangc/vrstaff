"""
================================================================
守卫: 本体模块的**架构不变量**
================================================================
守什么（每一条都对应一个"不会自己报错"的失效）
----------------------------------------------
  1. **本体不落 VRstaff 的库**: 无 DDL、无 Alembic 迁移、不碰 `dbx`。
     破了 ⇒ 两份真相源漂移, 而漂移**没有任何报错**。
  2. **不加第 7 个内置工具**: 本体是领域私有的 ⇒ 只能随包携带。
     （内置工具的精确清单另有守卫 `tests/kernel/test_kernel_tools_contract.py`,
       这里守的是"包不许把本体工具塞进 `tools.builtin`"这条侧门。）
  3. **每个端点都要权限码**, 且读/写分档正确 —— 行为级验证（不是看接线）。
  4. **术语编辑面没有 `synonyms`**（AO 侧就没这个字段）。
  5. **凭据不进仓库**: `AO_API_TOKEN` / `AO_BASE_URL` 的默认值必须是空串。
  6. **配置字段都有读者**（不许留"改了不起任何事的旋钮"）。

探针: `scripts/dev/probe_ontology_red.py`（每条守卫都必须能自证红）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
APP_DIR = BACKEND_ROOT / "app"
ONTOLOGY_SOURCES = (
    APP_DIR / "api" / "ontology.py",
    APP_DIR / "ontology" / "client.py",
    APP_DIR / "ontology" / "service.py",
    APP_DIR / "ontology" / "snapshots.py",
)

_DDL_PATTERN = re.compile(r"CREATE\s+TABLE|ALTER\s+TABLE|DROP\s+TABLE", re.IGNORECASE)


def _sources() -> list[tuple[str, str]]:
    return [(p.name, p.read_text(encoding="utf-8")) for p in ONTOLOGY_SOURCES]


# ============================================================
# 1. 不落库
# ============================================================


def test_ontology_code_has_no_ddl() -> None:
    """本体模块里不许有任何 DDL（真相源在 AO 自己的库）。"""
    offenders = [
        f"{name}: {m.group(0)}"
        for name, src in _sources()
        for m in _DDL_PATTERN.finditer(src)
    ]
    assert not offenders, f"本体模块里出现了 DDL ⇒ VRstaff 开始自建本体表: {offenders}"


def test_ontology_code_does_not_touch_the_business_database() -> None:
    """本体模块不许碰 `dbx`（业务库）—— 它只做 REST 代理 + 文件快照。"""
    offenders = [name for name, src in _sources() if "dbx" in src or "app.storage" in src]
    assert not offenders, f"本体模块连上了业务库: {offenders}"


def test_no_alembic_migration_mentions_ontology() -> None:
    """Alembic 版本文件里不许出现本体相关迁移（schema 真相源只有 Alembic,
    而本体**不落 VRstaff 的库** ⇒ 一条本体迁移就是架构破口）。"""
    versions = BACKEND_ROOT / "alembic" / "versions"
    offenders = []
    for path in sorted(versions.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "ontology" in text.lower():
            offenders.append(path.name)
    assert not offenders, f"出现了本体相关的 Alembic 迁移: {offenders}"


def test_snapshot_store_writes_files_not_tables() -> None:
    """快照落数据根（文件）, 不落库。"""
    source = (APP_DIR / "ontology" / "snapshots.py").read_text(encoding="utf-8")
    assert "write_bytes" in source
    assert "dbx" not in source


# ============================================================
# 2. 不加内置工具
# ============================================================


def test_pack_does_not_smuggle_ontology_into_builtin_tools() -> None:
    """本体工具必须随包携带（`mcp_servers`）, 不许塞进 `tools.builtin`。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    pack = load_pack(REPO_ROOT / "packs" / "it_support")
    assert isinstance(pack, Pack), f"IT 包加载失败: {pack}"
    assert not pack.builtin_tools, (
        f"IT 包声明了内置 server {list(pack.builtin_tools)} —— "
        "本体工具是领域私有的, 必须走包自带的 mcp_servers"
    )


def test_ontology_server_is_not_a_builtin_server_id() -> None:
    """`app/packs/toolbinding.py::BUILTIN_SERVER_SCRIPTS` 里不许出现本体 server。"""
    source = (APP_DIR / "packs" / "toolbinding.py").read_text(encoding="utf-8")
    assert "ao_semantic" not in source, "本体 server 被登记成了内核内置 server"


# ============================================================
# 3. 权限（行为级）
# ============================================================


def _client(perms: tuple[str, ...]):
    from app.api import deps
    from app.api import ontology as api
    from app.ontology.client import AoClient
    from app.ontology.service import OntologyService, set_service
    from app.ontology.snapshots import SnapshotStore
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    client = AoClient(
        base_url="http://ao:3001",
        api_token="tok",
        transport=lambda *a, **k: (200, {"content-type": "application/json"}, b"{}"),
    )
    set_service(
        OntologyService(client=client, store=SnapshotStore(BACKEND_ROOT / ".pytest-tmp-ont"))
    )
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[deps.get_current_user] = lambda: deps.UserContext(
        id="u1", username="t", permissions=set(perms)
    )
    return TestClient(app), api


def _routes(api):
    for route in api.router.routes:
        methods = getattr(route, "methods", None)
        if not methods:
            continue
        path = getattr(route, "path", "")
        if not path:
            continue
        # 把路径参数换成占位值
        concrete = re.sub(r"\{[^}]+\}", "x", path)
        for method in sorted(methods):
            yield method, concrete


@pytest.fixture(autouse=True)
def _clear_service():
    yield
    from app.ontology.service import set_service

    set_service(None)


def test_every_endpoint_requires_a_permission() -> None:
    """没有任何权限码的人, **每个**本体端点都必须 403（不是 200/404/422）。"""
    http, api = _client(())
    offenders = []
    for method, path in _routes(api):
        resp = http.request(method, path, json={} if method != "GET" else None)
        if resp.status_code != 403:
            offenders.append(f"{method} {path} → {resp.status_code}")
    assert not offenders, f"这些端点没有权限闸: {offenders}"


def test_read_permission_cannot_write() -> None:
    """只有 `ontology:read` 的人: 读能过, **写必须 403**。"""
    http, api = _client(("ontology:read",))
    offenders = []
    for method, path in _routes(api):
        resp = http.request(method, path, json={} if method != "GET" else None)
        if method == "GET":
            if resp.status_code == 403:
                offenders.append(f"读端点被误拦: {method} {path}")
        elif resp.status_code != 403:
            offenders.append(f"写端点没有 manage 闸: {method} {path} → {resp.status_code}")
    assert not offenders, offenders


def test_manage_permission_opens_everything() -> None:
    """两个权限码都有 ⇒ 没有任何端点返回 403（否则就是接线错了）。"""
    http, api = _client(("ontology:read", "ontology:manage"))
    offenders = []
    for method, path in _routes(api):
        resp = http.request(method, path, json={} if method != "GET" else None)
        if resp.status_code == 403:
            offenders.append(f"{method} {path}")
    assert not offenders, f"有权限却被 403: {offenders}"


# ============================================================
# 3b. 系统角色矩阵（读 = admin/editor，写 = admin/editor，viewer 不给）
# ============================================================


def test_system_role_matrix_matches_the_documented_split() -> None:
    """系统角色矩阵必须与文档口径一致。

    ⭐ 这条是**实施时撞出来的真漂移**（2026-12-11）：台账 §2.53、AGENTS.md、
      `rbac.py` 自己的注释都写「读 admin/editor/写 admin/editor」，而常量里
      **只给了 admin** ⇒ editor 静默地读不到本体（界面只会演成「取不到」），
      **全程零报错**。

    ⚠️ viewer **刻意不给**本体两档：既有守卫
      `tests/test_role_permission_effectiveness.py` 把 viewer 权限集**精确钉死**
      为 {doc:read:public, task:read} —— 本体术语是从业务库 schema 推出来的
      语义层，最小权限下不进只读角色的视野。要放开必须同时改那条守卫与文档。

    ⚠️ 判据是**行为级**的（走 `get_user_permissions` 这条真生效的路径）,
      不是去比对某个列表的文本。
    """
    from app.rbac import get_user_permissions

    read, manage = "ontology:read", "ontology:manage"

    for role in ("admin", "editor"):
        assert read in get_user_permissions([role]), f"{role} 读不到本体（与文档口径不符）"
        assert manage in get_user_permissions([role]), f"{role} 改不了本体（与文档口径不符）"

    viewer = get_user_permissions(["viewer"])
    assert read not in viewer, "viewer 不该读到本体（最小权限 + 既有守卫钉死的权限集）"
    assert manage not in viewer, "viewer 不该有本体的写权限"


# ============================================================
# 4. 术语编辑面没有 synonyms
# ============================================================


def _code_tokens(source: str) -> set[str]:
    """一段源码里**属于代码**的词（标识符 + 非 docstring 的字符串常量）。

    ⚠️ 为什么不能直接做子串搜索: docstring / 注释里写「AO 没有 synonyms」
      是在**记录这个决定**, 不是在实现它。判据必须落在**代码**上,
      否则连说明文字都会让守卫红（那种红会让守卫被注释掉）。
    """
    import ast

    tree = ast.parse(source)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node, clean=False)
            if doc is not None and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docstrings.add(id(first.value))

    tokens: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in docstrings:
                tokens.add(node.value.lower())
        elif isinstance(node, ast.Name):
            tokens.add(node.id.lower())
        elif isinstance(node, ast.Attribute):
            tokens.add(node.attr.lower())
        elif isinstance(node, ast.arg):
            tokens.add(node.arg.lower())
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tokens.add(node.name.lower())
        elif isinstance(node, ast.keyword) and node.arg:
            tokens.add(node.arg.lower())
    return tokens


def test_no_synonyms_anywhere_in_the_ontology_module() -> None:
    """AO 的术语入参**没有** synonyms ⇒ VRstaff 侧代码里也不许出现。

    判据落在**代码**（标识符 + 非 docstring 字符串）上, 注释里说明这个决定不算。
    """
    offenders = []
    for path in ONTOLOGY_SOURCES:
        for token in _code_tokens(path.read_text(encoding="utf-8")):
            if "synonyms" in token:
                offenders.append(f"{path.name}: {token!r}")
    assert not offenders, f"本体模块的代码里出现了 synonyms: {offenders}"


def test_pack_tool_script_has_no_synonyms() -> None:
    script = REPO_ROOT / "packs" / "it_support" / "tools" / "ontology_server.py"
    offenders = [t for t in _code_tokens(script.read_text(encoding="utf-8")) if "synonyms" in t]
    assert not offenders, f"包自带本体工具的代码里出现了 synonyms: {offenders}"


def test_synonyms_guard_can_actually_see_a_planted_field() -> None:
    """⭐ 反向自检: 判据必须**能**看见真写了 synonyms 的代码（否则它是装饰）。"""
    planted = 'def patch_term(body):\n    return body["synonyms"]\n'
    assert any("synonyms" in t for t in _code_tokens(planted)), (
        "判据对已知违规样本都看不见 ⇒ 守卫是装饰"
    )


# ============================================================
# 5. 凭据不进仓库
# ============================================================


def test_ao_credentials_default_to_empty() -> None:
    """`AO_API_TOKEN` / `AO_BASE_URL` 的**类默认值**必须是空串。

    ⚠️ 查的是 `model_fields[...].default`（类上的默认）, 不是运行期 settings ——
      运行期可能被本机 `.env` 填了真值, 那不是仓库泄露。
    """
    from app.config import Settings

    for field in ("AO_BASE_URL", "AO_API_TOKEN", "AO_INGESTION_URL", "AO_USER_ID"):
        default = Settings.model_fields[field].default
        assert default == "", f"{field} 的默认值不是空串: {default!r} ⇒ 凭据/地址被写进了源码"


def test_client_never_logs_the_raw_token() -> None:
    """传输层日志只走 `_redact`。"""
    source = (APP_DIR / "ontology" / "client.py").read_text(encoding="utf-8")
    assert "_redact(request_headers)" in source, "日志没有脱敏"
    assert "logger.debug(" in source


# ============================================================
# 6. 配置字段都有读者（不许留死旋钮）
# ============================================================


def test_every_ao_config_field_has_a_reader() -> None:
    """每个 `AO_*` 配置字段都必须在 `app/` 下被真的读过。"""
    from app.config import Settings

    fields = [name for name in Settings.model_fields if name.startswith("AO_")]
    assert fields, "没有 AO_* 配置字段 ⇒ 判据可能扫错了对象（假绿）"

    app_sources = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(APP_DIR.rglob("*.py"))
        if "learn" not in p.parts
    )
    orphans = [f for f in fields if f not in app_sources]
    assert not orphans, f"这些 AO 配置字段在 app/ 下零读者（死旋钮）: {orphans}"


def test_ontology_snapshot_path_is_derived_from_the_data_root() -> None:
    """快照根必须跟着 `VRSTAFF_DATA_DIR` 走（否则换盘时快照留在旧盘）。"""
    from app.ontology.service import _snapshot_root

    assert _snapshot_root("C:/vrstaff-data") == "C:/vrstaff-data/ontology/snapshots"
    assert _snapshot_root("C:/vrstaff-data/") == "C:/vrstaff-data/ontology/snapshots"
    assert _snapshot_root("C:\\vrstaff-data\\") == "C:\\vrstaff-data/ontology/snapshots"
