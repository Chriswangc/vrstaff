"""
================================================================
守卫: 四层依赖方向（L1 `app/data` / L2 `app/ontology` / L3 `app/knowledge` /
      L4 `app/agent` / 共享设施 `storage`/`utils`/`config`）
================================================================
目标（四层架构重构计划 §2.1）：
  api/modules → agent → knowledge → ontology → data → storage
  · 下层不得 import 上层；
  · L1 `app/data` 只可依赖 storage/config/utils 与同类；
  · L2 `app/ontology` 只可依赖 L1 + 同类（不得依赖 knowledge/agent/api/...）；
  · L3 `app/knowledge` 可依赖 L2/L1 + 共享基础设施（含 `app.packs.docindex` /
    `app.packs.storage` / `app.packs.runtime`），但不得 import `app.packs.loader`
    与 L4/api/旧顶层模块；
  · L4 `app/agent` 可依赖 L1–L3 + 共享基础设施 + 声明层共享模块，但不得
    import `app.modules` / `app.api` / `app.main` / `app.packs.loader`；
  · 共享设施（`storage` / `utils` / `config` / `loop_policy`）不得 import 任何
    层级/业务包（`data` / `ontology` / `knowledge` / `agent` / `modules` / `api` /
    `packs` / `permissions`）；
  · 四层运行代码不得 import `app.packs.loader`（声明加载层是组合根的事）。

⚠️ 这条守卫只扫 AST import（不扫注释），避免把说明文字当违规。
⭐ 扫描器必须自证有效：合成样本里的违规必须能被报出来。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

APP_DIR = BACKEND_ROOT / "app"
DATA_DIR = APP_DIR / "data"
ONTOLOGY_DIR = APP_DIR / "ontology"
KNOWLEDGE_DIR = APP_DIR / "knowledge"

#: L1 允许依赖的应用前缀（同层 + 共享基础设施）
DATA_ALLOWED_PREFIXES: tuple[str, ...] = (
    "app.data",
    "app.storage",
    "app.config",
    "app.utils",
    "app.loop_policy",
)

#: L2 允许依赖的应用前缀（同层 + 下层 + 共享基础设施）
ONTOLOGY_ALLOWED_PREFIXES: tuple[str, ...] = (
    "app.ontology",
    "app.data",
    "app.storage",
    "app.config",
    "app.utils",
    "app.loop_policy",
)

#: L2 过渡期遗留豁免（文件名 → 允许出现的上层 import）。
#: ⭐ S4 已删除旧 AO 在线代理 `ao_service.py` ⇒ 豁免表清空（不再有任何遗留豁免）。
ONTOLOGY_LEGACY_ALLOWLIST: dict[str, frozenset[str]] = {}

#: 显式禁止的上层/声明层前缀（给出可读报错）
FORBIDDEN_FOR_DATA: tuple[str, ...] = (
    "app.agent",
    "app.knowledge",
    "app.ontology",
    "app.api",
    "app.agent.actions",
    "app.agent.tasks",
    "app.agent.kernel",
    "app.packs.loader",
)

FORBIDDEN_FOR_ONTOLOGY: tuple[str, ...] = (
    "app.agent",
    "app.knowledge",
    "app.api",
    "app.agent.actions",
    "app.agent.tasks",
    "app.agent.kernel",
    "app.packs.loader",
)

#: L3 允许依赖的应用前缀（同层 + 下层 + 共享基础设施 + 声明层共享模块）
KNOWLEDGE_ALLOWED_PREFIXES: tuple[str, ...] = (
    "app.knowledge",
    "app.ontology",
    "app.data",
    "app.storage",
    "app.config",
    "app.utils",
    "app.loop_policy",
    "app.settings_store",
    "app.auth",
    "app.permissions",
    "app.observability",
    "app.packs",
)

#: L3 显式禁止的声明层模块（`app.packs` 前缀放行 docindex/storage/runtime/models，
#: 但加载器 `app.packs.loader` 是组合根的事，知识层不许重新读包）
KNOWLEDGE_FORBIDDEN_PREFIXES: tuple[str, ...] = ("app.packs.loader",)

SENTINEL_FILES: tuple[str, ...] = ("db.py", "catalog.py", "state.py", "control.py")
KNOWLEDGE_SENTINEL_FILES: tuple[str, ...] = (
    "mechanism.py",
    "ontology_link.py",
    "retrieval/bm25.py",
    "retrieval/vector_store.py",
    "kg/queries.py",
    "kg/pack_importer.py",
    "ingestion/ingest.py",
    "chunking/registry.py",
)
ONTOLOGY_SENTINEL_FILES: tuple[str, ...] = (
    "contract.py",
    "loader.py",
    "alignment.py",
    "rules.py",
    "service.py",
    "draft_import.py",
)


def _imported_modules(source: str, base_package: str = "app.data") -> list[str]:
    """AST 里出现的所有 import 绝对模块名。"""
    tree = ast.parse(source)
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                # 相对 import：按当前包补全（同层内部相对）
                mod = node.module or ""
                mods.append(f"{base_package}.{mod}" if mod else base_package)
            elif node.module == "app":
                # `from app import settings_store` ⇒ 展开成 `app.settings_store`
                for alias in node.names:
                    mods.append(f"app.{alias.name}")
            elif node.module:
                mods.append(node.module)
    return mods


def _violations_for_prefixes(source: str, allowed: tuple[str, ...], base_package: str = "app.data") -> list[str]:
    bad: set[str] = set()
    for module in _imported_modules(source, base_package):
        if module == "app" or module.startswith("app."):
            if not any(module == p or module.startswith(p + ".") for p in allowed):
                bad.add(module)
    return sorted(bad)


def _violations_in_source(source: str) -> list[str]:
    """返回源码里违反 L1 依赖方向的 import（去重排序）。"""
    return _violations_for_prefixes(source, DATA_ALLOWED_PREFIXES)


def _ontology_violations_in_source(source: str, *, filename: str = "") -> list[str]:
    """返回源码里违反 L2 依赖方向的 import（按文件允许过渡豁免）。"""
    bad = _violations_for_prefixes(source, ONTOLOGY_ALLOWED_PREFIXES)
    exempt = ONTOLOGY_LEGACY_ALLOWLIST.get(filename, frozenset())
    return [m for m in bad if m not in exempt]


def _data_files() -> list[Path]:
    return sorted(p for p in DATA_DIR.glob("*.py") if p.name != "__init__.py")


def _ontology_files() -> list[Path]:
    return sorted(p for p in ONTOLOGY_DIR.glob("*.py") if p.name != "__init__.py")


def test_scanner_detects_planted_violation() -> None:
    """自检：合成样本里的违规必须被扫描器报出来（防恒绿）。"""
    planted = "from app.agent.kernel import graph\nimport app.ontology.rules\n"
    hits = _violations_in_source(planted)
    assert "app.agent.kernel" in hits, hits
    assert "app.ontology.rules" in hits, hits


def test_data_layer_has_no_upward_imports() -> None:
    """⭐ 核心：L1 `app/data` 不得 import 任何上层或声明加载层。"""
    offenders: list[str] = []
    for path in _data_files():
        source = path.read_text(encoding="utf-8")
        violations = _violations_in_source(source)
        if violations:
            offenders.append(f"{path.name}: {violations}")
    assert not offenders, (
        "L1 app/data 出现了向上/向声明层的依赖（依赖方向只能 api→agent→knowledge→ontology→data→storage）: "
        + "; ".join(offenders)
    )


def test_scan_covers_all_data_modules() -> None:
    """扫描面自检：哨兵文件都必须在扫描集合里。"""
    names = {p.name for p in _data_files()}
    missing = [name for name in SENTINEL_FILES if name not in names]
    assert not missing, f"L1 扫描面缺文件: {missing}"


# ============================================================
# L2 ontology
# ============================================================


def test_scanner_detects_planted_ontology_violation() -> None:
    """自检：L2 合成样本里的向上依赖必须被报出来（防恒绿）。"""
    planted = "import app.knowledge.retrieval\nfrom app.agent import runtime\n"
    hits = _ontology_violations_in_source(planted)
    assert "app.knowledge.retrieval" in hits, hits
    assert "app.agent" in hits, hits


def test_ontology_layer_has_no_upward_imports() -> None:
    """⭐ 核心：L2 `app/ontology` 不得 import knowledge / agent / api / 声明加载层。"""
    offenders: list[str] = []
    for path in _ontology_files():
        source = path.read_text(encoding="utf-8")
        violations = _ontology_violations_in_source(source, filename=path.name)
        if violations:
            offenders.append(f"{path.name}: {violations}")
    assert not offenders, (
        "L2 app/ontology 出现了向上/向声明层的依赖（只能依赖 app.ontology / app.data / storage / config / utils）: "
        + "; ".join(offenders)
    )


def test_scan_covers_all_ontology_modules() -> None:
    """扫描面自检：L2 哨兵文件都必须在扫描集合里。"""
    names = {p.name for p in _ontology_files()}
    missing = [name for name in ONTOLOGY_SENTINEL_FILES if name not in names]
    assert not missing, f"L2 扫描面缺文件: {missing}"


# ============================================================
# L3 knowledge
# ============================================================


def _knowledge_violations_in_source(source: str) -> list[str]:
    """返回源码里违反 L3 依赖方向的 import（含显式禁止的 `app.packs.loader`）。"""
    bad: set[str] = set()
    for module in _imported_modules(source, base_package="app.knowledge"):
        if not (module == "app" or module.startswith("app.")):
            continue
        if any(
            module == f or module.startswith(f + ".")
            for f in KNOWLEDGE_FORBIDDEN_PREFIXES
        ):
            bad.add(module)
            continue
        if not any(
            module == p or module.startswith(p + ".")
            for p in KNOWLEDGE_ALLOWED_PREFIXES
        ):
            bad.add(module)
    return sorted(bad)


def _knowledge_files() -> list[Path]:
    return sorted(
        p
        for p in KNOWLEDGE_DIR.rglob("*.py")
        if p.name != "__init__.py" and "__pycache__" not in p.parts
    )


def test_scanner_detects_planted_knowledge_violation() -> None:
    """自检：L3 合成样本里的向上依赖与 packs.loader 必须被报出来（防恒绿）。"""
    planted = (
        "import app.modules.chat.router\n"
        "from app.packs.loader import load_pack\n"
        "from app.agent.kernel import graph\n"
    )
    hits = _knowledge_violations_in_source(planted)
    assert "app.modules.chat.router" in hits, hits
    assert "app.packs.loader" in hits, hits
    assert "app.agent.kernel" in hits, hits


def test_knowledge_layer_has_no_upward_imports() -> None:
    """⭐ 核心：L3 `app/knowledge` 不得 import L4 / api / 旧顶层模块 / packs.loader。"""
    offenders: list[str] = []
    for path in _knowledge_files():
        source = path.read_text(encoding="utf-8")
        violations = _knowledge_violations_in_source(source)
        if violations:
            rel = path.relative_to(KNOWLEDGE_DIR).as_posix()
            offenders.append(f"{rel}: {violations}")
    assert not offenders, (
        "L3 app/knowledge 出现了向上/向声明加载层的依赖"
        "（只能依赖 knowledge / ontology / data / storage / 共享基础设施 / packs 共享模块，"
        "且禁止 app.packs.loader）: " + "; ".join(offenders)
    )


def test_scan_covers_all_knowledge_modules() -> None:
    """扫描面自检：L3 哨兵文件都必须在扫描集合里。"""
    rels = {p.relative_to(KNOWLEDGE_DIR).as_posix() for p in _knowledge_files()}
    missing = [name for name in KNOWLEDGE_SENTINEL_FILES if name not in rels]
    assert not missing, f"L3 扫描面缺文件: {missing}"


# ============================================================
# L4 agent
# ============================================================

AGENT_DIR = APP_DIR / "agent"

#: L4 允许依赖的应用前缀（同层 + L1-L3 + 共享基础设施 + 声明层共享模块）
AGENT_ALLOWED_PREFIXES: tuple[str, ...] = (
    "app.agent",
    "app.knowledge",
    "app.ontology",
    "app.data",
    "app.storage",
    "app.config",
    "app.utils",
    "app.loop_policy",
    "app.settings_store",
    "app.observability",
    "app.permissions",
    "app.rbac",
    "app.auth",
    "app.packs",
)

#: L4 显式禁止的前缀（接口层/组合根/声明加载层）
AGENT_FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "app.modules",
    "app.api",
    "app.main",
    "app.packs.loader",
)

AGENT_SENTINEL_FILES: tuple[str, ...] = (
    "kernel/graph.py",
    "kernel/safety.py",
    "actions/bus.py",
    "validation/action_gate.py",
    "validation/post_check.py",
    "validation/scope.py",
    "orchestration/runtime.py",
)


def _agent_violations_in_source(source: str) -> list[str]:
    """返回源码里违反 L4 依赖方向的 import（含显式禁止前缀）。"""
    bad: set[str] = set()
    for module in _imported_modules(source, base_package="app.agent"):
        if not (module == "app" or module.startswith("app.")):
            continue
        if any(
            module == f or module.startswith(f + ".")
            for f in AGENT_FORBIDDEN_PREFIXES
        ):
            bad.add(module)
            continue
        if not any(
            module == p or module.startswith(p + ".")
            for p in AGENT_ALLOWED_PREFIXES
        ):
            bad.add(module)
    return sorted(bad)


def _agent_files() -> list[Path]:
    return sorted(
        p
        for p in AGENT_DIR.rglob("*.py")
        if p.name != "__init__.py" and "__pycache__" not in p.parts
    )


def test_scanner_detects_planted_agent_violation() -> None:
    """自检：L4 合成样本里的接口层/加载器依赖必须被报出来（防恒绿）。"""
    planted = (
        "from app.modules.chat import router\n"
        "from app.packs.loader import load_pack\n"
        "from app.agent.kernel import graph\n"
    )
    hits = _agent_violations_in_source(planted)
    assert "app.modules.chat" in hits, hits
    assert "app.packs.loader" in hits, hits
    assert "app.agent.kernel" not in hits, hits


def test_agent_layer_has_no_upward_imports() -> None:
    """⭐ 核心：L4 `app/agent` 不得 import 接口层/组合根/声明加载层。"""
    offenders: list[str] = []
    for path in _agent_files():
        source = path.read_text(encoding="utf-8")
        violations = _agent_violations_in_source(source)
        if violations:
            rel = path.relative_to(AGENT_DIR).as_posix()
            offenders.append(f"{rel}: {violations}")
    assert not offenders, (
        "L4 app/agent 出现了向上/向声明加载层的依赖（只能依赖 agent 自身 / L1-L3 / "
        "共享基础设施 / packs 共享模块，且禁止 app.modules / app.api / app.main / "
        "app.packs.loader）: " + "; ".join(offenders)
    )


def test_scan_covers_all_agent_modules() -> None:
    """扫描面自检：L4 哨兵文件都必须在扫描集合里。"""
    rels = {p.relative_to(AGENT_DIR).as_posix() for p in _agent_files()}
    missing = [name for name in AGENT_SENTINEL_FILES if name not in rels]
    assert not missing, f"L4 扫描面缺文件: {missing}"


# ============================================================
# 共享设施（storage / utils / config / loop_policy）
# ============================================================

#: 共享设施允许依赖的应用前缀（只允许共享设施自身）
SHARED_ALLOWED_PREFIXES: tuple[str, ...] = (
    "app.config",
    "app.loop_policy",
    "app.storage",
    "app.utils",
    "app.observability",
)

SHARED_FACILITY_FILES: tuple[str, ...] = (
    "config.py",
    "loop_policy.py",
    "storage/dbx.py",
    "storage/pool.py",
    "utils/llm.py",
    "utils/resilience.py",
)


def _shared_facility_violations_in_source(source: str) -> list[str]:
    """返回源码里违反共享设施依赖约束的 import（不得依赖任何层级/业务包）。"""
    bad: set[str] = set()
    for module in _imported_modules(source, base_package="app.storage"):
        if not (module == "app" or module.startswith("app.")):
            continue
        if not any(
            module == p or module.startswith(p + ".")
            for p in SHARED_ALLOWED_PREFIXES
        ):
            bad.add(module)
    return sorted(bad)


def _shared_facility_files() -> list[Path]:
    files: list[Path] = []
    for rel in SHARED_FACILITY_FILES:
        path = APP_DIR / rel
        if path.is_file():
            files.append(path)
    return files


def test_scanner_detects_planted_shared_facility_violation() -> None:
    """自检：共享设施合成样本里的层级依赖必须被报出来（防恒绿）。"""
    planted = "from app.data import db\nimport app.agent.actions.bus\n"
    hits = _shared_facility_violations_in_source(planted)
    assert "app.data" in hits, hits
    assert "app.agent.actions.bus" in hits, hits


def test_shared_facilities_have_no_layer_imports() -> None:
    """⭐ 共享设施（storage/utils/config）不得反向依赖任何层级或业务包。"""
    # 共享设施目录下的全部模块都要扫（不只哨兵）
    files: list[Path] = [APP_DIR / "config.py", APP_DIR / "loop_policy.py"]
    for sub in ("storage", "utils"):
        files.extend(
            p
            for p in sorted((APP_DIR / sub).glob("*.py"))
            if p.name != "__init__.py" and "__pycache__" not in p.parts
        )
    offenders: list[str] = []
    for path in files:
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        violations = _shared_facility_violations_in_source(source)
        if violations:
            rel = path.relative_to(APP_DIR).as_posix()
            offenders.append(f"{rel}: {violations}")
    assert not offenders, (
        "共享设施出现了对层级/业务包的依赖（storage/utils/config 只能依赖自身 + "
        "config/loop_policy）: " + "; ".join(offenders)
    )


def test_scan_covers_shared_facilities() -> None:
    """扫描面自检：共享设施哨兵文件都必须在扫描集合里。"""
    names = {p.relative_to(APP_DIR).as_posix() for p in _shared_facility_files()}
    missing = [rel for rel in SHARED_FACILITY_FILES if rel not in names]
    assert not missing, f"共享设施扫描面缺文件: {missing}"
