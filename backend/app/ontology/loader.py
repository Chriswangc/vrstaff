"""
================================================================
模块名: app/ontology/loader.py
作用: L2 契约文件的读取、SHA-256 版本与不可变缓存
级别: L2 · 本体契约层
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.4 / S2
================================================================

设计思路:
  1. ⭐ **版本 = 文件内容 sha256**（十六进制 64 位）：版本不是手写计数器，
     内容一变版本就变，乐观并发 409 与「已开始的轮次冻结旧版本」都靠它。
  2. ⭐ **契约路径来自包声明**：`pack.yaml` 的 `ontology.contract`（缺省
     `ontology.yaml`），且必须是包根内相对路径（绝对路径/`..` 拒绝）。
     ⚠️ 这里**不 import `app.packs.loader`**（L2 不得依赖声明加载层）——
     直接读 `pack.yaml` 的两个字段即可。
  3. ⭐ **缓存不可变**：缓存的是冻结的 `ContractBundle`（含 `Contract`），
     每次取用都核对文件哈希 ⇒ 外部手改文件也能立刻发现并刷新。
  4. ⚠️ 文件缺失 / 解码失败 / 校验不过 ⇒ 抛 `ContractError`，不降级。

抽象映射:
  `resolve_contract_path()` → `load_contract_file()` → `get_bundle()`（带缓存）

运行方式: 被 `app/ontology/service.py` 调用。
================================================================
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ontology.contract import Contract, ContractError, parse_contract_yaml

logger = logging.getLogger(__name__)

#: 包未声明 `ontology.contract` 时的缺省契约文件（相对包根）
DEFAULT_CONTRACT_REL = "ontology.yaml"


@dataclass(frozen=True)
class ContractBundle:
    """一份契约及其版本事实（不可变）。"""

    contract: Contract
    version: str
    raw_text: str
    source_path: str

    def to_payload(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "path": self.source_path,
            "contract": self.contract.to_dict(),
            "yaml": self.raw_text,
        }


#: 进程内缓存：解析后的绝对路径 → 最新 bundle
_CACHE: dict[str, ContractBundle] = {}

#: 当前对话轮 / 任务冻结的契约版本（ContextVar：按异步任务隔离）。
#: 设置后 `get_bundle()` 在同一契约路径上恒返回该版本 —— 即使保存了新契约，
#: 已开始的轮/任务仍以旧版本判定（防一轮之内契约被改导致前后口径漂移）。
_FROZEN: ContextVar[ContractBundle | None] = ContextVar("vrstaff_frozen_contract", default=None)


def contract_relative_path(pack_root: str | Path) -> str:
    """从包清单 `pack.yaml` 读取 `ontology.contract`（缺省 `ontology.yaml`）。"""
    root = Path(pack_root)
    manifest = root / "pack.yaml"
    rel = DEFAULT_CONTRACT_REL
    if manifest.is_file():
        try:
            import yaml

            data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
        except Exception as exc:  # noqa: BLE001 - 清单读不出来 ⇒ 明确失败
            raise ContractError(
                [("ontology.contract", f"pack.yaml 解析失败: {type(exc).__name__}: {exc}")]
            ) from exc
        section = data.get("ontology") if isinstance(data, dict) else None
        if isinstance(section, dict):
            declared = section.get("contract")
            if isinstance(declared, str) and declared.strip():
                rel = declared.strip()
    rel_path = Path(rel.replace("\\", "/"))
    if rel_path.is_absolute() or ".." in rel_path.parts:
        raise ContractError(
            [
                (
                    "ontology.contract",
                    f"契约路径必须是包根内相对路径（不允许绝对路径或 ..）: {rel!r}",
                )
            ]
        )
    return rel_path.as_posix()


def resolve_contract_path(pack_root: str | Path | None = None) -> Path:
    """解析当前激活包的契约文件绝对路径。"""
    from app.data.catalog import resolve_pack_root

    root = resolve_pack_root(pack_root)
    rel = contract_relative_path(root)
    return (root / rel).resolve()


def load_contract_text(text: str, *, source_path: str = "") -> ContractBundle:
    """从文本解析契约并计算版本哈希（纯函数，不落盘）。"""
    if not isinstance(text, str):
        raise ContractError([("contract", "契约内容必须是字符串")])
    contract = parse_contract_yaml(text)
    version = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return ContractBundle(
        contract=contract,
        version=version,
        raw_text=text,
        source_path=source_path,
    )


def load_contract_file(path: str | Path) -> ContractBundle:
    """读文件 → 解析 → 哈希；文件不存在/解码失败 ⇒ `ContractError`。"""
    p = Path(path)
    if not p.is_file():
        raise ContractError([("contract", f"契约文件不存在: {p}")])
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise ContractError([("contract", f"读取契约文件失败: {p} ({exc})")]) from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError([("contract", f"契约文件不是合法 UTF-8: {p} ({exc})")]) from exc
    return load_contract_text(text, source_path=str(p))


def get_bundle(pack_root: str | Path | None = None, *, use_frozen: bool = True) -> ContractBundle:
    """取当前契约（带缓存；文件内容哈希变化时自动刷新）。

    :param use_frozen: 默认 True —— 若当前上下文已冻结契约版本（见
        `frozen_bundle`）且契约路径一致，直接返回被冻结的版本。
        `use_frozen=False` 用于修订管线（保存/复核必须相对**当前文件**判版本）。
    """
    path = resolve_contract_path(pack_root)
    key = str(path)
    if use_frozen:
        frozen = _FROZEN.get()
        if frozen is not None and frozen.source_path == key:
            return frozen
    fresh = load_contract_file(path)
    cached = _CACHE.get(key)
    if cached is not None and cached.version == fresh.version:
        return cached
    _CACHE[key] = fresh
    logger.info(
        "[ontology.loader] 已载入契约 %s（version=%s, objects=%d, actions=%d）",
        path.name,
        fresh.version[:12],
        len(fresh.contract.objects),
        len(fresh.contract.actions),
    )
    return fresh


def current_frozen_bundle() -> ContractBundle | None:
    """当前上下文冻结的契约版本（未冻结 / 不同路径 ⇒ None）。"""
    return _FROZEN.get()


@contextmanager
def frozen_bundle(
    bundle: ContractBundle | None = None,
    *,
    pack_root: str | Path | None = None,
) -> Iterator[ContractBundle | None]:
    """在当前上下文冻结契约版本，退出时恢复。

    - 未显式传 `bundle` 时：已有同路径冻结版本则**继承**（主管→专家子运行
      保持同一版本）；否则读取当前文件版本。
    - 契约不可用（文件缺失/解析失败）⇒ 不设置覆盖，yield None —— 下游照旧
      走各自的 fail-closed 逻辑，冻结本身不阻断调用方。
    """
    if bundle is None:
        try:
            path = str(resolve_contract_path(pack_root))
        except Exception:  # noqa: BLE001 - 无包根/路径解析失败 ⇒ 不冻结
            path = ""
        existing = _FROZEN.get()
        if existing is not None and (not path or existing.source_path == path):
            bundle = existing
        else:
            try:
                bundle = get_bundle(pack_root, use_frozen=False)
            except Exception:  # noqa: BLE001 - 契约不可用时不阻断调用方
                bundle = None
    token = _FROZEN.set(bundle) if bundle is not None else None
    try:
        yield bundle
    finally:
        if token is not None:
            _FROZEN.reset(token)


def remember(bundle: ContractBundle) -> None:
    """把刚保存的新版本写入缓存（service 保存成功后调用）。"""
    _CACHE[str(Path(bundle.source_path).resolve())] = bundle


def clear_cache() -> None:
    """清空进程内缓存（测试/重载用）。"""
    _CACHE.clear()
