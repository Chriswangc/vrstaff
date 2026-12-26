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
    """兼容旧调用点；真实实现见 `validation.scope.resolve_subject_ref`。"""
    from app.agent.validation import scope as scope_adapter

    return scope_adapter.resolve_subject_ref(scope, params)


def collect_values(scope: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """从 L1 读取目标对象的当前状态与观测值（读不到 ⇒ 空，不填 0）。"""
    from app.agent.validation import scope as scope_adapter

    return scope_adapter.load_scope_values(scope, params)


#: 机理规则文档解析缓存（key = 绝对路径 + mtime_ns，文件被修订后自动失效）
_MECH_DOC_CACHE: dict[tuple[str, int], Any] = {}


def _mechanism_ref_check(
    loaded: Any,
    scope: str,
    state_values: Mapping[str, Any],
    action_id: str,
    *,
    pack: Any = None,
    pack_root: Any = None,
) -> tuple[list[str], list[str], list[str]]:
    """求值当前 scope 约束的 `mechanism_ref`（L3 机理规则作为动作闸输入）。

    返回 `(blocking_constraint_ids, warnings, evidence)`：

    · 机理求值「触发」⇒ 该约束与直接 `when` 取**并集**（保守触发）：若动作在
      `forbid_actions` 里或约束是动作 precondition ⇒ 拒绝；severity=warn 的只记警告。
    · 机理求值报错（缺输入 / 未知机制）⇒ 该约束按触发处理（fail-closed）。
    · 机理规则文件不可用 ⇒ 只记一条可见警告（不伪造求值结果）。
    """
    constraints = [
        c
        for c in (getattr(loaded, "constraints", ()) or ())
        if getattr(c, "scope", "") == scope and str(getattr(c, "mechanism_ref", "") or "").strip()
    ]
    if not constraints:
        return [], [], []
    pack_obj = pack
    if pack_obj is None:
        try:
            from app.packs.runtime import get_active_pack

            pack_obj = get_active_pack()
        except Exception:  # noqa: BLE001
            pack_obj = None
    rel = ""
    if pack_obj is not None:
        rel = str(
            getattr(getattr(pack_obj, "knowledge", None), "mechanism", "") or ""
        ).strip()
    root = pack_root if pack_root is not None else getattr(pack_obj, "root", None)
    if not rel or root is None:
        return [], ["mechanism_unavailable:机理规则未配置，跳过 mechanism_ref 求值"], []
    try:
        from pathlib import Path

        from app.knowledge import mechanism as mech_mod

        path = Path(root) / rel
        cache_key = (str(path.resolve()), path.stat().st_mtime_ns)
        doc = _MECH_DOC_CACHE.get(cache_key)
        if doc is None:
            doc = mech_mod.load_mechanism_file(path)
            _MECH_DOC_CACHE[cache_key] = doc
    except Exception as exc:  # noqa: BLE001 - 机理文件不可用只告警
        return (
            [],
            [f"mechanism_unavailable:{type(exc).__name__}: {exc}"],
            [],
        )

    action = loaded.action(action_id)
    preconditions = {
        p for p in (getattr(action, "preconditions", ()) or ()) if isinstance(p, str)
    }
    blocking: list[str] = []
    warnings: list[str] = []
    evidence: list[str] = []
    for spec in constraints:
        ref = str(spec.mechanism_ref).strip()
        try:
            result = mech_mod.evaluate_mechanism(doc, ref, state_values)
            triggered = bool(getattr(result, "triggered", False))
            err = ""
        except Exception as exc:  # noqa: BLE001 - 缺输入/未知机制 ⇒ fail-closed 触发
            triggered = True
            err = f"{type(exc).__name__}: {exc}"
        if not triggered:
            continue
        ev = str(getattr(spec, "evidence", "") or "").strip()
        if ev and ev not in evidence:
            evidence.append(ev)
        if err:
            warnings.append(f"mechanism:{ref}:{err}")
        forbidden = action_id in (getattr(spec.effect, "forbid_actions", ()) or ())
        if forbidden or spec.id in preconditions:
            blocking.append(spec.id)
        elif spec.severity == "warn":
            warnings.append(f"{spec.id}:{spec.message}")
    return blocking, warnings, evidence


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
    # ---- L3 机理规则作为动作闸输入（A7）：mechanism_ref 触发与直接 when 取并集 ----
    mech_blocking, mech_warnings, mech_evidence = _mechanism_ref_check(
        loaded,
        scope,
        state_values,
        normalized_id,
        pack=pack,
        pack_root=pack_root,
    )
    verdict_warnings = tuple(verdict.warnings) + tuple(mech_warnings)
    if not verdict.allow or mech_blocking:
        ids_list = list(verdict.violated or ())
        for cid in mech_blocking:
            if cid not in ids_list:
                ids_list.append(cid)
        ids = tuple(ids_list or ("action_check",))
        evidence_list = list(verdict.evidence)
        for ev in mech_evidence:
            if ev not in evidence_list:
                evidence_list.append(ev)
        evidence = tuple(evidence_list)
        reason = "domain:" + ",".join(ids)
        if evidence:
            reason += f" ({'; '.join(evidence)})"
        if verdict.reasons:
            reason += " —— " + "; ".join(verdict.reasons)
        if mech_blocking and verdict.allow:
            messages = []
            for spec in loaded.constraints:
                if spec.id in mech_blocking:
                    messages.append(f"constraint:{spec.id}:{spec.message}")
            if messages:
                reason += " —— " + "; ".join(messages)
        return GateDecision(
            allowed=False,
            status=STATUS_DENIED,
            reason=reason,
            action_id=normalized_id,
            violated=ids,
            evidence=evidence,
            warnings=verdict_warnings,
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
            warnings=verdict_warnings,
            risk=action.risk,
            approval=action.approval,
            subject_ref=subject_ref,
            normalized=normalized,
        )
    if not ctrl.interlock.allowed:
        # 联锁条件无法求值（缺值/表达式不支持）⇒ fail-closed，拒绝而不是放行
        ids = tuple(ctrl.interlock.undetermined or ("interlock_undetermined",))
        reason = (
            "domain:interlock_undetermined ("
            + ",".join(ids)
            + ") —— 联锁条件无法求值（缺值或不支持的表达式），按 fail-closed 拒绝"
        )
        return GateDecision(
            allowed=False,
            status=STATUS_DENIED,
            reason=reason,
            action_id=normalized_id,
            violated=ids,
            warnings=verdict_warnings,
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
        warnings=verdict_warnings,
        risk=action.risk,
        approval=action.approval,
        subject_ref=subject_ref,
        normalized=normalized,
    )
