"""
================================================================
模块名: app/data/catalog.py
作用: L1 数据目录与血缘读取（data/catalog.yaml）
级别: L1 · 四层地基
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.3
设计思路:
  1. ⭐ 数据目录/血缘是**包的声明**（`packs/<id>/data/catalog.yaml`），
     本模块只做解析与查询；不靠产品代码硬编码表名列表。
  2. ⚠️ 包根路径从 `settings.VRSTAFF_DOMAIN_PACK` 解析（不 import
     `app.packs.loader`，避免 L1 依赖声明加载层；见 §2.1 依赖规则）。
  3. 解析失败 = 显式抛 `CatalogError`，不静默返回空目录（否则界面看起来
     "没有血缘"而其实是文件坏了）。
运行方式:
  from app.data import catalog
  catalog.list_tables(source="scada")
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: `catalog.yaml` 相对包根的路径（包内约定）
CATALOG_RELATIVE_PATH = "data/catalog.yaml"


class CatalogError(RuntimeError):
    """数据目录缺失或格式非法。"""


@dataclass(frozen=True)
class TableInfo:
    name: str
    source: str
    description: str
    primary_key: tuple[str, ...]
    fields: tuple[dict[str, Any], ...]

    def field(self, name: str) -> dict[str, Any] | None:
        for f in self.fields:
            if f.get("name") == name:
                return f
        return None


@dataclass(frozen=True)
class UnitBinding:
    """测点单位 → 本体属性变量 / 换算偏移（包声明的取值口径，L1 不硬编码领域单位）。"""

    unit: str
    variable: str
    offset: float = 0.0


@dataclass(frozen=True)
class Catalog:
    version: int
    sources: tuple[dict[str, Any], ...]
    tables: tuple[TableInfo, ...]
    lineage: tuple[dict[str, Any], ...]
    conflicts_data: tuple[dict[str, Any], ...]
    unit_bindings: tuple[UnitBinding, ...] = ()

    # ---- 查询面 ----
    def list_sources(self) -> list[dict[str, Any]]:
        return [dict(s) for s in self.sources]

    def unit_binding(self, unit: str) -> UnitBinding | None:
        """按测点单位取本体属性绑定（没有声明 ⇒ None，调用方按缺值处理）。"""
        key = str(unit or "").strip()
        for binding in self.unit_bindings:
            if binding.unit == key:
                return binding
        return None

    def list_tables(self, source: str | None = None) -> list[TableInfo]:
        if not source:
            return list(self.tables)
        return [t for t in self.tables if t.source == source or t.name.startswith(f"{source}.")]

    def get_table(self, name: str) -> TableInfo | None:
        for t in self.tables:
            if t.name == name:
                return t
        return None

    def lineage_for(self, table_or_source: str) -> list[dict[str, Any]]:
        """返回与给定表名/源相关的血缘边（from 或 to 命中前缀）。"""
        out: list[dict[str, Any]] = []
        for edge in self.lineage:
            frm = str(edge.get("from", ""))
            to = str(edge.get("to", ""))
            if (
                table_or_source in (frm, to)
                or frm.startswith(table_or_source + ".")
                or to.startswith(table_or_source + ".")
            ):
                out.append(dict(edge))
        return out

    def conflicts(self) -> list[dict[str, Any]]:
        return [dict(c) for c in self.conflicts_data]


def _repo_root() -> Path:
    # app/data/catalog.py → app/data → app → backend → 仓库根
    return Path(__file__).resolve().parents[3]


def resolve_pack_root(pack_root: str | Path | None = None) -> Path:
    """解析激活包的根目录（显式传入优先，否则读 `settings.VRSTAFF_DOMAIN_PACK`）。"""
    if pack_root is not None:
        p = Path(pack_root)
        return p if p.is_absolute() else (_repo_root() / p).resolve()
    from app.config import settings

    configured = Path(str(settings.VRSTAFF_DOMAIN_PACK).replace("\\", "/"))
    if configured.is_absolute():
        return configured
    candidate = (_repo_root() / configured).resolve()
    if candidate.exists():
        return candidate
    # 测试夹具可能相对 backend 根
    backend_candidate = (Path(__file__).resolve().parents[2] / configured).resolve()
    return backend_candidate if backend_candidate.exists() else candidate


def _parse(data: Any) -> Catalog:
    if not isinstance(data, dict):
        raise CatalogError("catalog.yaml 顶层必须是映射")
    sources_raw = data.get("sources") or []
    tables_raw = data.get("tables") or []
    lineage_raw = data.get("lineage") or []
    conflicts_raw = data.get("conflicts") or []
    if not isinstance(sources_raw, list) or not isinstance(tables_raw, list):
        raise CatalogError("catalog.yaml 的 sources / tables 必须是列表")
    tables: list[TableInfo] = []
    for t in tables_raw:
        if not isinstance(t, dict) or not t.get("name"):
            raise CatalogError(f"table 条目不合法: {t!r}")
        name = str(t["name"])
        source = str(t.get("source") or name.split(".", 1)[0])
        tables.append(
            TableInfo(
                name=name,
                source=source,
                description=str(t.get("description") or ""),
                primary_key=tuple(str(k) for k in (t.get("primary_key") or ())),
                fields=tuple(
                    dict(f) for f in (t.get("fields") or []) if isinstance(f, dict)
                ),
            )
        )
    bindings_raw = data.get("unit_bindings") or []
    if not isinstance(bindings_raw, list):
        raise CatalogError("catalog.yaml 的 unit_bindings 必须是列表")
    unit_bindings: list[UnitBinding] = []
    for item in bindings_raw:
        if not isinstance(item, dict) or not item.get("unit") or not item.get("variable"):
            raise CatalogError(f"unit_bindings 条目不合法: {item!r}")
        try:
            offset = float(item.get("offset") or 0.0)
        except (TypeError, ValueError) as exc:
            raise CatalogError(f"unit_bindings offset 必须是数字: {item!r}") from exc
        unit_bindings.append(
            UnitBinding(
                unit=str(item["unit"]).strip(),
                variable=str(item["variable"]).strip(),
                offset=offset,
            )
        )
    return Catalog(
        version=int(data.get("version") or 1),
        sources=tuple(dict(s) for s in sources_raw if isinstance(s, dict)),
        tables=tuple(tables),
        lineage=tuple(dict(e) for e in lineage_raw if isinstance(e, dict)),
        conflicts_data=tuple(dict(c) for c in conflicts_raw if isinstance(c, dict)),
        unit_bindings=tuple(unit_bindings),
    )


def load_catalog(path: str | Path) -> Catalog:
    """从显式路径载入 catalog.yaml（纯函数接缝，测试可直接传夹具文件）。"""
    p = Path(path)
    if not p.exists():
        raise CatalogError(f"数据目录文件不存在: {p}")
    try:
        import yaml

        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - YAML 异常类型不统一
        raise CatalogError(f"数据目录文件解析失败: {p} ({type(exc).__name__}: {exc})") from exc
    return _parse(data)


def get_catalog(pack_root: str | Path | None = None) -> Catalog:
    """载入当前激活包的数据目录（`<pack_root>/data/catalog.yaml`）。"""
    root = resolve_pack_root(pack_root)
    return load_catalog(root / CATALOG_RELATIVE_PATH)
