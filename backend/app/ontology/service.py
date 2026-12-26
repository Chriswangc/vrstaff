"""
================================================================
模块名: app/ontology/service.py
作用: L2 契约读侧服务 + 契约修订管线（校验→快照→原子写→刷新缓存）
级别: L2 · 本体契约层
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.4 / S2
================================================================

设计思路:
  1. ⭐ **运行时只读契约、不连 AO**：本模块不 import `app/ontology/client.py`，
     也不发任何网络请求（AO 只通过 `draft_import` 的离线路径访问）。
  2. ⭐ **保存管线四步，顺序不可换**：
       校验（不合法 ⇒ 原文件不动）
       → 快照旧版本（落 `<数据根>/ontology/snapshots/`；快照失败 ⇒ 中止保存）
       → 临时文件 + 原子替换（`os.replace`，不留半截文件）
       → 刷新缓存并记录版本历史。
  3. ⭐ **版本哈希乐观并发**：`base_version` 与当前 sha256 不一致 ⇒
     `VersionConflict`（API 映射 409，带 `current_version` 让前端刷新）。
  4. ⭐ **冻结语义**：`freeze()` 返回不可变 `ContractBundle`；
     已开始的对话轮/任务持有该引用即冻结在旧版本，新轮次调用 `bundle()`
     拿到新版本。服务保留最近若干版本（`get_version`）供对账/测试。
  5. ⭐ 读侧服务（对象/关系/对齐解析/规则预检）供随包 MCP 工具与
     S4 领域校验闸调用 —— 判定全部委托给 `rules.py` 纯函数。

抽象映射:
  `ContractService` ──▶ `loader`（读/哈希/缓存）+ `rules`（纯判定）
                    + `alignment`（对齐闸门/换算）+ `snapshots`（旧版快照）
                    + `draft_import`（离线初稿）

运行方式: 由 `app/modules/ontology_contract/router.py` 装配；进程级单例
`get_contract_service()` / `set_contract_service()`（测试可注入）。
================================================================
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.ontology import alignment as alignment_mod
from app.ontology import loader, rules
from app.ontology.alignment import REVIEW_STATES
from app.ontology.loader import ContractBundle
from app.ontology.snapshots import SnapshotStore

logger = logging.getLogger(__name__)

#: 进程内保留的版本历史条数（冻结对账/测试用）
DEFAULT_HISTORY_LIMIT = 8

#: 快照保留份数（文件层清理上限；快照是兜底不是归档）
SNAPSHOT_KEEP = 50


class VersionConflict(RuntimeError):
    """乐观并发冲突：`base_version` 与当前契约 sha256 不一致 ⇒ 409。"""

    def __init__(self, current_version: str) -> None:
        super().__init__(
            f"契约版本冲突：当前版本 {current_version[:12]}… 与提交的 base_version 不一致"
        )
        self.current_version = current_version


class MissingBaseVersion(ValueError):
    """保存/复核请求缺少 `base_version`（必须带版本，不允许盲写）。"""


class UnknownAlignment(LookupError):
    """对齐映射 id 不存在。"""


class SnapshotFailed(RuntimeError):
    """保存前快照旧版本失败 —— 必须中止保存（原契约保持不动）。"""


class SaveFailed(RuntimeError):
    """原子替换落盘失败。"""


class ContractService:
    """契约的读侧服务 + 修订管线。"""

    def __init__(
        self,
        *,
        pack_root: str | Path | None = None,
        snapshot_root: str | Path | None = None,
        draft_root: str | Path | None = None,
        snapshot_store: SnapshotStore | None = None,
        history_limit: int = DEFAULT_HISTORY_LIMIT,
    ) -> None:
        self._pack_root = Path(pack_root) if pack_root is not None else None
        self._snapshot_root = Path(snapshot_root) if snapshot_root is not None else None
        self._draft_root = Path(draft_root) if draft_root is not None else None
        self._snapshot_store_override = snapshot_store
        self._history_limit = max(1, int(history_limit))
        self._history: dict[str, ContractBundle] = {}
        self._lock = threading.RLock()
        self._ao_client: Any = None

    # ------------------------------------------------------------------
    # 路径与装配
    # ------------------------------------------------------------------

    @property
    def pack_root(self) -> Path | None:
        return self._pack_root

    def _data_root(self) -> Path:
        from app.config import settings

        return Path(settings.VRSTAFF_DATA_DIR)

    def snapshot_dir(self) -> Path:
        if self._snapshot_root is not None:
            return self._snapshot_root
        return self._data_root() / "ontology" / "snapshots"

    def draft_dir(self) -> Path:
        if self._draft_root is not None:
            return self._draft_root
        return self._data_root() / "ontology" / "drafts"

    def _snapshot_store(self) -> SnapshotStore:
        if self._snapshot_store_override is not None:
            return self._snapshot_store_override
        return SnapshotStore(self.snapshot_dir())

    def set_ao_client(self, client: Any) -> None:
        """注入 AO 客户端（仅离线初稿导入用；测试可传打桩 client）。"""
        self._ao_client = client

    # ------------------------------------------------------------------
    # 当前版本 / 冻结
    # ------------------------------------------------------------------

    def _remember(self, bundle: ContractBundle) -> None:
        self._history[bundle.version] = bundle
        while len(self._history) > self._history_limit:
            oldest = next(iter(self._history))
            if oldest == bundle.version:
                break
            self._history.pop(oldest, None)

    def _current_bundle(self) -> ContractBundle:
        """当前契约文件的真实版本（绕过轮内冻结 —— 修订管线必须相对文件判版本）。"""
        current = loader.get_bundle(self._pack_root, use_frozen=False)
        self._remember(current)
        return current

    def bundle(self) -> ContractBundle:
        """取当前契约（轮/任务冻结期内返回冻结版本；否则文件哈希变化时自动刷新）。"""
        current = loader.get_bundle(self._pack_root)
        self._remember(current)
        return current

    def freeze(self) -> ContractBundle:
        """冻结一个版本给当前对话轮/任务持有（之后保存新版本不影响它）。"""
        return self.bundle()

    @contextmanager
    def frozen(self) -> Iterator[ContractBundle | None]:
        """在当前上下文冻结契约版本（对话轮 / 任务边界用）。

        冻结期内 `bundle()` / `loader.get_bundle()` 恒返回同一版本；
        保存新契约必须走 `_current_bundle()`（文件真相），不会误触发 409。
        """
        with loader.frozen_bundle(pack_root=self._pack_root) as frozen:
            if frozen is not None:
                self._remember(frozen)
            yield frozen

    def get_version(self, version: str) -> ContractBundle | None:
        """按版本哈希取历史/当前 bundle（不存在 ⇒ None）。"""
        if not version:
            return None
        if version in self._history:
            return self._history[version]
        current = self._current_bundle()
        if current.version == version:
            return current
        return None

    def status(self) -> dict[str, Any]:
        b = self._current_bundle()
        contract = b.contract
        return {
            "version": b.version,
            "path": b.source_path,
            "counts": {
                "objects": len(contract.objects),
                "relations": len(contract.relations),
                "constraints": len(contract.constraints),
                "actions": len(contract.actions),
                "states": len(contract.states),
                "alignments": len(contract.alignments),
                "interlocks": len(contract.interlocks),
            },
            "pending_alignments": [a.id for a in contract.alignments if a.review == "pending"],
            "unverified_alignments": [
                a.id
                for a in contract.alignments
                if not alignment_mod.is_effective_equivalent(a)
            ],
        }

    # ------------------------------------------------------------------
    # 读侧查询（对象 / 关系 / 对齐 / 规则预检）
    # ------------------------------------------------------------------

    def list_objects(self) -> list[dict[str, Any]]:
        return [o.to_dict() for o in self.bundle().contract.objects]

    def get_object(self, object_id: str) -> dict[str, Any] | None:
        obj = self.bundle().contract.object(object_id)
        return obj.to_dict() if obj is not None else None

    def list_relations(self) -> list[dict[str, Any]]:
        return [r.to_dict() for r in self.bundle().contract.relations]

    def list_constraints(self) -> list[dict[str, Any]]:
        return [c.to_dict() for c in self.bundle().contract.constraints]

    def list_actions(self) -> list[dict[str, Any]]:
        return [a.to_dict() for a in self.bundle().contract.actions]

    def list_states(self) -> dict[str, dict[str, Any]]:
        return {key: sm.to_dict() for key, sm in self.bundle().contract.states.items()}

    def list_interlocks(self) -> list[dict[str, Any]]:
        return [i.to_dict() for i in self.bundle().contract.interlocks]

    def list_alignments(self) -> list[dict[str, Any]]:
        """全部对齐映射（附解析标记：是否等价 / 待复核 / 低置信度 / 提示语）。"""
        out: list[dict[str, Any]] = []
        for spec in self.bundle().contract.alignments:
            item = spec.to_dict()
            res = alignment_mod.resolve_alignment(spec)
            item["is_equivalent"] = res.is_equivalent
            item["pending_review"] = res.pending_review
            item["low_confidence"] = res.low_confidence
            item["unverified"] = res.unverified
            item["usable"] = res.usable
            item["warning"] = alignment_mod.warning_text(res)
            out.append(item)
        return out

    def resolve_alignment(self, alignment_id: str, value: Any = None) -> dict[str, Any]:
        spec = self.bundle().contract.alignment(alignment_id)
        if spec is None:
            raise UnknownAlignment(f"对齐映射不存在: {alignment_id}")
        res = alignment_mod.resolve_alignment(spec, value)
        payload = res.to_dict()
        payload["warning"] = alignment_mod.warning_text(res)
        return payload

    def evaluate_constraints(
        self, scope: str, values: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        triggered = rules.evaluate_constraints(self.bundle().contract, scope, values)
        return [t.to_dict() for t in triggered]

    def precheck_action(
        self,
        action_id: str,
        params: dict[str, Any] | None = None,
        subject_ref: str = "",
        state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        verdict = rules.check_action(
            self.bundle().contract, action_id, params or {}, subject_ref, state or {}
        )
        payload = verdict.to_dict()
        payload["action_id"] = action_id
        payload["subject_ref"] = subject_ref
        return payload

    def is_legal_transition(
        self,
        object_id: str,
        from_state: str,
        to_state: str,
        via_action_id: str | None = None,
    ) -> bool:
        return rules.is_legal_transition(
            self.bundle().contract, object_id, from_state, to_state, via_action_id
        )

    # ------------------------------------------------------------------
    # 修订管线
    # ------------------------------------------------------------------

    def _write_snapshot(self, current: ContractBundle) -> str:
        """保存旧版本快照；失败即抛 `SnapshotFailed`（调用方中止保存）。"""
        pack_name = Path(current.source_path).parent.name or "contract"
        try:
            snapshot = self._snapshot_store().write(
                current.raw_text.encode("utf-8"),
                kind="ontology_contract",
                database_name=pack_name,
                fmt="auto_ontology",
            )
        except Exception as exc:  # noqa: BLE001 - 任何快照失败都必须中止保存
            raise SnapshotFailed(
                f"保存前快照旧版本失败，已中止（原契约未被修改）: {type(exc).__name__}: {exc}"
            ) from exc
        try:
            self._snapshot_store().prune(SNAPSHOT_KEEP)
        except Exception:  # noqa: BLE001 - 清理失败不影响已落盘的快照
            logger.warning("[ontology.service] 清理旧快照失败（忽略）")
        return snapshot.id

    def _atomic_replace(self, path: Path, text: str) -> None:
        tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:  # pragma: no cover - 清理失败不掩盖原始异常
                pass
            raise SaveFailed(f"契约落盘失败（原文件保持不变）: {exc}") from exc

    def save_yaml(self, yaml_text: str, *, base_version: str, actor: str = "") -> ContractBundle:
        """保存契约：校验 → 快照旧版 → 原子写 → 刷新缓存。

        :raises MissingBaseVersion: 未带 base_version
        :raises VersionConflict: base_version 与当前版本不一致
        :raises ContractError: 新契约不合法（原文件不动、不落快照）
        :raises SnapshotFailed: 快照失败（原文件不动）
        :raises SaveFailed: 落盘失败
        """
        if not isinstance(base_version, str) or not base_version.strip():
            raise MissingBaseVersion("保存契约必须带 base_version（当前版本哈希）")
        with self._lock:
            current = self._current_bundle()
            if base_version.strip() != current.version:
                raise VersionConflict(current.version)
            # 1) 先校验：不合法 ⇒ 直接抛 ContractError（不落快照、不动文件）
            new_bundle = loader.load_contract_text(
                yaml_text, source_path=current.source_path
            )
            # 2) 快照旧版本（失败即中止）
            snapshot_id = self._write_snapshot(current)
            # 3) 原子替换
            path = Path(current.source_path)
            self._atomic_replace(path, yaml_text)
            # 4) 刷新缓存 + 版本历史
            loader.remember(new_bundle)
            self._remember(current)
            self._remember(new_bundle)
            logger.info(
                "[ontology.service] 契约已保存 %s → %s（snapshot=%s, actor=%s）",
                current.version[:12],
                new_bundle.version[:12],
                snapshot_id,
                actor or "unknown",
            )
            return new_bundle

    def review_alignment(
        self, alignment_id: str, review: str, *, base_version: str, actor: str = ""
    ) -> ContractBundle:
        """修改一条对齐映射的复核状态，并走完整保存管线。"""
        if review not in REVIEW_STATES:
            raise ValueError(f"review 必须是 {list(REVIEW_STATES)} 之一，实际 {review!r}")
        if not isinstance(base_version, str) or not base_version.strip():
            raise MissingBaseVersion("复核必须带 base_version（当前版本哈希）")
        with self._lock:
            current = self._current_bundle()
            if base_version.strip() != current.version:
                raise VersionConflict(current.version)
            if current.contract.alignment(alignment_id) is None:
                raise UnknownAlignment(f"对齐映射不存在: {alignment_id}")
            data = current.contract.to_dict()
            for item in data["alignments"]:
                if item.get("id") == alignment_id:
                    item["review"] = review
                    break
            import yaml

            yaml_text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
            return self.save_yaml(yaml_text, base_version=base_version, actor=actor)

    def draft_import(
        self,
        *,
        database_name: str = "",
        base_version: str | None = None,
        client: Any = None,
    ) -> dict[str, Any]:
        """AO 离线初稿导入（只产草案，不覆盖正式契约）。"""
        current = self._current_bundle()
        if base_version is not None and base_version.strip() != current.version:
            raise VersionConflict(current.version)
        from app.ontology import draft_import as draft_mod

        active_client = client if client is not None else self._ao_client
        return draft_mod.import_draft(
            contract=current.contract,
            base_version=current.version,
            draft_root=self.draft_dir(),
            client=active_client,
            database_name=database_name,
        )


# ============================================================
# 进程级装配点
# ============================================================

_SERVICE: ContractService | None = None
_SERVICE_LOCK = threading.Lock()


def get_contract_service() -> ContractService:
    """进程级单例（第一次调用时按 settings 默认路径装配）。"""
    global _SERVICE
    if _SERVICE is None:
        with _SERVICE_LOCK:
            if _SERVICE is None:
                _SERVICE = ContractService()
    return _SERVICE


def set_contract_service(service: ContractService | None) -> None:
    """注入/清空进程级服务（测试用；传 None 恢复按 settings 装配）。"""
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = service
