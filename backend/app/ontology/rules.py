"""
================================================================
模块名: app/ontology/rules.py
作用: L2 规则服务 —— **纯函数**（零 I/O）的约束求值 / 动作判定 / 状态转移
级别: L2 · 本体契约层
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.4 / §2.6.2 / S2
================================================================

设计思路:
  1. ⭐ **零 I/O**：不读文件、不连库、不发请求、不调 LLM ——
     判定完全由「契约 + 输入状态」决定 ⇒ 可复跑、可单测、可被
     ActionBus 领域校验闸 / safety 出口校验直接调用。
  2. ⭐ **缺省最严（fail-closed）**：
     · 约束条件里引用到的变量缺失 / 取值类型无法比较 ⇒ 该约束按**触发**处理；
     · 动作声明了状态效果但调用方没给当前状态 ⇒ 只有目标状态是该状态机的
       `initial`（新建对象）才放行，否则拒绝（`missing_state`）。
  3. ⭐ **约束触发优先级**：`stop` > `block_action` > `warn`，同级按 id 排序；
     `Verdict` 暴露 violated / reasons / evidence / required_actions / warnings。
  4. ⚠️ 条件表达式是**受控比较**（`变量 比较符 数值/字符串`），不做 eval。

抽象映射:
  `RuleEngine(contract)` + 模块级函数（contract 作为首个参数）
  `check_action` / `apply_effects` / `is_legal_transition` / `evaluate_constraints`

运行方式: 被 `app/ontology/service.py`（读侧工具）与 S4 ActionBus 领域校验闸调用。
================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from app.ontology.contract import (
    SEVERITY_PRIORITY,
    ActionSpec,
    ConstraintSpec,
    Contract,
)

#: 受控比较表达式：`变量 比较符 数值/字符串`
_COND_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_.]*)\s*(>=|<=|==|!=|>|<)\s*(.+?)\s*$")
_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_QUOTED_RE = re.compile(r"""^(?:"([^"]*)"|'([^']*)')$""")


class ConditionError(ValueError):
    """约束条件表达式语法不合法 / 取值无法比较。"""


class MissingValueError(ConditionError):
    """约束条件引用的变量缺失（调用方按 fail-closed 触发处理）。"""

    def __init__(self, var: str) -> None:
        super().__init__(f"缺少变量 {var}")
        self.var = var


def validate_condition(expr: str) -> None:
    """校验条件表达式语法（加载期调用）。"""
    if not isinstance(expr, str) or not expr.strip():
        raise ConditionError("条件表达式不能为空")
    m = _COND_RE.match(expr)
    if not m:
        raise ConditionError(
            f"不支持的条件表达式 {expr!r}（只支持 `变量 比较符 数值/字符串`）"
        )
    literal = m.group(3).strip()
    if not literal:
        raise ConditionError(f"条件表达式缺少比较值: {expr!r}")


def _lookup(values: Mapping[str, Any], path: str) -> Any:
    """按 `a.b` 路径取值；缺失返回 `_MISSING`。"""
    if path in values:
        return values[path]
    cur: Any = values
    for part in path.split("."):
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            return _MISSING
    return cur


_MISSING = object()


def _parse_literal(literal: str) -> tuple[bool, Any]:
    """返回 `(is_number, value)`。"""
    if _QUOTED_RE.match(literal):
        m = _QUOTED_RE.match(literal)
        assert m is not None
        return False, m.group(1) if m.group(1) is not None else m.group(2)
    if _NUMBER_RE.match(literal):
        return True, float(literal)
    return False, literal


def _eval_condition(expr: str, values: Mapping[str, Any]) -> bool:
    """求值受控比较表达式。

    :raises MissingValueError: 变量缺失
    :raises ConditionError: 表达式不支持或类型无法比较
    """
    if not isinstance(expr, str):
        raise ConditionError("条件表达式必须是字符串")
    m = _COND_RE.match(expr)
    if not m:
        raise ConditionError(f"不支持的条件表达式 {expr!r}")
    var, op, literal_raw = m.group(1), m.group(2), m.group(3).strip()
    actual = _lookup(values or {}, var)
    if actual is _MISSING:
        raise MissingValueError(var)
    is_number, literal = _parse_literal(literal_raw)

    if is_number:
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            try:
                left = float(actual)
            except (TypeError, ValueError) as exc:
                raise ConditionError(
                    f"变量 {var} 的值 {actual!r} 无法与数值 {literal_raw} 比较"
                ) from exc
        else:
            left = float(actual)
        right = float(literal)
        if op == ">":
            return left > right
        if op == ">=":
            return left >= right
        if op == "<":
            return left < right
        if op == "<=":
            return left <= right
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
    else:
        if op not in ("==", "!="):
            raise ConditionError(f"字符串比较只支持 == / !=，实际 {op!r}")
        left_s = str(actual)
        right_s = str(literal)
        return left_s == right_s if op == "==" else left_s != right_s
    raise ConditionError(f"不支持的比较符 {op!r}")


