"""
================================================================
本体语义查询工具（包自带 · 只读 MCP server · stdio）
================================================================
它做什么（全部只读，运行时**只读契约、不连 AO**）
------------------------------------------------
  · list_objects       列出本体对象
  · get_object         读一个对象的属性/身份键/状态机引用
  · list_relations     列出对象关系
  · list_alignments    列出对齐映射（含待复核/低置信度标记）
  · precheck_action    对动作做确定性规则预检（约束 / 前置约束 / 状态守卫 / 状态转移）

设计边界:
  · ⚠️ 自足：只依赖 stdlib + PyYAML + mcp，**不 import `app.*`**（包可整体搬走）。
  · ⚠️ 本脚本不发任何网络请求：运行期只读 `ontology.yaml`（`VRSTAFF_PACK_ROOT`），
    AO 仅用于离线初稿导入（由后端 draft_import 负责），不在这里出现。
  · 规则判定与 `app/ontology/rules.py` 同口径（有对拍测试防漂移）。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

from mcp.server.mcpserver import MCPServer

srv = MCPServer("ontology-semantic")

MAX_CHARS = 8000
_COND_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_.]*)\s*(>=|<=|==|!=|>|<)\s*(.+?)\s*$")
_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_QUOTED_RE = re.compile(r"""^(?:"([^"]*)"|'([^']*)')$""")
_MISSING = object()
_SEVERITY_PRIORITY = {"stop": 0, "block_action": 1, "warn": 2}


def _pack_root() -> Path:
    env_root = (os.environ.get("VRSTAFF_PACK_ROOT") or "").strip()
    if env_root:
        return Path(env_root)
    return Path(__file__).resolve().parents[1]


def _contract_rel(pack_root: Path) -> str:
    manifest = pack_root / "pack.yaml"
    rel = "ontology.yaml"
    if manifest.is_file():
        try:
            import yaml

            data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
            section = data.get("ontology") if isinstance(data, dict) else None
            if isinstance(section, dict) and str(section.get("contract") or "").strip():
                rel = str(section["contract"]).strip()
        except Exception:  # noqa: BLE001 - 读不到清单就用缺省契约文件名
            rel = "ontology.yaml"
    return rel


def load_contract(pack_root: Path | None = None) -> dict[str, Any]:
    """读取当前包的本体契约（失败返回空 dict，由调用方转成可读错误）。"""
    root = pack_root or _pack_root()
    path = root / _contract_rel(root)
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"契约顶层不是映射: {path}")
    return data


