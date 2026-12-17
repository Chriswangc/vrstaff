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


def get_bundle(pack_root: str | Path | None = None) -> ContractBundle:
    """取当前契约（带缓存；文件内容哈希变化时自动刷新）。"""
    path = resolve_contract_path(pack_root)
    key = str(path)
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


def remember(bundle: ContractBundle) -> None:
    """把刚保存的新版本写入缓存（service 保存成功后调用）。"""
    _CACHE[str(Path(bundle.source_path).resolve())] = bundle


def clear_cache() -> None:
    """清空进程内缓存（测试/重载用）。"""
    _CACHE.clear()