# ============================================================
# 结果模型
# ============================================================


@dataclass(frozen=True)
class TriggeredConstraint:
    """一条被触发的约束（含求值失败时的 fail-closed 标记）。"""

    id: str
    severity: str
    message: str
    evidence: str
    forbidden_actions: tuple[str, ...] = ()
    required_actions: tuple[str, ...] = ()
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
            "forbidden_actions": list(self.forbidden_actions),
            "required_actions": list(self.required_actions),
            "error": self.error,
        }


@dataclass(frozen=True)
class Verdict:
    """动作判定结果。"""

    allow: bool
    violated: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    required_actions: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    triggered: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "allow": self.allow,
            "violated": list(self.violated),
            "reasons": list(self.reasons),
            "evidence": list(self.evidence),
            "required_actions": list(self.required_actions),
            "warnings": list(self.warnings),
            "triggered": list(self.triggered),
        }


# ============================================================
# 约束求值
# ============================================================


def _triggered_from(spec: ConstraintSpec, error: str) -> TriggeredConstraint:
    message = spec.message
    if error:
        message = f"{spec.message}（条件无法求值: {error}）"
    return TriggeredConstraint(
        id=spec.id,
        severity=spec.severity,
        message=message,
        evidence=spec.evidence,
        forbidden_actions=spec.effect.forbid_actions,
        required_actions=spec.effect.require_actions,
        error=error,
    )


def evaluate_constraints(
    contract: Contract, scope: str, values: Mapping[str, Any] | None = None
) -> list[TriggeredConstraint]:
    """求值某对象作用域下全部约束，按触发优先级（stop → block_action → warn）排序。

    ⚠️ 变量缺失 / 类型无法比较 ⇒ **按触发处理**（fail-closed），
      并在 `error` 里注明原因（不静默放行）。
    """
    vals = values or {}
    triggered: list[TriggeredConstraint] = []
    for spec in contract.constraints:
        if spec.scope != scope:
            continue
        try:
            hit = _eval_condition(spec.when, vals)
            error = ""
        except ConditionError as exc:
            hit = True
            error = str(exc)
        if hit:
            triggered.append(_triggered_from(spec, error))
    triggered.sort(key=lambda t: (SEVERITY_PRIORITY.get(t.severity, 99), t.id))
    return triggered


# ============================================================
# 状态机
# ============================================================


def is_legal_transition(
    contract: Contract,
    object_id: str,
    from_state: str,
    to_state: str,
    via_action_id: str | None = None,
) -> bool:
    """判断 `object_id` 从 `from_state` 到 `to_state` 的转移是否在契约中声明。

    `via_action_id is None` ⇒ 只看是否存在该状态转移（不限定动作）；
    给定动作 ⇒ 要求该转移的 `via` 列表包含该动作。
    """
    sm = contract.states.get(object_id)
    if sm is None:
        return False
    if from_state not in sm.states or to_state not in sm.states:
        return False
    for tr in sm.transitions:
        if tr.from_state != from_state or tr.to_state != to_state:
            continue
        if via_action_id is None:
            return True
        if via_action_id in tr.via:
            return True
    return False


def apply_effects(contract: Contract, action_id: str, state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """把动作声明的状态效果应用到状态副本上（不修改入参）。"""
    action = contract.action(action_id)
    if action is None:
        raise KeyError(f"未知动作: {action_id}")
    out: dict[str, Any] = dict(state or {})
    expected_key = f"{action.scope}.state"
    for key, value in action.effects.items():
        if key == expected_key:
            out["state"] = value
        else:  # pragma: no cover - 加载期已拦
            out[key] = value
    return out


# ============================================================
# 动作判定
# ============================================================


_PARAM_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, Mapping),
}


