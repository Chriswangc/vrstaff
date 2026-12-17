"""
================================================================
机理规则求值工具（包自带 · 只读 MCP server · stdio）
================================================================
它做什么（全部只读、确定性求值、不调 LLM）
------------------------------------------
  · list_mechanisms   列出机制（阈值 / 公式）与故障树
  · mechanism_eval    按机制 id 求值（阈值比较 / 受控表达式公式）
  · fault_tree_query  按症状 / 关键词匹配故障树（原因 / 必证证据 / 建议动作）

设计边界:
  · ⚠️ 自足：只依赖 stdlib + PyYAML + mcp，**不 import `app.*`**（包可整体搬走）。
  · ⚠️ 受控表达式（不是 Python eval）：AST 白名单 + 函数白名单；
    属性访问 / lambda / 推导式 / 未知函数一律拒绝。`^` 表示幂。
  · ⚠️ 不发任何网络请求：运行期只读 `mechanism.yaml`（`VRSTAFF_PACK_ROOT`）。
  · 语义与 `app/knowledge/mechanism.py` 同口径（有对拍测试防漂移）。
"""

from __future__ import annotations

import ast
import json
import math
import os
from pathlib import Path
from typing import Any, Mapping

from mcp.server.mcpserver import MCPServer

srv = MCPServer("mechanism-rules")

MAX_CHARS = 8000
MAX_EXPR_LEN = 200
MAX_EXPR_NODES = 80
_OPS = {">", ">=", "<", "<=", "==", "!="}
_SAFE_FUNCS = {"sqrt", "mean", "max", "min", "abs", "sum", "len", "round"}


def _pack_root() -> Path:
    env_root = (os.environ.get("VRSTAFF_PACK_ROOT") or "").strip()
    if env_root:
        return Path(env_root)
    return Path(__file__).resolve().parents[1]


def _mechanism_rel(pack_root: Path) -> str:
    manifest = pack_root / "pack.yaml"
    rel = "mechanism.yaml"
    if manifest.is_file():
        try:
            import yaml

            data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
            section = (data.get("knowledge") or {}) if isinstance(data, dict) else {}
            if isinstance(section, dict) and str(section.get("mechanism") or "").strip():
                rel = str(section["mechanism"]).strip()
        except Exception:  # noqa: BLE001 - 读不到清单就用缺省文件名
            rel = "mechanism.yaml"
    return rel


def load_mechanism(pack_root: Path | None = None) -> dict[str, Any]:
    """读取当前包的机理规则文件（顶层非法 ⇒ 抛 ValueError）。"""
    root = pack_root or _pack_root()
    path = root / _mechanism_rel(root)
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"机理规则顶层不是映射: {path}")
    return data


def _dump(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(text) > MAX_CHARS:
        return text[:MAX_CHARS] + "\n...（输出过长，已截断）"
    return text


def _err(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


# ============================================================
# 受控表达式（与 app/knowledge/mechanism.py 同口径的最小实现）
# ============================================================


class _EvalError(ValueError):
    pass


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_seq(v: Any) -> bool:
    return isinstance(v, (list, tuple))


def _num(v: Any) -> float:
    if not _is_num(v):
        raise _EvalError(f"必须是数字，实际 {type(v).__name__}")
    out = float(v)
    if not math.isfinite(out):
        raise _EvalError(f"不是有限数: {v!r}")
    return out


def _const_int(node: ast.AST) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return int(node.value)
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, int)
        and not isinstance(node.operand.value, bool)
    ):
        return -int(node.operand.value)
    return None