def _dump(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(text) > MAX_CHARS:
        return text[:MAX_CHARS] + "\n...（输出过长，已截断）"
    return text


def _err(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


# ============================================================
# 只读查询
# ============================================================


@srv.tool()
def list_objects() -> str:
    """列出本体契约里的全部对象（id / 中文名 / 身份键 / 属性数）。

    **何时用**：回答「系统里有哪些设备对象 / 测点 / 对象模型」之前先看一眼。
    **返回什么**：JSON 数组，每项含 id、label、identity、attributes。
    """
    try:
        contract = load_contract()
    except Exception as exc:  # noqa: BLE001
        return _err(f"读取本体契约失败: {exc}")
    items = []
    for obj in contract.get("objects") or []:
        if not isinstance(obj, dict):
            continue
        items.append(
            {
                "id": obj.get("id"),
                "label": obj.get("label"),
                "identity": obj.get("identity") or [],
                "attributes": [a.get("id") for a in (obj.get("attributes") or []) if isinstance(a, dict)],
            }
        )
    return _dump(items)


@srv.tool()
def get_object(object_id: str) -> str:
    """读一个本体对象的完整声明（属性 / 单位 / 来源 / mapped_by / 状态机引用）。

    **何时用**：需要确认某个对象有哪些属性、单位口径或对齐映射时。
    **出错怎么办**：返回 error 说明没有该对象 —— 如实回答，不要编造属性。
    """
    oid = (object_id or "").strip()
    if not oid:
        return _err("缺少 object_id")
    try:
        contract = load_contract()
    except Exception as exc:  # noqa: BLE001
        return _err(f"读取本体契约失败: {exc}")
    for obj in contract.get("objects") or []:
        if isinstance(obj, dict) and obj.get("id") == oid:
            return _dump(obj)
    return _err(f"对象不存在: {oid}")


@srv.tool()
def list_relations() -> str:
    """列出本体契约里的对象关系（from / to / 标签 / 来源）。

    **何时用**：确定对象之间能否沿关系跳转（设备—故障模式—规程）时。
    """
    try:
        contract = load_contract()
    except Exception as exc:  # noqa: BLE001
        return _err(f"读取本体契约失败: {exc}")
    return _dump(contract.get("relations") or [])


@srv.tool()
def list_alignments() -> str:
    """列出对齐映射（类型 / 条件 / 置信度 / 复核状态 / 标记）。

    **何时用**：读数涉及单位换算（K→℃）或设备键别名（M-*↔EQ-*）时，
    先确认该对齐是否已人工批准且置信度达标（equivalent）。
    **注意**：未复核或低置信度的映射不是等价，结果仅作参考。
    """
    try:
        contract = load_contract()
    except Exception as exc:  # noqa: BLE001
        return _err(f"读取本体契约失败: {exc}")
    items = []
    for al in contract.get("alignments") or []:
        if not isinstance(al, dict):
            continue
        confidence = float(al.get("confidence") or 0.0)
        review = str(al.get("review") or "")
        is_eq = al.get("type") == "equivalent" and confidence >= 0.95 and review == "approved"
        items.append(
            {
                "id": al.get("id"),
                "from": al.get("from"),
                "to": al.get("to"),
                "type": al.get("type"),
                "condition": al.get("condition"),
                "confidence": confidence,
                "review": review,
                "is_equivalent": is_eq,
                "pending_review": review == "pending",
                "warning": (
                    ""
                    if is_eq
                    else f"对齐映射 {al.get('id')} 不是已批准的等价映射（confidence={confidence}, review={review}），结果仅作参考"
                ),
            }
        )
    return _dump(items)


# ============================================================
# 规则预检（与 app/ontology/rules.py 同口径）
# ============================================================


def _lookup(values: Mapping[str, Any], path: str) -> Any:
    if path in values:
        return values[path]
    cur: Any = values
    for part in path.split("."):
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            return _MISSING
    return cur


def _eval_condition(expr: str, values: Mapping[str, Any]) -> tuple[bool, str]:
    """返回 `(triggered, error)`；求值失败按 fail-closed 触发。"""
    if not isinstance(expr, str):
        return True, "条件表达式不是字符串"
    m = _COND_RE.match(expr)
    if not m:
        return True, f"不支持的条件表达式 {expr!r}"
    var, op, literal_raw = m.group(1), m.group(2), m.group(3).strip()
    actual = _lookup(values, var)
    if actual is _MISSING:
        return True, f"缺少变量 {var}"
    if _QUOTED_RE.match(literal_raw):
        qm = _QUOTED_RE.match(literal_raw)
        literal = qm.group(1) if qm and qm.group(1) is not None else (qm.group(2) if qm else "")
        if op not in ("==", "!="):
            return True, f"字符串比较只支持 == / !=，实际 {op!r}"
        ok = str(actual) == literal if op == "==" else str(actual) != literal
        return ok, ""
    if _NUMBER_RE.match(literal_raw):
        try:
            left = float(actual)
        except (TypeError, ValueError):
            return True, f"变量 {var} 的值 {actual!r} 无法与数值 {literal_raw} 比较"
        right = float(literal_raw)
        if op == ">":
            return left > right, ""
        if op == ">=":
            return left >= right, ""
        if op == "<":
            return left < right, ""
        if op == "<=":
            return left <= right, ""
        if op == "==":
            return left == right, ""
        if op == "!=":
            return left != right, ""
        return True, f"不支持的比较符 {op!r}"
    # 裸词按字符串比较
    if op not in ("==", "!="):
        return True, f"字符串比较只支持 == / !=，实际 {op!r}"
    ok = str(actual) == literal_raw if op == "==" else str(actual) != literal_raw
    return ok, ""


def _validate_params(schema: Mapping[str, Any], params: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    props = schema.get("properties") or {}
    for req in schema.get("required") or []:
        if req not in params or params.get(req) in (None, ""):
            errors.append(f"缺少必填参数 {req}")
    for key, value in params.items():
        if key not in props:
            errors.append(f"未知参数 {key}")
            continue
        ptype = (props.get(key) or {}).get("type")
        if value is None:
            continue
        if ptype == "string" and not isinstance(value, str):
            errors.append(f"参数 {key} 类型应为 string")
        elif ptype == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
            errors.append(f"参数 {key} 类型应为 number")
        elif ptype == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            errors.append(f"参数 {key} 类型应为 integer")
        elif ptype == "boolean" and not isinstance(value, bool):
            errors.append(f"参数 {key} 类型应为 boolean")
    return errors


def evaluate_action(
    action_id: str,
    params: Mapping[str, Any] | None = None,
    subject_ref: str = "",
    state: Mapping[str, Any] | None = None,
    contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """确定性规则预检（纯函数；与 app/ontology/rules.check_action 同口径）。"""
    data = contract if contract is not None else load_contract()
    actions = {a.get("id"): a for a in data.get("actions") or [] if isinstance(a, dict)}
    action = actions.get(action_id)
    if action is None:
        return {"allow": False, "violated": [], "reasons": [f"unknown_action:{action_id}"], "evidence": [], "required_actions": [], "warnings": [], "triggered": []}

    reasons: list[str] = []
    evidence: list[str] = []
    violated: list[str] = []
    required: list[str] = []
    warnings: list[str] = []
    params_dict = dict(params or {})
    for err in _validate_params(action.get("params_schema") or {}, params_dict):
        reasons.append(f"invalid_params:{err}")

    values = dict(state or {})
    scope = str(action.get("scope") or "")
    triggered: list[tuple[dict[str, Any], str]] = []
    for con in data.get("constraints") or []:
        if not isinstance(con, dict) or con.get("scope") != scope:
            continue
        hit, err = _eval_condition(str(con.get("when") or ""), values)
        if hit:
            triggered.append((con, err))
    triggered.sort(
        key=lambda item: (_SEVERITY_PRIORITY.get(str(item[0].get("severity") or ""), 99), str(item[0].get("id") or ""))
    )
    preconditions = list(action.get("preconditions") or [])
    precondition_ids = {p for p in preconditions if isinstance(p, str)}
    for con, err in triggered:
        cid = str(con.get("id") or "")
        effect = con.get("effect") or {}
        forbidden = list(effect.get("forbid_actions") or [])
        is_forbidden = action_id in forbidden
        is_precondition = cid in precondition_ids
        message = str(con.get("message") or "")
        if err:
            message = f"{message}（条件无法求值: {err}）"
        if is_forbidden or is_precondition:
            if cid not in violated:
                violated.append(cid)
            reasons.append(f"constraint:{cid}:{message}")
            ev = str(con.get("evidence") or "")
            if ev and ev not in evidence:
                evidence.append(ev)
        for req_action in effect.get("require_actions") or []:
            if req_action not in required:
                required.append(req_action)
        if con.get("severity") == "warn" and not is_forbidden and not is_precondition:
            warnings.append(f"{cid}:{message}")

    current_state = values.get("state")
    for pre in preconditions:
        if isinstance(pre, Mapping) and "state_in" in pre:
            allowed = list(pre.get("state_in") or [])
            if current_state not in allowed:
                reasons.append(
                    f"state_guard:{scope}.state 必须在 {allowed} 中，实际 {current_state!r}"
                )

    effects = action.get("effects") or {}
    effect_key = f"{scope}.state"
    sm = (data.get("states") or {}).get(scope)
    if isinstance(sm, dict) and effect_key in effects:
        target = effects[effect_key]
        if current_state is None:
            if target != sm.get("initial"):
                reasons.append(f"missing_state:缺少当前状态，无法验证 {scope} 转移到 {target!r}")
        else:
            legal = False
            for tr in sm.get("transitions") or []:
                if not isinstance(tr, dict):
                    continue
                if tr.get("from") != current_state or tr.get("to") != target:
                    continue
                if action_id in (tr.get("via") or []):
                    legal = True
                    break
            if not legal:
                reasons.append(
                    f"illegal_transition:{scope}:{current_state}->{target}（via {action_id}）"
                )

    return {
        "allow": not reasons,
        "violated": violated,
        "reasons": reasons,
        "evidence": evidence,
        "required_actions": required,
        "warnings": warnings,
        "triggered": [str(c.get("id")) for c, _ in triggered],
        "subject_ref": subject_ref,
    }


@srv.tool()
def precheck_action(
    action_id: str,
    params_json: str = "",
    state_json: str = "",
    subject_ref: str = "",
) -> str:
    """对动作做确定性规则预检（**只判定、不执行**）。

    **何时用**：在建议或提交停机/升负荷/复位报警等写操作前，先核对是否违反约束。
    **怎么用**：`params_json` 传动作参数 JSON（如 {"asset_no": "EQ-0001"}）；
    `state_json` 传当前状态与观测值 JSON（如 {"state": "running", "temperature_c": 190}）。
    **返回什么**：JSON，含 allow、violated（约束 id）、reasons、evidence、required_actions。
    **出错怎么办**：JSON 解析失败会返回 error —— 修正入参后重试，不要忽略预检结论。
    """
    try:
        params = json.loads(params_json) if (params_json or "").strip() else {}
        state = json.loads(state_json) if (state_json or "").strip() else {}
    except ValueError as exc:
        return _err(f"JSON 参数解析失败: {exc}")
    if not isinstance(params, dict) or not isinstance(state, dict):
        return _err("params_json / state_json 必须是 JSON 对象")
    try:
        result = evaluate_action(action_id, params, subject_ref, state)
    except Exception as exc:  # noqa: BLE001
        return _err(f"规则预检失败: {exc}")
    return _dump(result)


if __name__ == "__main__":
    srv.run()
