"""
================================================================
模块名: app/agent/validation/action_gate.py
作用: 动作前领域校验闸（ActionBus 内，状态机闸 + 风险闸之后）
级别: L4 · 智能体层（验证系统第一处）
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.6.2 / S4
================================================================

设计思路:
  1. ⭐ 判定**全部确定性**：契约约束/前置/状态转移由 `ontology.rules.check_action`
     （纯函数）求值；安全联锁由 `app/data/control.py` 独立执行。
  2. ⭐ 取值是**真实数据**：按动作 scope 从 L1 读取目标对象的当前状态与最新
     观测值（如设备当前 state 与各测点最新读数，K → ℃ 换算口径来自对齐映射）。
     读不到 ⇒ 缺值（不填 0）—— 规则层按 fail-closed 处理。
  3. ⭐ 联锁独立于契约：除契约声明的 `interlocks` 外，还读取随包
     `data/interlocks.yaml`（控制层自己的副本）—— 契约被误改/误删仍会拦。
  4. 返回 `GateDecision.status`：`OK` / `DENIED`（领域约束拒绝）/
     `INTERLOCKED`（控制层联锁拒绝）。
     `DENIED` 的 reason 以 `domain:` 开头并带约束 id + 证据编号（审计口径）。

运行方式:
  from app.agent.validation.action_gate import evaluate_action_gate
  d = evaluate_action_gate("set_load", {"asset_no": "EQ-0001"}, pack=pack)
================================================================
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Mapping

logger = logging.getLogger(__name__)

STATUS_OK = "OK"
STATUS_DENIED = "DENIED"
STATUS_INTERLOCKED = "INTERLOCKED"


@dataclass(frozen=True)
class GateDecision:
    """领域校验闸的判定结果。"""

    allowed: bool
    status: str = STATUS_OK
    reason: str = ""
    action_id: str = ""
    violated: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    risk: str = ""
    approval: str = ""
    subject_ref: str = ""
    #: 归一化后的动作参数（入参与 schema 对齐，供复核查用）
    normalized: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "status": self.status,
            "reason": self.reason,
            "action_id": self.action_id,
            "violated": list(self.violated),
            "evidence": list(self.evidence),
            "warnings": list(self.warnings),
            "risk": self.risk,
            "approval": self.approval,
            "subject_ref": self.subject_ref,
        }


def resolve_contract(*, contract: Any = None, pack: Any = None, pack_root: Any = None):
    """取本体契约（优先显式传入，其次按包根加载）。失败返回 None。"""
    if contract is not None:
        return contract
    root = pack_root
    if root is None and pack is not None:
        root = getattr(pack, "root", None)
    if root is None:
        try:
            from app.packs.runtime import get_active_pack

            root = get_active_pack().root
        except Exception:  # noqa: BLE001 - 无激活包
            return None
    try:
        from app.ontology import loader

        return loader.get_bundle(root).contract
    except Exception as exc:  # noqa: BLE001 - 契约不可用 ⇒ 调用方 fail-closed
        logger.debug("[action_gate] 契约加载失败: %s: %s", type(exc).__name__, exc)
        return None


def normalize_params(contract: Any, action_id: str, args: Mapping[str, Any] | None) -> dict[str, Any]:
    """把工具入参归一化为契约动作参数（如设备键别名解析为 asset_no）。"""
    params = dict(args or {})
    action = contract.action(action_id) if contract is not None else None
    if action is None:
        return params
    props = action.params_schema.get("properties") or {}
    if "asset_no" in props and not params.get("asset_no"):
        ref = params.get("device_ref") or params.get("device_key")
        if ref:
            try:
                from app.data import db

                resolved = db.resolve_device_ref(str(ref))
            except Exception:  # noqa: BLE001
                resolved = None
            params["asset_no"] = (resolved or {}).get("asset_no") or str(ref)
    return params


def _subject_ref(scope: str, params: Mapping[str, Any]) -> str:
    if scope == "equipment":
        return str(params.get("asset_no") or params.get("device_ref") or "")
    if scope == "work_order":
        wid = params.get("work_order_id") or params.get("id") or ""
        return str(wid)
    if scope == "alarm":
        aid = params.get("alarm_id") or params.get("id") or ""
        return str(aid)
    return ""


def collect_values(scope: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """从 L1 读取目标对象的当前状态与观测值（读不到 ⇒ 空，不填 0）。"""
    values: dict[str, Any] = {}
    try:
        from app.data import db
    except Exception:  # noqa: BLE001
        return values
    try:
        if scope == "equipment":
            asset_no = str(params.get("asset_no") or params.get("device_ref") or "")
            if not asset_no:
                return values
            values.update(db.latest_equipment_values(asset_no))
            row = db.get_device_state(asset_no)
            if row:
                values["state"] = row.get("state")
        elif scope == "work_order":
            wid = params.get("work_order_id") or params.get("id")
            if wid is None:
                return values
            row = db.get_work_order(int(wid))
            if row:
                values["state"] = row.get("status")
                values.update({k: v for k, v in row.items() if k != "status"})
        elif scope == "alarm":
            aid = params.get("alarm_id") or params.get("id")
            if aid is None:
                return values
            row = db.get_alarm(int(aid))
            if row:
                values["state"] = row.get("status")
                values.update({k: v for k, v in row.items() if k != "status"})
    except Exception as exc:  # noqa: BLE001 - 缺值交给规则层 fail-closed
        logger.debug("[action_gate] 取值失败 scope=%s: %s: %s", scope, type(exc).__name__, exc)
    return values


def _all_interlocks(
    contract: Any,
    *,
    pack: Any = None,
    pack_root: Any = None,
    interlocks: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
) -> list[dict[str, Any]]:
    """契约联锁 ∪ 独立联锁文件 ∪ 显式传入联锁。任何一份触发都拦。"""
    rules: list[dict[str, Any]] = []
    try:
        for spec in getattr(contract, "interlocks", ()) or ():
            rules.append(spec.to_dict() if hasattr(spec, "to_dict") else dict(spec))
    except Exception:  # noqa: BLE001
        pass
    root = pack_root if pack_root is not None else getattr(pack, "root", None)
    try:
        from app.data import control

        rules.extend(control.load_interlocks(root))
    except Exception:  # noqa: BLE001
        pass
    for item in interlocks or ():
        if isinstance(item, dict):
            rules.append(dict(item))
    return rules


def evaluate_action_gate(
    action_id: str,
    params: Mapping[str, Any] | None = None,
    *,
    contract: Any = None,
    pack: Any = None,
    pack_root: Any = None,
    values: Mapping[str, Any] | None = None,
    state: Any = None,
    interlocks: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
) -> GateDecision:
    """动作前领域校验：契约规则 + 控制层联锁（确定性）。"""
    normalized_id = str(action_id or "").strip()
    if not normalized_id:
        return GateDecision(
            allowed=False,
            status=STATUS_DENIED,
            reason="domain:missing_action —— 写类调用必须声明本体动作 id",
            violated=("missing_action",),
        )
    loaded = resolve_contract(contract=contract, pack=pack, pack_root=pack_root)
    if loaded is None:
        return GateDecision(
            allowed=False,
            status=STATUS_DENIED,
            reason="domain:contract_unavailable —— 本体契约不可用，拒绝写操作",
            action_id=normalized_id,
            violated=("contract_unavailable",),
        )
    action = loaded.action(normalized_id)
    if action is None:
        return GateDecision(
            allowed=False,
            status=STATUS_DENIED,
            reason=f"domain:unknown_action —— 契约中不存在动作 {normalized_id!r}",
            action_id=normalized_id,
            violated=("unknown_action",),
        )

    from app.ontology import rules

    normalized = normalize_params(loaded, normalized_id, params)
    scope = action.scope
    subject_ref = _subject_ref(scope, normalized)
    state_values = collect_values(scope, normalized)
    if values:
        state_values.update(dict(values))
    if isinstance(state, Mapping):
        state_values.update(state)
    elif state is not None:
        state_values["state"] = state

    verdict = rules.check_action(
        loaded, normalized_id, normalized, subject_ref=subject_ref, state=state_values
    )
    if not verdict.allow:
        ids = verdict.violated or ("action_check",)
        evidence = tuple(verdict.evidence)
        reason = "domain:" + ",".join(ids)
        if evidence:
            reason += f" ({'; '.join(evidence)})"
        if verdict.reasons:
            reason += " —— " + "; ".join(verdict.reasons)
        return GateDecision(
            allowed=False,
            status=STATUS_DENIED,
            reason=reason,
            action_id=normalized_id,
            violated=ids,
            evidence=evidence,
            warnings=tuple(verdict.warnings),
            risk=action.risk,
            approval=action.approval,
            subject_ref=subject_ref,
            normalized=normalized,
        )

    # ---- 控制层联锁（独立于 agent 参数与审批；任一联锁激活即拒绝） ----
    from app.data import control

    all_rules = _all_interlocks(
        loaded, pack=pack, pack_root=pack_root, interlocks=interlocks
    )
    ctrl = control.submit_command(
        subject_ref, normalized_id, values=state_values, interlocks=all_rules
    )
    if ctrl.status == "INTERLOCKED":
        hits = list(ctrl.interlock.violated)
        ids = tuple(h.id for h in hits)
        ev = tuple(h.evidence for h in hits if h.evidence)
        reason = "interlock:" + ",".join(ids)
        if ev:
            reason += f" ({'; '.join(ev)})"
        detail = "; ".join(h.message for h in hits if h.message)
        if detail:
            reason += " —— " + detail
        return GateDecision(
            allowed=False,
            status=STATUS_INTERLOCKED,
            reason=reason,
            action_id=normalized_id,
            violated=ids,
            evidence=ev,
            warnings=tuple(verdict.warnings),
            risk=action.risk,
            approval=action.approval,
            subject_ref=subject_ref,
            normalized=normalized,
        )

    return GateDecision(
        allowed=True,
        status=STATUS_OK,
        reason="",
        action_id=normalized_id,
        warnings=tuple(verdict.warnings),
        risk=action.risk,
        approval=action.approval,
        subject_ref=subject_ref,
        normalized=normalized,
    )