class _Validator:
    def __init__(self, names: Mapping[str, str]):
        self.names = dict(names)
        self.nodes = 0
        self.error = ""

    def validate(self, tree: ast.AST) -> bool:
        try:
            self._visit(tree)
        except _EvalError as exc:
            self.error = str(exc)
            return False
        return not self.error

    def _visit(self, node: ast.AST) -> None:
        self.nodes += 1
        if self.nodes > MAX_EXPR_NODES:
            raise _EvalError(f"表达式节点数超过上限 {MAX_EXPR_NODES}")
        if isinstance(node, ast.Expression):
            self._visit(node.body)
        elif isinstance(node, ast.Constant):
            if not _is_num(node.value):
                raise _EvalError("只允许数字常量")
        elif isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load) or node.id not in self.names:
                raise _EvalError(f"未知变量 {node.id!r}")
        elif isinstance(node, ast.BinOp):
            if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.BitXor)):
                raise _EvalError(f"不支持的运算符 {type(node.op).__name__}")
            self._visit(node.left)
            self._visit(node.right)
        elif isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.UAdd, ast.USub)):
                raise _EvalError(f"不支持的一元运算符 {type(node.op).__name__}")
            self._visit(node.operand)
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
                raise _EvalError("只允许调用白名单函数")
            if node.keywords:
                raise _EvalError("不支持关键字参数")
            argc, fname = len(node.args), node.func.id
            if fname in {"sqrt", "mean", "abs", "sum", "len"} and argc != 1:
                raise _EvalError(f"{fname} 需要 1 个参数")
            if fname in {"max", "min"} and argc < 1:
                raise _EvalError(f"{fname} 至少需要 1 个参数")
            if fname == "round" and argc not in (1, 2):
                raise _EvalError("round 需要 1 或 2 个参数")
            for arg in node.args:
                if isinstance(arg, ast.Starred):
                    raise _EvalError("不支持星号展开")
                self._visit(arg)
        elif isinstance(node, ast.Subscript):
            if (
                isinstance(node.value, ast.Name)
                and self.names.get(node.value.id) == "series"
                and isinstance(node.ctx, ast.Load)
                and _const_int(node.slice) is not None
            ):
                return
            raise _EvalError("下标只能用于声明的 series 变量（整数常量）")
        elif isinstance(node, (ast.List, ast.Tuple)):
            for elt in node.elts:
                if isinstance(elt, ast.Starred):
                    raise _EvalError("不支持星号展开")
                self._visit(elt)
        else:
            raise _EvalError(f"不支持的语法 {type(node).__name__}")


def _apply_scalar(op: ast.AST, a: float, b: float) -> float:
    try:
        if isinstance(op, ast.Add):
            out = a + b
        elif isinstance(op, ast.Sub):
            out = a - b
        elif isinstance(op, ast.Mult):
            out = a * b
        elif isinstance(op, ast.Div):
            if b == 0:
                raise _EvalError("除零")
            out = a / b
        elif isinstance(op, ast.FloorDiv):
            if b == 0:
                raise _EvalError("除零")
            out = a // b
        elif isinstance(op, ast.Mod):
            if b == 0:
                raise _EvalError("除零")
            out = a % b
        else:
            if a < 0 and not float(b).is_integer():
                raise _EvalError("负数非整数次幂不是实数")
            out = a**b
    except _EvalError:
        raise
    except (ZeroDivisionError, OverflowError, ValueError) as exc:
        raise _EvalError(f"运算失败: {exc}") from exc
    if isinstance(out, complex):
        raise _EvalError("复数结果不在允许范围内")
    return _num(out)


def _broadcast2(op: ast.AST, a: Any, b: Any) -> Any:
    a_seq, b_seq = _is_seq(a), _is_seq(b)
    if not a_seq and not b_seq:
        return _apply_scalar(op, _num(a), _num(b))
    if a_seq and b_seq:
        if len(a) != len(b):
            raise _EvalError("序列长度不一致")
        return [_apply_scalar(op, _num(x), _num(y)) for x, y in zip(a, b)]
    if a_seq:
        bb = _num(b)
        return [_apply_scalar(op, _num(x), bb) for x in a]
    aa = _num(a)
    return [_apply_scalar(op, aa, _num(y)) for y in b]


def _elementwise(func: Any, value: Any) -> Any:
    if _is_seq(value):
        return [func(_num(x)) for x in value]
    return func(_num(value))


