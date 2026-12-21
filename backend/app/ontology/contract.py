"""
================================================================
模块名: app/ontology/contract.py
作用: L2 本体契约的数据模型与**字段级**校验（ontology.yaml 的真相源）
级别: L2 · 本体契约层
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.4 / S2
================================================================

设计思路:
  1. ⭐ 契约是**运行期唯一真相源**：对象 / 关系 / 约束 / 动作 / 状态机 /
     对齐映射 / 安全联锁七块声明都在这里建模；任何引用不一致
     （动作引用不存在的约束、状态机引用不存在的动作、对齐缺字段…）
     ⇒ **拒绝加载**（抛 `ContractError`），**不降级**。
  2. ⭐ `equivalent` 对齐映射的闸门在此调用 `alignment.gate_errors`：
     `confidence >= 0.95` 且 `review == approved`，否则拒绝加载。
  3. ⭐ 本模块只做「形状 + 引用完整性」校验；条件求值与动作判定在
     `rules.py`（纯函数零 I/O），文件读取/哈希/缓存编译在 `loader.py`。
  4. ⚠️ 不 import `app.packs.loader`（声明加载层是组合根的事，
     四层依赖方向守卫钉住）。

抽象映射:
  `parse_contract(dict)` / `parse_contract_yaml(text)` ──▶ `Contract`
  `Contract.to_dict()` ──▶ 与 YAML 同形的可序列化结构

运行方式: 由 `loader.py` / `service.py` 调用。
================================================================
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from functools import cached_property
from typing import Any, Mapping

from app.ontology.alignment import (
    ALIGNMENT_TYPES,
    REVIEW_STATES,
    gate_errors,
)

#: 契约允许的顶层字段（多余字段 ⇒ 拼错被静默忽略 ⇒ 拒绝）
TOP_LEVEL_KEYS = frozenset(
    {
        "version",
        "objects",
        "relations",
        "constraints",
        "actions",
        "states",
        "alignments",
        "interlocks",
    }
)

#: 约束严重级别（决定触发优先级：stop > block_action > warn）
SEVERITIES: tuple[str, ...] = ("stop", "block_action", "warn")
SEVERITY_PRIORITY: dict[str, int] = {"stop": 0, "block_action": 1, "warn": 2}

#: 动作风险档（与 app/agent/actions/risk.py 同口径）
ACTION_RISKS: tuple[str, ...] = ("READ", "WRITE", "EXTERNAL", "DESTRUCTIVE")

#: 审批要求
APPROVALS: tuple[str, ...] = ("auto", "required")

#: 对象属性声明类型
ATTRIBUTE_TYPES: tuple[str, ...] = ("text", "int", "float", "bool", "enum", "json")

#: JSON-schema 参数类型白名单（params_schema.properties[*].type）
PARAM_TYPES: tuple[str, ...] = (
    "string",
    "number",
    "integer",
    "boolean",
    "array",
    "object",
)

_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_TOOL_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*:[A-Za-z_][A-Za-z0-9_-]*$")
_STATE_EFFECT_KEY = re.compile(r"^[a-z][a-z0-9_]*\.state$")

#: 联锁条件（控制层 `app/data/control.py` 只支持数值比较 ⇒ 加载期就拦住
#: 非数值表达式，否则联锁会**静默永不触发**）
_INTERLOCK_NUMERIC_COND = re.compile(
    r"^\s*[A-Za-z_][A-Za-z0-9_.]*\s*(>=|<=|==|>|<)\s*-?\d+(?:\.\d+)?\s*$"
)

_ALLOWED_KEYS: dict[str, frozenset[str]] = {
    "object": frozenset(
        {"id", "label", "description", "identity", "attributes", "states_ref", "aliases"}
    ),
    "attribute": frozenset({"id", "type", "unit", "source", "description", "mapped_by"}),
    "relation": frozenset({"id", "from", "to", "label", "source", "description"}),
    "constraint": frozenset(
        {"id", "scope", "when", "effect", "severity", "message", "evidence", "mechanism_ref", "description"}
    ),
    "action": frozenset(
        {
            "id",
            "label",
            "scope",
            "description",
            "params_schema",
            "preconditions",
            "effects",
            "risk",
            "approval",
            "tool",
            "interlock_refs",
        }
    ),
    "state_machine": frozenset({"initial", "states", "transitions"}),
    "transition": frozenset({"from", "to", "via", "guard"}),
    "alignment": frozenset(
        {"id", "from", "to", "type", "condition", "confidence", "source", "review", "description"}
    ),
    "interlock": frozenset({"id", "scope", "when", "forbid_actions", "message", "evidence"}),
    "effect": frozenset({"forbid_actions", "require_actions"}),
    "params_schema": frozenset({"type", "properties", "required", "description"}),
}


# ============================================================
# 错误
# ============================================================


@dataclass(frozen=True)
class ContractFieldError:
    """一条字段级契约错误（field 指向具体路径）。"""

    field: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"field": self.field, "message": self.message}

    def __str__(self) -> str:  # pragma: no cover - 调试辅助
        return f"{self.field}: {self.message}"


class ContractError(ValueError):
    """契约不合法 —— 调用方必须拒绝加载/拒绝保存，**不降级**。"""

    def __init__(self, errors: list[tuple[str, str]] | str) -> None:
        if isinstance(errors, str):
            errors = [("contract", errors)]
        self.field_errors: tuple[ContractFieldError, ...] = tuple(
            ContractFieldError(field=str(f), message=str(m)) for f, m in errors
        )
        super().__init__("；".join(f"{e.field}: {e.message}" for e in self.field_errors))

    @property
    def errors(self) -> list[tuple[str, str]]:
        return [(e.field, e.message) for e in self.field_errors]

    def to_dicts(self) -> list[dict[str, str]]:
        return [e.to_dict() for e in self.field_errors]


# ============================================================
# 数据模型（不可变）
# ============================================================


@dataclass(frozen=True)
class AttributeSpec:
    id: str
    type: str = "text"
    unit: str = ""
    source: str = ""
    description: str = ""
    mapped_by: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ObjectSpec:
    id: str
    label: str = ""
    description: str = ""
    identity: tuple[str, ...] = ()
    attributes: tuple[AttributeSpec, ...] = ()
    states_ref: str = ""
    aliases: tuple[str, ...] = ()

    def attribute(self, attr_id: str) -> AttributeSpec | None:
        for attr in self.attributes:
            if attr.id == attr_id:
                return attr
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "identity": list(self.identity),
            "attributes": [a.to_dict() for a in self.attributes],
            "states_ref": self.states_ref,
            "aliases": list(self.aliases),
        }


@dataclass(frozen=True)
class RelationSpec:
    id: str
    from_object: str = ""
    to_object: str = ""
    label: str = ""
    source: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "from": self.from_object,
            "to": self.to_object,
            "label": self.label,
            "source": self.source,
            "description": self.description,
        }


@dataclass(frozen=True)
class ConstraintEffect:
    forbid_actions: tuple[str, ...] = ()
    require_actions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "forbid_actions": list(self.forbid_actions),
            "require_actions": list(self.require_actions),
        }


@dataclass(frozen=True)
class ConstraintSpec:
    id: str
    scope: str = ""
    when: str = ""
    effect: ConstraintEffect = field(default_factory=ConstraintEffect)
    severity: str = "warn"
    message: str = ""
    evidence: str = ""
    mechanism_ref: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "scope": self.scope,
            "when": self.when,
            "effect": self.effect.to_dict(),
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
        }
        if self.mechanism_ref:
            out["mechanism_ref"] = self.mechanism_ref
        if self.description:
            out["description"] = self.description
        return out


@dataclass(frozen=True)
class ActionSpec:
    id: str
    label: str = ""
    scope: str = ""
    params_schema: Mapping[str, Any] = field(default_factory=dict)
    preconditions: tuple[Any, ...] = ()
    effects: Mapping[str, Any] = field(default_factory=dict)
    risk: str = "DESTRUCTIVE"
    approval: str = "required"
    tool: str = ""
    interlock_refs: tuple[str, ...] = ()
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        preconditions: list[Any] = []
        for item in self.preconditions:
            if isinstance(item, Mapping):
                preconditions.append({"state_in": list(item.get("state_in") or ())})
            else:
                preconditions.append(str(item))
        out: dict[str, Any] = {
            "id": self.id,
            "label": self.label,
            "scope": self.scope,
            "params_schema": dict(self.params_schema),
            "preconditions": preconditions,
            "effects": dict(self.effects),
            "risk": self.risk,
            "approval": self.approval,
            "tool": self.tool,
            "interlock_refs": list(self.interlock_refs),
        }
        if self.description:
            out["description"] = self.description
        return out


@dataclass(frozen=True)
class TransitionSpec:
    from_state: str
    to_state: str
    via: tuple[str, ...] = ()
    guard: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "from": self.from_state,
            "to": self.to_state,
            "via": list(self.via),
        }
        if self.guard:
            out["guard"] = self.guard
        return out


@dataclass(frozen=True)
class StateMachineSpec:
    id: str
    initial: str = ""
    states: tuple[str, ...] = ()
    transitions: tuple[TransitionSpec, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial": self.initial,
            "states": list(self.states),
            "transitions": [t.to_dict() for t in self.transitions],
        }


@dataclass(frozen=True)
class AlignmentSpec:
    id: str
    from_ref: str = ""
    to_ref: str = ""
    type: str = "conditional"
    condition: str = ""
    confidence: float = 0.0
    source: str = ""
    review: str = "pending"
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "from": self.from_ref,
            "to": self.to_ref,
            "type": self.type,
            "condition": self.condition,
            "confidence": self.confidence,
            "source": self.source,
            "review": self.review,
        }
        if self.description:
            out["description"] = self.description
        return out


@dataclass(frozen=True)
class InterlockSpec:
    id: str
    scope: str = ""
    when: str = ""
    forbid_actions: tuple[str, ...] = ()
    message: str = ""
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "scope": self.scope,
            "when": self.when,
            "forbid_actions": list(self.forbid_actions),
            "message": self.message,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class Contract:
    """一份不可变的领域本体契约。"""

    version: int = 1
    objects: tuple[ObjectSpec, ...] = ()
    relations: tuple[RelationSpec, ...] = ()
    constraints: tuple[ConstraintSpec, ...] = ()
    actions: tuple[ActionSpec, ...] = ()
    states: Mapping[str, StateMachineSpec] = field(default_factory=dict)
    alignments: tuple[AlignmentSpec, ...] = ()
    interlocks: tuple[InterlockSpec, ...] = ()

    @cached_property
    def object_map(self) -> dict[str, ObjectSpec]:
        return {o.id: o for o in self.objects}

    @cached_property
    def relation_map(self) -> dict[str, RelationSpec]:
        return {r.id: r for r in self.relations}

    @cached_property
    def constraint_map(self) -> dict[str, ConstraintSpec]:
        return {c.id: c for c in self.constraints}

    @cached_property
    def action_map(self) -> dict[str, ActionSpec]:
        return {a.id: a for a in self.actions}

    @cached_property
    def alignment_map(self) -> dict[str, AlignmentSpec]:
        return {a.id: a for a in self.alignments}

    @cached_property
    def interlock_map(self) -> dict[str, InterlockSpec]:
        return {i.id: i for i in self.interlocks}

    def object(self, object_id: str) -> ObjectSpec | None:
        return self.object_map.get(object_id)

    def action(self, action_id: str) -> ActionSpec | None:
        return self.action_map.get(action_id)

    def constraint(self, constraint_id: str) -> ConstraintSpec | None:
        return self.constraint_map.get(constraint_id)

    def alignment(self, alignment_id: str) -> AlignmentSpec | None:
        return self.alignment_map.get(alignment_id)

    def interlock(self, interlock_id: str) -> InterlockSpec | None:
        return self.interlock_map.get(interlock_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "objects": [o.to_dict() for o in self.objects],
            "relations": [r.to_dict() for r in self.relations],
            "constraints": [c.to_dict() for c in self.constraints],
            "actions": [a.to_dict() for a in self.actions],
            "states": {key: sm.to_dict() for key, sm in self.states.items()},
            "alignments": [a.to_dict() for a in self.alignments],
            "interlocks": [i.to_dict() for i in self.interlocks],
        }


# ============================================================
# 校验辅助
# ============================================================


def _unknown_keys(item: Mapping[str, Any], kind: str, field_path: str, errors: list[tuple[str, str]]) -> None:
    allowed = _ALLOWED_KEYS[kind]
    for key in item:
        if key not in allowed:
            errors.append((f"{field_path}.{key}", f"未知字段（{kind} 只允许 {sorted(allowed)}）"))


def _req_str(
    item: Mapping[str, Any], key: str, field_path: str, errors: list[tuple[str, str]]
) -> str:
    if key not in item:
        errors.append((field_path, "缺少必填字段"))
        return ""
    value = item.get(key)
    if not isinstance(value, str):
        errors.append((field_path, f"必须是字符串，实际 {type(value).__name__}"))
        return ""
    if not value.strip():
        errors.append((field_path, "不能为空"))
        return ""
    return value.strip()


def _opt_str(
    item: Mapping[str, Any], key: str, field_path: str, errors: list[tuple[str, str]]
) -> str:
    value = item.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        errors.append((field_path, f"必须是字符串，实际 {type(value).__name__}"))
        return ""
    return value.strip()


def _str_list(
    raw: Any, field_path: str, errors: list[tuple[str, str]], *, allow_empty: bool = True
) -> tuple[str, ...]:
    if raw is None:
        raw = []
    if not isinstance(raw, (list, tuple)):
        errors.append((field_path, "必须是字符串列表"))
        return ()
    out: list[str] = []
    for i, value in enumerate(raw):
        if not isinstance(value, str) or not value.strip():
            errors.append((f"{field_path}[{i}]", f"必须是非空字符串，实际 {value!r}"))
            continue
        out.append(value.strip())
    if not out and not allow_empty:
        errors.append((field_path, "不能为空列表"))
    return tuple(out)


def _unique_ids(ids: list[str], kind: str, errors: list[tuple[str, str]]) -> None:
    seen: set[str] = set()
    for idx, value in enumerate(ids):
        if value and value in seen:
            errors.append((f"{kind}[{idx}].id", f"id 重复: {value!r}"))
        seen.add(value)


def _validate_params_schema(
    schema: Any, field_path: str, errors: list[tuple[str, str]]
) -> dict[str, Any]:
    if not isinstance(schema, Mapping):
        errors.append((field_path, "params_schema 必须是映射（JSON Schema 子集）"))
        return {}
    _unknown_keys(schema, "params_schema", field_path, errors)
    if schema.get("type") != "object":
        errors.append((f"{field_path}.type", "params_schema.type 必须是 'object'"))
    props = schema.get("properties", {})
    if not isinstance(props, Mapping):
        errors.append((f"{field_path}.properties", "properties 必须是映射"))
        props = {}
    cleaned_props: dict[str, Any] = {}
    for name, spec in props.items():
        if not isinstance(name, str) or not name.strip():
            errors.append((f"{field_path}.properties", f"参数名不合法: {name!r}"))
            continue
        if not isinstance(spec, Mapping):
            errors.append((f"{field_path}.properties.{name}", "参数定义必须是映射"))
            continue
        ptype = spec.get("type")
        if ptype not in PARAM_TYPES:
            errors.append(
                (f"{field_path}.properties.{name}.type", f"类型必须是 {list(PARAM_TYPES)} 之一")
            )
        cleaned_props[name] = dict(spec)
    required = schema.get("required", [])
    if not isinstance(required, (list, tuple)):
        errors.append((f"{field_path}.required", "required 必须是字符串列表"))
        required = []
    for r in required:
        if not isinstance(r, str) or r not in cleaned_props:
            errors.append((f"{field_path}.required", f"required 引用了不存在的参数: {r!r}"))
    return {
        "type": "object",
        "properties": cleaned_props,
        "required": [r for r in required if isinstance(r, str)],
    }


# ============================================================
# 解析 + 校验
# ============================================================


def parse_contract(data: Any) -> Contract:
    """把原始映射解析成不可变 `Contract`；任何不一致 ⇒ 收集后抛 `ContractError`。"""
    errors: list[tuple[str, str]] = []
    if not isinstance(data, Mapping):
        raise ContractError([("contract", "顶层必须是映射（YAML/JSON object）")])

    for key in data:
        if key not in TOP_LEVEL_KEYS:
            errors.append((str(key), f"未知顶层字段（允许 {sorted(TOP_LEVEL_KEYS)}）"))
    for key in TOP_LEVEL_KEYS - {"version"}:
        if key not in data:
            errors.append((str(key), "缺少顶层字段"))

    version_raw = data.get("version", 1)
    if isinstance(version_raw, bool) or not isinstance(version_raw, int) or version_raw < 1:
        errors.append(("version", f"version 必须是正整数，实际 {version_raw!r}"))
        version = 1
    else:
        version = version_raw

    # ---------- objects ----------
    objects: list[ObjectSpec] = []
    raw_objects = data.get("objects", [])
    if not isinstance(raw_objects, list):
        errors.append(("objects", "必须是列表"))
        raw_objects = []
    for i, item in enumerate(raw_objects):
        fp = f"objects[{i}]"
        if not isinstance(item, Mapping):
            errors.append((fp, "必须是映射"))
            continue
        _unknown_keys(item, "object", fp, errors)
        oid = _req_str(item, "id", f"{fp}.id", errors)
        if oid and not _ID_PATTERN.match(oid):
            errors.append((f"{fp}.id", f"id 形态不合法: {oid!r}（小写 snake_case）"))
        label = _req_str(item, "label", f"{fp}.label", errors)
        description = _opt_str(item, "description", f"{fp}.description", errors)
        identity = _str_list(item.get("identity"), f"{fp}.identity", errors, allow_empty=False)
        attrs_raw = item.get("attributes", [])
        if not isinstance(attrs_raw, list):
            errors.append((f"{fp}.attributes", "必须是列表"))
            attrs_raw = []
        attrs: list[AttributeSpec] = []
        attr_ids: list[str] = []
        for j, a in enumerate(attrs_raw):
            afp = f"{fp}.attributes[{j}]"
            if not isinstance(a, Mapping):
                errors.append((afp, "必须是映射"))
                continue
            _unknown_keys(a, "attribute", afp, errors)
            aid = _req_str(a, "id", f"{afp}.id", errors)
            atype = _req_str(a, "type", f"{afp}.type", errors)
            if atype and atype not in ATTRIBUTE_TYPES:
                errors.append((f"{afp}.type", f"类型必须是 {list(ATTRIBUTE_TYPES)} 之一"))
            asource = _req_str(a, "source", f"{afp}.source", errors)
            aunit = _opt_str(a, "unit", f"{afp}.unit", errors)
            adesc = _opt_str(a, "description", f"{afp}.description", errors)
            amapped = _opt_str(a, "mapped_by", f"{afp}.mapped_by", errors)
            attr_ids.append(aid)
            attrs.append(
                AttributeSpec(
                    id=aid,
                    type=atype,
                    unit=aunit,
                    source=asource,
                    description=adesc,
                    mapped_by=amapped,
                )
            )
        _unique_ids(attr_ids, f"{fp}.attributes", errors)
        for k in identity:
            if k not in attr_ids:
                errors.append((f"{fp}.identity", f"身份键 {k!r} 不在 attributes 中"))
        states_ref = _opt_str(item, "states_ref", f"{fp}.states_ref", errors)
        aliases = _str_list(item.get("aliases"), f"{fp}.aliases", errors)
        objects.append(
            ObjectSpec(
                id=oid,
                label=label,
                description=description,
                identity=identity,
                attributes=tuple(attrs),
                states_ref=states_ref,
                aliases=aliases,
            )
        )
    object_ids = [o.id for o in objects]
    _unique_ids(object_ids, "objects", errors)
    object_id_set = {o.id for o in objects if o.id}

    # ---------- relations ----------
    relations: list[RelationSpec] = []
    raw_relations = data.get("relations", [])
    if not isinstance(raw_relations, list):
        errors.append(("relations", "必须是列表"))
        raw_relations = []
    for i, item in enumerate(raw_relations):
        fp = f"relations[{i}]"
        if not isinstance(item, Mapping):
            errors.append((fp, "必须是映射"))
            continue
        _unknown_keys(item, "relation", fp, errors)
        rid = _req_str(item, "id", f"{fp}.id", errors)
        if rid and not _ID_PATTERN.match(rid):
            errors.append((f"{fp}.id", f"id 形态不合法: {rid!r}"))
        from_obj = _req_str(item, "from", f"{fp}.from", errors)
        to_obj = _req_str(item, "to", f"{fp}.to", errors)
        label = _opt_str(item, "label", f"{fp}.label", errors)
        source = _opt_str(item, "source", f"{fp}.source", errors)
        description = _opt_str(item, "description", f"{fp}.description", errors)
        if from_obj and from_obj not in object_id_set:
            errors.append((f"{fp}.from", f"引用了不存在的对象 {from_obj!r}"))
        if to_obj and to_obj not in object_id_set:
            errors.append((f"{fp}.to", f"引用了不存在的对象 {to_obj!r}"))
        relations.append(
            RelationSpec(
                id=rid,
                from_object=from_obj,
                to_object=to_obj,
                label=label,
                source=source,
                description=description,
            )
        )
    _unique_ids([r.id for r in relations], "relations", errors)

    # ---------- constraints ----------
    constraints: list[ConstraintSpec] = []
    raw_constraints = data.get("constraints", [])
    if not isinstance(raw_constraints, list):
        errors.append(("constraints", "必须是列表"))
        raw_constraints = []
    from app.ontology.rules import validate_condition  # 延迟导入避免循环

    for i, item in enumerate(raw_constraints):
        fp = f"constraints[{i}]"
        if not isinstance(item, Mapping):
            errors.append((fp, "必须是映射"))
            continue
        _unknown_keys(item, "constraint", fp, errors)
        cid = _req_str(item, "id", f"{fp}.id", errors)
        if cid and not _ID_PATTERN.match(cid):
            errors.append((f"{fp}.id", f"id 形态不合法: {cid!r}"))
        scope = _req_str(item, "scope", f"{fp}.scope", errors)
        when = _req_str(item, "when", f"{fp}.when", errors)
        if when:
            try:
                validate_condition(when)
            except ValueError as exc:
                errors.append((f"{fp}.when", str(exc)))
        effect_raw = item.get("effect")
        if not isinstance(effect_raw, Mapping):
            errors.append((f"{fp}.effect", "effect 必须是映射 {forbid_actions, require_actions}"))
            effect = ConstraintEffect()
        else:
            _unknown_keys(effect_raw, "effect", f"{fp}.effect", errors)
            forbid = _str_list(
                effect_raw.get("forbid_actions"), f"{fp}.effect.forbid_actions", errors
            )
            require = _str_list(
                effect_raw.get("require_actions"), f"{fp}.effect.require_actions", errors
            )
            if not forbid and not require:
                errors.append(
                    (f"{fp}.effect", "forbid_actions / require_actions 不能同时为空")
                )
            effect = ConstraintEffect(forbid_actions=forbid, require_actions=require)
        severity = _req_str(item, "severity", f"{fp}.severity", errors)
        if severity and severity not in SEVERITIES:
            errors.append((f"{fp}.severity", f"severity 必须是 {list(SEVERITIES)} 之一"))
        message = _req_str(item, "message", f"{fp}.message", errors)
        evidence = _req_str(item, "evidence", f"{fp}.evidence", errors)
        mechanism_ref = _opt_str(item, "mechanism_ref", f"{fp}.mechanism_ref", errors)
        description = _opt_str(item, "description", f"{fp}.description", errors)
        if scope and scope not in object_id_set:
            errors.append((f"{fp}.scope", f"引用了不存在的对象 {scope!r}"))
        constraints.append(
            ConstraintSpec(
                id=cid,
                scope=scope,
                when=when,
                effect=effect,
                severity=severity,
                message=message,
                evidence=evidence,
                mechanism_ref=mechanism_ref,
                description=description,
            )
        )
    _unique_ids([c.id for c in constraints], "constraints", errors)
    constraint_id_set = {c.id for c in constraints if c.id}

    # ---------- actions ----------
    actions: list[ActionSpec] = []
    raw_actions = data.get("actions", [])
    if not isinstance(raw_actions, list):
        errors.append(("actions", "必须是列表"))
        raw_actions = []
    for i, item in enumerate(raw_actions):
        fp = f"actions[{i}]"
        if not isinstance(item, Mapping):
            errors.append((fp, "必须是映射"))
            continue
        _unknown_keys(item, "action", fp, errors)
        aid = _req_str(item, "id", f"{fp}.id", errors)
        if aid and not _ID_PATTERN.match(aid):
            errors.append((f"{fp}.id", f"id 形态不合法: {aid!r}"))
        label = _req_str(item, "label", f"{fp}.label", errors)
        scope = _req_str(item, "scope", f"{fp}.scope", errors)
        if scope and scope not in object_id_set:
            errors.append((f"{fp}.scope", f"引用了不存在的对象 {scope!r}"))
        description = _opt_str(item, "description", f"{fp}.description", errors)
        params_schema = _validate_params_schema(
            item.get("params_schema"), f"{fp}.params_schema", errors
        )
        pre_raw = item.get("preconditions", [])
        if pre_raw is None:
            pre_raw = []
        if not isinstance(pre_raw, list):
            errors.append((f"{fp}.preconditions", "必须是列表（约束 id 或 {state_in: [...]}）"))
            pre_raw = []
        preconditions: list[Any] = []
        for j, pre in enumerate(pre_raw):
            pfp = f"{fp}.preconditions[{j}]"
            if isinstance(pre, str) and pre.strip():
                preconditions.append(pre.strip())
            elif isinstance(pre, Mapping):
                if set(pre.keys()) != {"state_in"}:
                    errors.append((pfp, "状态守卫只支持 {state_in: [...]} 形态"))
                    continue
                allowed_states = _str_list(
                    pre.get("state_in"), f"{pfp}.state_in", errors, allow_empty=False
                )
                preconditions.append({"state_in": list(allowed_states)})
            else:
                errors.append((pfp, "必须是约束 id 字符串或 {state_in: [...]} 映射"))
        effects_raw = item.get("effects")
        effects: dict[str, Any] = {}
        if not isinstance(effects_raw, Mapping) or not effects_raw:
            errors.append((f"{fp}.effects", "effects 必须是非空映射（如 {<object>.state: <state>}）"))
        else:
            for key, value in effects_raw.items():
                if not isinstance(key, str) or not _STATE_EFFECT_KEY.match(key):
                    errors.append((f"{fp}.effects", f"effect 键 {key!r} 形态不合法（应为 <object>.state）"))
                    continue
                if key != f"{scope}.state":
                    errors.append(
                        (f"{fp}.effects.{key}", f"effect 只能作用于动作自身 scope（{scope}.state）")
                    )
                if not isinstance(value, str) or not value.strip():
                    errors.append((f"{fp}.effects.{key}", "目标状态必须是非空字符串"))
                    continue
                effects[key] = value.strip()
        risk = _req_str(item, "risk", f"{fp}.risk", errors)
        if risk and risk not in ACTION_RISKS:
            errors.append((f"{fp}.risk", f"risk 必须是 {list(ACTION_RISKS)} 之一"))
        approval = _req_str(item, "approval", f"{fp}.approval", errors)
        if approval and approval not in APPROVALS:
            errors.append((f"{fp}.approval", f"approval 必须是 {list(APPROVALS)} 之一"))
        tool = _req_str(item, "tool", f"{fp}.tool", errors)
        if tool and not _TOOL_PATTERN.match(tool):
            errors.append((f"{fp}.tool", f"tool 必须是 server:tool 形态，实际 {tool!r}"))
        interlock_refs = _str_list(item.get("interlock_refs"), f"{fp}.interlock_refs", errors)
        actions.append(
            ActionSpec(
                id=aid,
                label=label,
                scope=scope,
                params_schema=params_schema,
                preconditions=tuple(preconditions),
                effects=effects,
                risk=risk,
                approval=approval,
                tool=tool,
                interlock_refs=interlock_refs,
                description=description,
            )
        )
    _unique_ids([a.id for a in actions], "actions", errors)
    action_id_set = {a.id for a in actions if a.id}

    # ---------- states ----------
    states: dict[str, StateMachineSpec] = {}
    raw_states = data.get("states", {})
    if not isinstance(raw_states, Mapping):
        errors.append(("states", "必须是映射（object id → 状态机）"))
        raw_states = {}
    for obj_id, sm_raw in raw_states.items():
        fp = f"states.{obj_id}"
        if not isinstance(obj_id, str) or not obj_id:
            errors.append((fp, "对象 id 必须是非空字符串"))
            continue
        if obj_id not in object_id_set:
            errors.append((fp, f"状态机引用了不存在的对象 {obj_id!r}"))
        if not isinstance(sm_raw, Mapping):
            errors.append((fp, "状态机必须是映射"))
            continue
        _unknown_keys(sm_raw, "state_machine", fp, errors)
        initial = _req_str(sm_raw, "initial", f"{fp}.initial", errors)
        state_names = _str_list(
            sm_raw.get("states"), f"{fp}.states", errors, allow_empty=False
        )
        if len(set(state_names)) != len(state_names):
            errors.append((f"{fp}.states", "状态列表存在重复"))
        if initial and initial not in state_names:
            errors.append((f"{fp}.initial", f"initial {initial!r} 不在 states 中"))
        trans_raw = sm_raw.get("transitions", [])
        if not isinstance(trans_raw, list):
            errors.append((f"{fp}.transitions", "必须是列表"))
            trans_raw = []
        transitions: list[TransitionSpec] = []
        for t_index, transition in enumerate(trans_raw):
            tfp = f"{fp}.transitions[{t_index}]"
            if not isinstance(transition, Mapping):
                errors.append((tfp, "必须是映射"))
                continue
            _unknown_keys(transition, "transition", tfp, errors)
            frm = _req_str(transition, "from", f"{tfp}.from", errors)
            to = _req_str(transition, "to", f"{tfp}.to", errors)
            if frm and frm not in state_names:
                errors.append((f"{tfp}.from", f"状态 {frm!r} 不在 states 中"))
            if to and to not in state_names:
                errors.append((f"{tfp}.to", f"状态 {to!r} 不在 states 中"))
            via = _str_list(transition.get("via"), f"{tfp}.via", errors)
            guard = _opt_str(transition, "guard", f"{tfp}.guard", errors)
            transitions.append(
                TransitionSpec(from_state=frm, to_state=to, via=via, guard=guard)
            )
        states[obj_id] = StateMachineSpec(
            id=obj_id, initial=initial, states=state_names, transitions=tuple(transitions)
        )

    # ---------- alignments ----------
    alignments: list[AlignmentSpec] = []
    raw_alignments = data.get("alignments", [])
    if not isinstance(raw_alignments, list):
        errors.append(("alignments", "必须是列表"))
        raw_alignments = []
    for i, item in enumerate(raw_alignments):
        fp = f"alignments[{i}]"
        if not isinstance(item, Mapping):
            errors.append((fp, "必须是映射"))
            continue
        _unknown_keys(item, "alignment", fp, errors)
        def _align_str(key: str) -> str:
            if key not in item:
                errors.append((f"{fp}.{key}", "缺少必填字段"))
                return ""
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append((f"{fp}.{key}", f"必须是非空字符串，实际 {value!r}"))
                return ""
            return value.strip()

        al_id = _align_str("id")
        if al_id and not _ID_PATTERN.match(al_id):
            errors.append((f"{fp}.id", f"id 形态不合法: {al_id!r}"))
        a_from = _align_str("from")
        a_to = _align_str("to")
        atype = _align_str("type")
        source = _align_str("source")
        review = _align_str("review")
        condition = _opt_str(item, "condition", f"{fp}.condition", errors)
        description = _opt_str(item, "description", f"{fp}.description", errors)
        if "confidence" not in item:
            errors.append((f"{fp}.confidence", "缺少必填字段"))
            confidence: Any = None
        else:
            confidence = item.get("confidence")
        gate = gate_errors(
            alignment_type=atype,
            confidence=confidence if confidence is not None else -1,
            review=review,
            condition=condition,
            source=source,
        )
        # confidence 缺失时 gate_errors 也会报；去重保留更具体的「缺少必填字段」
        for msg in gate:
            if confidence is None and msg.startswith("confidence"):
                continue
            errors.append((f"{fp}.{_alignment_field_for(msg)}", msg))
        alignments.append(
            AlignmentSpec(
                id=al_id,
                from_ref=a_from,
                to_ref=a_to,
                type=atype,
                condition=condition,
                confidence=float(confidence) if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) else 0.0,
                source=source,
                review=review,
                description=description,
            )
        )
    _unique_ids([a.id for a in alignments], "alignments", errors)
    alignment_id_set = {a.id for a in alignments if a.id}

    # ---------- interlocks ----------
    interlocks: list[InterlockSpec] = []
    raw_interlocks = data.get("interlocks", [])
    if not isinstance(raw_interlocks, list):
        errors.append(("interlocks", "必须是列表"))
        raw_interlocks = []
    for i, item in enumerate(raw_interlocks):
        fp = f"interlocks[{i}]"
        if not isinstance(item, Mapping):
            errors.append((fp, "必须是映射"))
            continue
        _unknown_keys(item, "interlock", fp, errors)
        iid = _req_str(item, "id", f"{fp}.id", errors)
        if iid and not _ID_PATTERN.match(iid):
            errors.append((f"{fp}.id", f"id 形态不合法: {iid!r}"))
        scope = _req_str(item, "scope", f"{fp}.scope", errors)
        when = _req_str(item, "when", f"{fp}.when", errors)
        if when and not _INTERLOCK_NUMERIC_COND.match(when):
            errors.append(
                (
                    f"{fp}.when",
                    f"联锁条件必须能被控制层数值求值器求值（变量 比较符 数值），实际 {when!r}",
                )
            )
        forbid = _str_list(
            item.get("forbid_actions"), f"{fp}.forbid_actions", errors, allow_empty=False
        )
        message = _req_str(item, "message", f"{fp}.message", errors)
        evidence = _req_str(item, "evidence", f"{fp}.evidence", errors)
        if scope and scope not in object_id_set:
            errors.append((f"{fp}.scope", f"引用了不存在的对象 {scope!r}"))
        interlocks.append(
            InterlockSpec(
                id=iid,
                scope=scope,
                when=when,
                forbid_actions=forbid,
                message=message,
                evidence=evidence,
            )
        )
    _unique_ids([i.id for i in interlocks], "interlocks", errors)
    interlock_id_set = {i.id for i in interlocks if i.id}

    # ---------- 跨节引用完整性 ----------
    for i, obj in enumerate(objects):
        fp = f"objects[{i}]"
        for j, attr in enumerate(obj.attributes):
            if attr.mapped_by and attr.mapped_by not in alignment_id_set:
                errors.append(
                    (f"{fp}.attributes[{j}].mapped_by", f"引用了不存在的对齐映射 {attr.mapped_by!r}")
                )
        if obj.states_ref and obj.states_ref not in states:
            errors.append((f"{fp}.states_ref", f"引用了不存在的状态机 {obj.states_ref!r}"))
        for alias in obj.aliases:
            if alias not in alignment_id_set:
                errors.append((f"{fp}.aliases", f"引用了不存在的对齐映射 {alias!r}"))

    for i, con in enumerate(constraints):
        fp = f"constraints[{i}]"
        for action_id in con.effect.forbid_actions:
            if action_id not in action_id_set:
                errors.append(
                    (f"{fp}.effect.forbid_actions", f"引用了不存在的动作 {action_id!r}")
                )
        for action_id in con.effect.require_actions:
            if action_id not in action_id_set:
                errors.append(
                    (f"{fp}.effect.require_actions", f"引用了不存在的动作 {action_id!r}")
                )

    for i, action in enumerate(actions):
        fp = f"actions[{i}]"
        for j, pre in enumerate(action.preconditions):
            if isinstance(pre, str):
                if pre not in constraint_id_set:
                    errors.append(
                        (f"{fp}.preconditions[{j}]", f"引用了不存在的约束 {pre!r}")
                    )
            elif isinstance(pre, Mapping):
                sm = states.get(action.scope)
                if sm is None:
                    errors.append(
                        (f"{fp}.preconditions[{j}]", "state_in 守卫要求 scope 有状态机")
                    )
                else:
                    for st in pre.get("state_in") or ():
                        if st not in sm.states:
                            errors.append(
                                (f"{fp}.preconditions[{j}]", f"状态 {st!r} 不在状态机 {action.scope} 中")
                            )
        sm = states.get(action.scope)
        for key, target in action.effects.items():
            if sm is None:
                errors.append((f"{fp}.effects", f"scope {action.scope!r} 没有状态机，无法声明状态效果"))
                continue
            if target not in sm.states:
                errors.append(
                    (f"{fp}.effects.{key}", f"目标状态 {target!r} 不在状态机 {action.scope} 中")
                )
        for j, ref in enumerate(action.interlock_refs):
            if ref not in interlock_id_set:
                errors.append((f"{fp}.interlock_refs[{j}]", f"引用了不存在的联锁 {ref!r}"))

    for i, tr in enumerate(
        [tr for sm in states.values() for tr in sm.transitions]
    ):
        for action_id in tr.via:
            if action_id not in action_id_set:
                errors.append(
                    (f"states.{tr.from_state}->{tr.to_state}.via", f"引用了不存在的动作 {action_id!r}")
                )

    for i, inter in enumerate(interlocks):
        for action_id in inter.forbid_actions:
            if action_id not in action_id_set:
                errors.append(
                    (f"interlocks[{i}].forbid_actions", f"引用了不存在的动作 {action_id!r}")
                )
    interlock_map = {i.id: i for i in interlocks}
    for i, action in enumerate(actions):
        for ref in action.interlock_refs:
            matched_interlock = interlock_map.get(ref)
            if matched_interlock is not None and action.id not in matched_interlock.forbid_actions:
                errors.append(
                    (
                        f"actions[{i}].interlock_refs",
                        f"联锁 {ref!r} 的 forbid_actions 未包含动作 {action.id!r}（引用无效）",
                    )
                )

    if errors:
        raise ContractError(errors)

    return Contract(
        version=version,
        objects=tuple(objects),
        relations=tuple(relations),
        constraints=tuple(constraints),
        actions=tuple(actions),
        states=states,
        alignments=tuple(alignments),
        interlocks=tuple(interlocks),
    )


def _alignment_field_for(message: str) -> str:
    """把闸门消息映射回字段名（供指针定位）。"""
    if message.startswith("type "):
        return "type"
    if message.startswith("review ") or "review ==" in message:
        return "review"
    if message.startswith("confidence ") or "confidence >=" in message:
        return "confidence"
    if message.startswith("source "):
        return "source"
    if "condition" in message:
        return "condition"
    return "alignment"


def parse_contract_yaml(text: str) -> Contract:
    """从 YAML 文本解析契约。"""
    try:
        import yaml

        data = yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001 - YAML 异常类型不统一
        raise ContractError([("contract", f"YAML 解析失败: {type(exc).__name__}: {exc}")]) from exc
    if not isinstance(data, Mapping):
        raise ContractError([("contract", "顶层必须是映射（YAML/JSON object）")])
    return parse_contract(data)