def _validate_params(schema: Mapping[str, Any], params: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(params, Mapping):
        return ["params 必须是映射对象"]
    props = schema.get("properties") or {}
    for req in schema.get("required") or []:
        if req not in params or params.get(req) in (None, ""):
            errors.append(f"缺少必填参数 {req}")
    for key, value in params.items():
        if key not in props:
            errors.append(f"未知参数 {key}")
            continue
        spec = props[key]
        ptype = spec.get("type") if isinstance(spec, Mapping) else None
        checker = _PARAM_TYPE_CHECKS.get(str(ptype))
        if checker is not None and value is not None and not checker(value):
            errors.append(f"参数 {key} 类型应为 {ptype}，实际 {type(value).__name__}")
    return errors


def check_action(
    contract: Contract,
    action_id: str,
    params: Mapping[str, Any] | None = None,
    subject_ref: str = "",
    state: Mapping[str, Any] | None = None,
) -> Verdict:
    """判定动作在当前状态下是否允许执行。

    步骤：未知动作 → 参数校验 → 约束求值（含前置约束/禁止动作）→
    状态守卫 → 合法状态转移。
    """
    action: ActionSpec | None = contract.action(action_id)
    if action is None:
        return Verdict(
            allow=False,
            reasons=(f"unknown_action:{action_id}",),
        )

    reasons: list[str] = []
    evidence: list[str] = []
    violated: list[str] = []
    required: list[str] = []
    warnings: list[str] = []

    def _add_violated(cid: str) -> None:
        if cid not in violated:
            violated.append(cid)

    # ---- 1) 参数校验 ----
    param_errors = _validate_params(action.params_schema, params or {})
    for err in param_errors:
        reasons.append(f"invalid_params:{err}")

    # ---- 2) 约束求值 ----
    values: Mapping[str, Any] = state if isinstance(state, Mapping) else {}
    current_state = values.get("state") if isinstance(values, Mapping) else None
    triggered = evaluate_constraints(contract, action.scope, values)
    precondition_constraints = {p for p in action.preconditions if isinstance(p, str)}
    for tc in triggered:
        is_forbidden = action_id in tc.forbidden_actions
        is_precondition = tc.id in precondition_constraints
        if is_forbidden or is_precondition:
            _add_violated(tc.id)
            reasons.append(f"constraint:{tc.id}:{tc.message}")
            if tc.evidence and tc.evidence not in evidence:
                evidence.append(tc.evidence)
        if tc.required_actions:
            for req in tc.required_actions:
                if req not in required:
                    required.append(req)
        if tc.severity == "warn" and not is_forbidden and not is_precondition:
            warnings.append(f"{tc.id}:{tc.message}")
        elif tc.severity == "warn" and not is_forbidden and is_precondition:
            warnings.append(f"{tc.id}:{tc.message}")

    # ---- 3) 状态守卫 ----
    for pre in action.preconditions:
        if isinstance(pre, Mapping) and "state_in" in pre:
            allowed = list(pre.get("state_in") or ())
            if current_state not in allowed:
                reasons.append(
                    f"state_guard:{action.scope}.state 必须在 {allowed} 中，实际 {current_state!r}"
                )

    # ---- 4) 合法状态转移 ----
    sm = contract.states.get(action.scope)
    effect_key = f"{action.scope}.state"
    if sm is not None and effect_key in action.effects:
        target = action.effects[effect_key]
        if current_state is None:
            if target != sm.initial:
                reasons.append(
                    f"missing_state:缺少当前状态，无法验证 {action.scope} 转移到 {target!r}"
                )
        elif not is_legal_transition(
            contract, action.scope, str(current_state), str(target), via_action_id=action.id
        ):
            reasons.append(
                f"illegal_transition:{action.scope}:{current_state}->{target}（via {action.id}）"
            )

    allow = not reasons
    return Verdict(
        allow=allow,
        violated=tuple(violated),
        reasons=tuple(reasons),
        evidence=tuple(evidence),
        required_actions=tuple(required),
        warnings=tuple(warnings),
        triggered=tuple(tc.id for tc in triggered),
    )


# ============================================================
# 引擎门面（服务层按契约版本缓存一个实例）
# ============================================================


@dataclass(frozen=True)
class RuleEngine:
    """绑定一份契约的规则引擎（纯函数，无状态）。"""

    contract: Contract

    def evaluate_constraints(
        self, scope: str, values: Mapping[str, Any] | None = None
    ) -> list[TriggeredConstraint]:
        return evaluate_constraints(self.contract, scope, values)

    def check_action(
        self,
        action_id: str,
        params: Mapping[str, Any] | None = None,
        subject_ref: str = "",
        state: Mapping[str, Any] | None = None,
    ) -> Verdict:
        return check_action(self.contract, action_id, params, subject_ref, state)

    def apply_effects(self, action_id: str, state: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return apply_effects(self.contract, action_id, state)

    def is_legal_transition(
        self, object_id: str, from_state: str, to_state: str, via_action_id: str | None = None
    ) -> bool:
        return is_legal_transition(
            self.contract, object_id, from_state, to_state, via_action_id
        )