def _call(name: str, args: list[Any]) -> Any:
    def _sqrt(x: float) -> float:
        if x < 0:
            raise _EvalError(f"sqrt 的定义域要求非负数，实际 {x}")
        return math.sqrt(x)

    if name == "sqrt":
        return _elementwise(_sqrt, args[0])
    if name == "abs":
        return _elementwise(abs, args[0])
    if name == "sum":
        if _is_seq(args[0]):
            if not args[0]:
                raise _EvalError("sum 的序列不能为空")
            return _num(sum(_num(x) for x in args[0]))
        return _num(args[0])
    if name == "len":
        if not _is_seq(args[0]):
            raise _EvalError("len 只能用于 series")
        return float(len(args[0]))
    if name == "mean":
        if _is_seq(args[0]):
            if not args[0]:
                raise _EvalError("mean 的序列不能为空")
            vals = [_num(x) for x in args[0]]
            return _num(sum(vals) / len(vals))
        return _num(args[0])
    if name in {"max", "min"}:
        fn = max if name == "max" else min
        if len(args) == 1:
            if _is_seq(args[0]):
                if not args[0]:
                    raise _EvalError(f"{name} 的序列不能为空")
                return _num(fn(_num(x) for x in args[0]))
            return _num(args[0])
        if all(_is_seq(a) for a in args):
            if len({len(a) for a in args}) != 1:
                raise _EvalError(f"{name} 的序列长度不一致")
            return [_num(fn(_num(x) for x in group)) for group in zip(*args)]
        if any(_is_seq(a) for a in args):
            raise _EvalError(f"{name} 的序列与标量不能混合多参数")
        return _num(fn(_num(a) for a in args))
    if name == "round":
        ndigits = 0
        if len(args) == 2:
            if not _is_num(args[1]) or not float(args[1]).is_integer():
                raise _EvalError("round 的位数必须是整数")
            ndigits = int(args[1])
        return _elementwise(lambda x: float(round(x, ndigits)), args[0])
    raise _EvalError(f"未知函数 {name!r}")


def _eval_node(node: ast.AST, env: Mapping[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        return _num(node.value)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise _EvalError(f"变量 {node.id!r} 未绑定")
        return env[node.id]
    if isinstance(node, ast.BinOp):
        return _broadcast2(node.op, _eval_node(node.left, env), _eval_node(node.right, env))
    if isinstance(node, ast.UnaryOp):
        value = _eval_node(node.operand, env)
        minus = isinstance(node.op, ast.USub)
        if _is_seq(value):
            return [_num(x) * (-1 if minus else 1) for x in value]
        v = _num(value)
        return -v if minus else v
    if isinstance(node, ast.Call):
        return _call(node.func.id, [_eval_node(a, env) for a in node.args])
    if isinstance(node, ast.Subscript):
        seq = env[node.value.id]
        idx = int(_const_int(node.slice) or 0)
        if not _is_seq(seq):
            raise _EvalError("下标只能用于 series 变量")
        if idx >= len(seq) or idx < -len(seq):
            raise _EvalError(f"下标越界: {idx}")
        return _num(seq[idx])
    if isinstance(node, (ast.List, ast.Tuple)):
        vals = [_eval_node(e, env) for e in node.elts]
        if any(_is_seq(v) for v in vals):
            raise _EvalError("列表字面量里不允许嵌套序列")
        return vals
    raise _EvalError(f"不支持的语法 {type(node).__name__}")


def eval_expression(expr: str, env: Mapping[str, Any], names: Mapping[str, str]) -> float:
    if not isinstance(expr, str) or not expr.strip():
        raise _EvalError("表达式为空")
    if len(expr) > MAX_EXPR_LEN:
        raise _EvalError("表达式过长")
    try:
        tree = ast.parse(expr, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise _EvalError(f"表达式无法解析: {exc}") from exc
    v = _Validator(names)
    if not v.validate(tree):
        raise _EvalError(v.error or "非法表达式")
    result = _eval_node(tree, env)
    if _is_seq(result):
        raise _EvalError("公式结果必须是标量")
    return _num(result)


# ============================================================
# 求值
# ============================================================


def _resolve_input(path: str, values: Mapping[str, Any]) -> Any:
    if path in values:
        return values[path]
    cur: Any = values
    parts = path.split(".")
    for part in parts:
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            cur = None
            break
    if cur is not None:
        return cur
    tail = parts[-1]
    if tail != path and tail in values:
        return values[tail]
    return None


def _compare(actual: float, op: str, threshold: float) -> bool:
    return {
        ">": actual > threshold,
        ">=": actual >= threshold,
        "<": actual < threshold,
        "<=": actual <= threshold,
        "==": actual == threshold,
        "!=": actual != threshold,
    }[op]


def evaluate_one(data: dict[str, Any], mechanism_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
    mechs = {m.get("id"): m for m in (data.get("mechanisms") or []) if isinstance(m, dict)}
    mech = mechs.get(mechanism_id)
    if mech is None:
        raise KeyError(f"未知机制 id: {mechanism_id!r}")
    kind = mech.get("kind")
    if kind == "threshold":
        raw = _resolve_input(str(mech.get("input") or ""), values)
        if raw is None:
            raise KeyError(f"机制 {mechanism_id} 缺少输入 {mech.get('input')!r}")
        if not _is_num(raw):
            raise _EvalError(f"输入 {mech.get('input')!r} 必须是数字")
        actual = _num(raw)
        op = str(mech.get("op") or "")
        if op not in _OPS:
            raise _EvalError(f"未知比较符 {op!r}")
        thr = _num(mech.get("value"))
        return {
            "mechanism_id": mechanism_id,
            "kind": "threshold",
            "triggered": _compare(actual, op, thr),
            "value": actual,
            "op": op,
            "threshold": thr,
            "unit": str(mech.get("unit") or ""),
            "severity": str(mech.get("severity") or "warn"),
            "message": str(mech.get("message") or ""),
            "evidence": str(mech.get("evidence") or ""),
        }
    if kind == "formula":
        env: dict[str, Any] = {}
        names: dict[str, str] = {}
        for spec in mech.get("inputs") or []:
            if not isinstance(spec, dict):
                continue
            name = str(spec.get("name") or "")
            itype = str(spec.get("type") or "scalar")
            names[name] = itype
            if name not in values:
                raise KeyError(f"机制 {mechanism_id} 缺少输入 {name!r}")
            raw = values[name]
            if itype == "series":
                if not _is_seq(raw):
                    raise _EvalError(f"输入 {name!r} 必须是数字序列")
                seq = list(raw)
                if not seq:
                    raise KeyError(f"机制 {mechanism_id} 缺少输入 {name!r}(空序列)")
                env[name] = [_num(x) for x in seq]
            else:
                if _is_seq(raw) or not _is_num(raw):
                    raise _EvalError(f"输入 {name!r} 必须是数字")
                env[name] = _num(raw)
        value = eval_expression(str(mech.get("expr") or ""), env, names)
        outputs = mech.get("outputs") or {}
        out_name, out_unit = (next(iter(outputs.items())) if isinstance(outputs, dict) and outputs else ("", ""))
        hits = []
        for t in mech.get("thresholds") or []:
            if not isinstance(t, dict):
                continue
            op = str(t.get("op") or "")
            thr = _num(t.get("value"))
            hits.append(
                {
                    "op": op,
                    "threshold": thr,
                    "triggered": _compare(value, op, thr),
                    "severity": str(t.get("severity") or "warn"),
                    "message": str(t.get("message") or ""),
                    "evidence": str(t.get("evidence") or ""),
                    "mechanism_ref": str(t.get("mechanism_ref") or ""),
                }
            )
        return {
            "mechanism_id": mechanism_id,
            "kind": "formula",
            "output": str(out_name),
            "value": value,
            "unit": str(out_unit),
            "triggered": any(h["triggered"] for h in hits),
            "thresholds": hits,
            "evidence": str(mech.get("evidence") or ""),
        }
    raise _EvalError(f"未知机制类型 {kind!r}")


def match_trees(data: dict[str, Any], query: str) -> list[dict[str, Any]]:
    text = (query or "").strip().lower()
    if not text:
        return []
    matches: list[tuple[int, str, dict[str, Any]]] = []
    for tree in data.get("fault_trees") or []:
        if not isinstance(tree, dict):
            continue
        hits: list[str] = []
        for kw in tree.get("keywords") or []:
            k = str(kw).strip().lower()
            if k and k in text and str(kw) not in hits:
                hits.append(str(kw))
        symptom = str(tree.get("symptom") or "")
        if symptom and symptom.lower() in text and symptom not in hits:
            hits.append(symptom)
        tid = str(tree.get("id") or "")
        if tid and tid.lower() in text and tid not in hits:
            hits.append(tid)
        for ref in tree.get("related_mechanisms") or []:
            r = str(ref)
            if r and r.lower() in text and r not in hits:
                hits.append(r)
        if not hits:
            continue
        matches.append(
            (
                -len(hits),
                tid,
                {
                    "id": tid,
                    "label": str(tree.get("label") or ""),
                    "symptom": symptom,
                    "causes": [
                        {
                            "name": str(c.get("name") or ""),
                            "description": str(c.get("description") or ""),
                            "evidence": str(c.get("evidence") or ""),
                        }
                        for c in (tree.get("causes") or [])
                        if isinstance(c, dict)
                    ],
                    "evidence_required": list(tree.get("evidence_required") or []),
                    "actions": list(tree.get("actions") or []),
                    "related_mechanisms": list(tree.get("related_mechanisms") or []),
                    "matched_keywords": hits,
                },
            )
        )
    matches.sort(key=lambda item: (item[0], item[1]))
    return [m[2] for m in matches]


# ============================================================
# MCP 工具
# ============================================================


@srv.tool()
def list_mechanisms() -> str:
    """列出机理规则里的全部机制（阈值/公式）与故障树。

    **何时用**：需要知道有哪些机制 id（用于 mechanism_eval）或故障树时。
    **返回什么**：JSON，含 mechanisms（id/kind/输入输出/阈值/证据）与 fault_trees（id/症状/动作）。
    """
    try:
        data = load_mechanism()
    except Exception as exc:  # noqa: BLE001
        return _err(f"读取机理规则失败: {exc}")
    return _dump(
        {
            "mechanisms": [
                {k: m.get(k) for k in ("id", "label", "kind", "input", "op", "value", "unit", "expr", "thresholds", "evidence")}
                for m in (data.get("mechanisms") or [])
                if isinstance(m, dict)
            ],
            "fault_trees": [
                {k: t.get(k) for k in ("id", "label", "symptom", "evidence_required", "actions")}
                for t in (data.get("fault_trees") or [])
                if isinstance(t, dict)
            ],
        }
    )


@srv.tool()
def mechanism_eval(mechanism_id: str, values_json: str = "") -> str:
    """按机制 id 做确定性求值（阈值比较 / 受控表达式公式），**只判定、不执行**。

    **何时用**：判断读数是否越限、或由采样序列计算 RMS / 温升等指标前。
    **怎么用**：`values_json` 传观测值 JSON（阈值类如 {"temperature_c": 191.85}；
    公式类按 inputs 的 name 传，如 {"x": [7.0, 8.4]}）。
    **返回什么**：JSON，阈值类含 triggered/value/threshold/evidence；公式类含 value 与逐阈值触发结果。
    **出错怎么办**：返回 error（缺输入 / 类型不对 / 非法表达式）—— 不要当作"未触发"。
    """
    try:
        values = json.loads(values_json) if (values_json or "").strip() else {}
    except ValueError as exc:
        return _err(f"values_json 解析失败: {exc}")
    if not isinstance(values, dict):
        return _err("values_json 必须是 JSON 对象")
    try:
        data = load_mechanism()
        result = evaluate_one(data, mechanism_id, values)
    except Exception as exc:  # noqa: BLE001
        return _err(f"机制求值失败: {type(exc).__name__}: {exc}")
    return _dump(result)


@srv.tool()
def fault_tree_query(query: str) -> str:
    """按症状描述 / 关键词匹配故障树（返回可能原因、必证证据与建议动作）。

    **何时用**：给出故障现象后，查该症状对应的故障树候选与需要引用的证据。
    **怎么用**：`query` 传现场症状或报警描述（原话即可）。
    **返回什么**：JSON 数组，按命中关键词数排序；无命中返回 []。
    """
    try:
        data = load_mechanism()
        result = match_trees(data, query)
    except Exception as exc:  # noqa: BLE001
        return _err(f"故障树查询失败: {exc}")
    return _dump(result)


if __name__ == "__main__":
    srv.run()
