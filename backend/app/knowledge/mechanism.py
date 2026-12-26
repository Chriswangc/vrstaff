"""
================================================================
模块名: app/knowledge/mechanism.py
作用: L3 机理规则（mechanism.yaml）的**纯函数**解析 / 求值器（阈值 · 公式 · 故障树）
级别: L3 · 知识层
对应 SPEC: 工业垂类四层架构重构计划 §2.5 / S3
设计思路:
  1. ⭐ 确定性知识资产：阈值判定与公式求值由本模块给出，**不调 LLM**；
     大模型只负责解释与编排，答案必须引用规则/证据编号。
  2. ⭐ 受控表达式（不是 Python eval）：对 `expr` 做 AST 白名单校验 ——
     只允许 + - * / // % ** ^、括号、白名单函数
     （sqrt / mean / max / min / abs / sum / len / round）、变量与序列下标；
     属性访问、lambda、推导式、未知函数、字符串常量一律拒绝。
     `^` 在本受控表达式里表示**幂**（与 Python 的按位异或无关）。
  3. ⭐ 求值/解析函数零 I/O、零 `app.*` 依赖：除 stdlib 与 `yaml`（解析）外不 import
     任何应用模块，也不发网络请求；文件读取只发生在 `load_mechanism_file` 这一处
     （显式边界，调用方负责把路径传进来）。四层依赖守卫允许它作为 L3 叶子，
     随包 MCP server 也能直接复用同一套语义。
  4. ⚠️ 缺失输入 / 类型不对 ⇒ 显式报错（不静默当作 0 或 False）：
     「算不出来」与「结果为假」在安全生产场景里是两件事。
  5. 解析期字段级校验（未知字段 / 引用完整性 / 重复 id / 非法表达式）⇒ 拒绝加载，
     不降级（与 ontology.contract 同口径）。
抽象映射:
  mechanism.yaml::thresholds  ≈  规则引擎里的阈值判定（确定性真值）
  mechanism.yaml::formula     ≈  受控 AST 求值（禁止任意代码执行）
  mechanism.yaml::fault_trees ≈  症状 → 可能原因 / 必证证据 / 建议动作 的匹配表
运行方式:
  from app.knowledge import mechanism
  doc = mechanism.load_mechanism_file("packs/equipment_ops/mechanism.yaml")
  mechanism.evaluate_mechanism(doc, "temp_high", {"temperature_c": 191.85})
  mechanism.match_fault_trees(doc, "轴承温度升高")
================================================================
"""

from __future__ import annotations

import ast
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

#: 机制文档版本（当前仅 1）
SUPPORTED_VERSION = 1

#: 阈值比较符
OPS: frozenset[str] = frozenset({">", ">=", "<", "<=", "==", "!="})

#: 严重级别（与 ontology.yaml 的约束 severity 同口径）
SEVERITIES: frozenset[str] = frozenset({"stop", "block_action", "warn", "info"})

#: 受控表达式白名单函数
SAFE_FUNCTIONS: frozenset[str] = frozenset(
    {"sqrt", "mean", "max", "min", "abs", "sum", "len", "round"}
)

#: 表达式长度与节点数上限（防病态输入）
MAX_EXPR_LEN = 200
MAX_EXPR_NODES = 80

_TOP_KEYS = frozenset({"version", "mechanisms", "fault_trees"})
_THRESHOLD_KEYS = frozenset(
    {"id", "label", "kind", "description", "severity", "input", "op", "value", "unit", "message", "evidence"}
)
_FORMULA_KEYS = frozenset(
    {"id", "label", "kind", "description", "inputs", "expr", "outputs", "thresholds", "evidence"}
)
_INPUT_KEYS = frozenset({"name", "type", "unit", "description"})
_FORMULA_THRESHOLD_KEYS = frozenset(
    {"op", "value", "severity", "message", "evidence", "mechanism_ref"}
)
_TREE_KEYS = frozenset(
    {"id", "label", "symptom", "description", "keywords", "causes", "evidence_required", "actions", "related_mechanisms"}
)
_CAUSE_KEYS = frozenset({"name", "description", "evidence"})

_ALLOWED_BINOPS = (
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.BitXor,  # 受控语义 = 幂（见模块说明 2）
)


# ============================================================
# 错误
# ============================================================


class MechanismError(ValueError):
    """mechanism.yaml 字段级校验失败（errors = [(字段路径, 说明)]）。"""

    def __init__(self, errors: list[tuple[str, str]] | tuple[tuple[str, str], ...]):
        self.errors: list[tuple[str, str]] = list(errors)
        super().__init__("; ".join(f"{p}: {m}" for p, m in self.errors))

    @property
    def field_errors(self) -> list[dict[str, str]]:
        return [{"field": p, "message": m} for p, m in self.errors]


class ExpressionError(ValueError):
    """受控表达式非法 / 求值失败（类型、除零、定义域、结果非有限数等）。"""


class MissingInputError(KeyError):
    """机制要求的输入缺失（或值为空）—— 必须显式暴露，不当作 0。"""

    def __init__(self, mechanism_id: str, input_name: str):
        self.mechanism_id = mechanism_id
        self.input_name = input_name
        super().__init__(f"机制 {mechanism_id} 缺少输入 {input_name!r}")


class InputTypeError(ValueError):
    """输入类型不符合声明（如 series 传了标量、传了字符串/布尔）。"""


class UnknownMechanismError(KeyError):
    """引用了不存在的机制 id。"""


class UnknownFaultTreeError(KeyError):
    """引用了不存在的故障树 id。"""


# ============================================================
# 模型（frozen）
# ============================================================


@dataclass(frozen=True)
class InputSpec:
    name: str
    type: str = "scalar"  # "series" | "scalar"
    unit: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "type": self.type, "unit": self.unit, "description": self.description}


@dataclass(frozen=True)
class FormulaThreshold:
    op: str
    value: float
    severity: str = "warn"
    message: str = ""
    evidence: str = ""
    mechanism_ref: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "value": self.value,
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
            "mechanism_ref": self.mechanism_ref,
        }


@dataclass(frozen=True)
class ThresholdMechanism:
    id: str
    label: str = ""
    input: str = ""
    op: str = ""
    value: float = 0.0
    unit: str = ""
    severity: str = "warn"
    message: str = ""
    evidence: str = ""
    description: str = ""
    kind: str = "threshold"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind,
            "description": self.description,
            "input": self.input,
            "op": self.op,
            "value": self.value,
            "unit": self.unit,
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class FormulaMechanism:
    id: str
    inputs: tuple[InputSpec, ...] = ()
    expr: str = ""
    output_name: str = ""
    output_unit: str = ""
    thresholds: tuple[FormulaThreshold, ...] = ()
    label: str = ""
    evidence: str = ""
    description: str = ""
    kind: str = "formula"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind,
            "description": self.description,
            "inputs": [i.to_dict() for i in self.inputs],
            "expr": self.expr,
            "outputs": {self.output_name: self.output_unit},
            "thresholds": [t.to_dict() for t in self.thresholds],
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class FaultCause:
    name: str
    description: str = ""
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "evidence": self.evidence}


@dataclass(frozen=True)
class FaultTree:
    id: str
    label: str = ""
    symptom: str = ""
    keywords: tuple[str, ...] = ()
    causes: tuple[FaultCause, ...] = ()
    evidence_required: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    related_mechanisms: tuple[str, ...] = ()
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "symptom": self.symptom,
            "description": self.description,
            "keywords": list(self.keywords),
            "causes": [c.to_dict() for c in self.causes],
            "evidence_required": list(self.evidence_required),
            "actions": list(self.actions),
            "related_mechanisms": list(self.related_mechanisms),
        }


@dataclass(frozen=True)
class MechanismDoc:
    version: int = SUPPORTED_VERSION
    mechanisms: tuple[ThresholdMechanism | FormulaMechanism, ...] = ()
    fault_trees: tuple[FaultTree, ...] = ()

    @property
    def mechanism_map(self) -> dict[str, ThresholdMechanism | FormulaMechanism]:
        return {m.id: m for m in self.mechanisms}

    @property
    def fault_tree_map(self) -> dict[str, FaultTree]:
        return {t.id: t for t in self.fault_trees}

    def mechanism(self, mechanism_id: str) -> ThresholdMechanism | FormulaMechanism | None:
        return self.mechanism_map.get(mechanism_id)

    def fault_tree(self, tree_id: str) -> FaultTree | None:
        return self.fault_tree_map.get(tree_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "mechanisms": [m.to_dict() for m in self.mechanisms],
            "fault_trees": [t.to_dict() for t in self.fault_trees],
        }


# ============================================================
# 受控表达式（AST 白名单）
# ============================================================


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_seq(value: Any) -> bool:
    return isinstance(value, (list, tuple))


def _num(value: Any, *, what: str = "数值") -> float:
    if not _is_number(value):
        raise ExpressionError(f"{what}必须是数字，实际 {type(value).__name__}")
    out = float(value)
    if not math.isfinite(out):
        raise ExpressionError(f"{what}不是有限数: {value!r}")
    return out


def _const_int(node: ast.AST) -> int | None:
    """识别整数常量节点（含 `-1` 这类 UnaryOp(USub, Constant)）。"""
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


class _ExprValidator:
    """受控表达式 AST 白名单校验（同时用于解析期与求值前）。"""

    def __init__(self, names: Mapping[str, str]):
        """`names`: 变量名 → 类型（"series" | "scalar"）。"""
        self.names = dict(names)
        self.errors: list[tuple[str, str]] = []
        self.nodes = 0

    def _err(self, node: ast.AST, msg: str) -> None:
        col = getattr(node, "col_offset", 0)
        self.errors.append((f"expr@{col}", msg))

    def validate(self, tree: ast.AST) -> bool:
        self.nodes = 0
        self._visit(tree)
        return not self.errors

    def _visit(self, node: ast.AST) -> None:
        self.nodes += 1
        if self.nodes > MAX_EXPR_NODES:
            self._err(node, f"表达式节点数超过上限 {MAX_EXPR_NODES}")
            return
        if isinstance(node, ast.Expression):
            self._visit(node.body)
            return
        if isinstance(node, ast.Constant):
            if not _is_number(node.value):
                self._err(node, f"只允许数字常量，实际 {type(node.value).__name__}")
            return
        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                self._err(node, "变量只能读取")
                return
            if node.id not in self.names:
                self._err(node, f"未知变量 {node.id!r}")
                return
            return
        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, _ALLOWED_BINOPS):
                self._err(node, f"不支持的运算符 {type(node.op).__name__}")
            self._visit(node.left)
            self._visit(node.right)
            return
        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.UAdd, ast.USub)):
                self._err(node, f"不支持的一元运算符 {type(node.op).__name__}")
            self._visit(node.operand)
            return
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCTIONS:
                self._err(node, "只允许调用白名单函数: " + ", ".join(sorted(SAFE_FUNCTIONS)))
                return
            if node.keywords:
                self._err(node, "函数调用不支持关键字参数")
            fname = node.func.id
            argc = len(node.args)
            if fname in {"sqrt", "mean", "abs", "sum", "len"} and argc != 1:
                self._err(node, f"{fname} 需要 1 个参数，实际 {argc}")
            if fname in {"max", "min"} and argc < 1:
                self._err(node, f"{fname} 至少需要 1 个参数")
            if fname == "round" and argc not in (1, 2):
                self._err(node, f"round 需要 1 或 2 个参数，实际 {argc}")
            for arg in node.args:
                if isinstance(arg, ast.Starred):
                    self._err(arg, "不支持星号展开")
                    continue
                self._visit(arg)
            return
        if isinstance(node, ast.Subscript):
            # 只允许 serise_var[int]（序列下标）
            if (
                isinstance(node.value, ast.Name)
                and self.names.get(node.value.id) == "series"
                and isinstance(node.ctx, ast.Load)
            ):
                if _const_int(node.slice) is not None:
                    return
                self._err(node, "序列下标只允许整数常量")
                return
            self._err(node, "下标只能用于声明的 series 变量（如 x[0] / x[-1]）")
            return
        if isinstance(node, (ast.List, ast.Tuple)):
            for elt in node.elts:
                if isinstance(elt, ast.Starred):
                    self._err(elt, "不支持星号展开")
                    continue
                self._visit(elt)
            return
        self._err(node, f"不支持的语法 {type(node).__name__}")


def _check_expr(expr: str, names: Mapping[str, str], *, prefix: str = "expr") -> ast.Expression:
    """解析并校验受控表达式；失败抛 ExpressionError。"""
    if not isinstance(expr, str) or not expr.strip():
        raise ExpressionError(f"{prefix}: 表达式不能为空")
    if len(expr) > MAX_EXPR_LEN:
        raise ExpressionError(f"{prefix}: 表达式过长（>{MAX_EXPR_LEN} 字符）")
    try:
        tree = ast.parse(expr, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise ExpressionError(f"{prefix}: 表达式无法解析: {exc}") from exc
    validator = _ExprValidator(names)
    if not validator.validate(tree):
        detail = "; ".join(f"{p}: {m}" for p, m in validator.errors)
        raise ExpressionError(f"{prefix}: 非法表达式 {expr!r}: {detail}")
    return tree


def _apply_scalar(op: Any, a: float, b: float) -> float:
    """单点二元运算（含零除 / 定义域检查）。"""
    try:
        if isinstance(op, ast.Add):
            out = a + b
        elif isinstance(op, ast.Sub):
            out = a - b
        elif isinstance(op, ast.Mult):
            out = a * b
        elif isinstance(op, ast.Div):
            if b == 0:
                raise ExpressionError("除零")
            out = a / b
        elif isinstance(op, ast.FloorDiv):
            if b == 0:
                raise ExpressionError("除零（整除）")
            out = a // b
        elif isinstance(op, ast.Mod):
            if b == 0:
                raise ExpressionError("除零（取模）")
            out = a % b
        else:  # Pow / BitXor(=幂)
            if a < 0 and not float(b).is_integer():
                raise ExpressionError(f"负数 {a} 的非整数次幂不是实数")
            out = a**b
    except ExpressionError:
        raise
    except (ZeroDivisionError, OverflowError, ValueError) as exc:
        raise ExpressionError(f"运算失败: {exc}") from exc
    if isinstance(out, complex):
        raise ExpressionError("复数结果不在允许范围内")
    return _num(out, what="运算结果")


def _unary(minus: bool, value: Any) -> Any:
    if _is_seq(value):
        return [_num(x, what="运算元素") * (-1 if minus else 1) for x in value]
    v = _num(value, what="运算元素")
    return -v if minus else v


def _broadcast2(op: Any, a: Any, b: Any) -> Any:
    a_seq, b_seq = _is_seq(a), _is_seq(b)
    if not a_seq and not b_seq:
        return _apply_scalar(op, _num(a), _num(b))
    if a_seq and b_seq:
        if len(a) != len(b):
            raise ExpressionError(f"序列长度不一致: {len(a)} vs {len(b)}")
        return [_apply_scalar(op, _num(x), _num(y)) for x, y in zip(a, b, strict=False)]
    if a_seq:
        bb = _num(b)
        return [_apply_scalar(op, _num(x), bb) for x in a]
    aa = _num(a)
    return [_apply_scalar(op, aa, _num(y)) for y in b]


def _elementwise(func: Any, value: Any) -> Any:
    if _is_seq(value):
        return [func(_num(x, what="函数参数")) for x in value]
    return func(_num(value, what="函数参数"))


def _call_function(name: str, args: list[Any]) -> Any:
    def _safe_sqrt(x: float) -> float:
        if x < 0:
            raise ExpressionError(f"sqrt 的定义域要求非负数，实际 {x}")
        return math.sqrt(x)

    if name == "sqrt":
        return _elementwise(_safe_sqrt, args[0])
    if name == "abs":
        return _elementwise(abs, args[0])
    if name == "sum":
        if _is_seq(args[0]):
            if not args[0]:
                raise ExpressionError("sum 的序列不能为空")
            return _num(sum(_num(x) for x in args[0]), what="sum 结果")
        return _num(args[0], what="sum 参数")
    if name == "len":
        if not _is_seq(args[0]):
            raise ExpressionError("len 只能用于 series")
        return float(len(args[0]))
    if name == "mean":
        if _is_seq(args[0]):
            if not args[0]:
                raise ExpressionError("mean 的序列不能为空")
            vals = [_num(x) for x in args[0]]
            return _num(sum(vals) / len(vals), what="mean 结果")
        return _num(args[0], what="mean 参数")
    if name in {"max", "min"}:
        fn = max if name == "max" else min
        if len(args) == 1:
            v = args[0]
            if _is_seq(v):
                if not v:
                    raise ExpressionError(f"{name} 的序列不能为空")
                return _num(fn(_num(x) for x in v), what=f"{name} 结果")
            return _num(v, what=f"{name} 参数")
        if all(_is_seq(a) for a in args):
            lengths = {len(a) for a in args}
            if len(lengths) != 1:
                raise ExpressionError(f"{name} 的序列长度不一致")
            return [
                _num(fn(_num(x) for x in group), what=f"{name} 结果")
                for group in zip(*args, strict=False)
            ]
        if any(_is_seq(a) for a in args):
            raise ExpressionError(f"{name} 的序列与标量不能混合多参数")
        return _num(fn(_num(a) for a in args), what=f"{name} 结果")
    if name == "round":
        ndigits = 0
        if len(args) == 2:
            nd = args[1]
            if not _is_number(nd) or not float(nd).is_integer():
                raise ExpressionError("round 的位数必须是整数")
            ndigits = int(nd)
        return _elementwise(lambda x: float(round(x, ndigits)), args[0])
    raise ExpressionError(f"未知函数 {name!r}")


def _eval_node(node: ast.AST, env: Mapping[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        return _num(node.value, what="常量")
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise ExpressionError(f"变量 {node.id!r} 未绑定")
        return env[node.id]
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        return _broadcast2(node.op, left, right)
    if isinstance(node, ast.UnaryOp):
        value = _eval_node(node.operand, env)
        return _unary(isinstance(node.op, ast.USub), value)
    if isinstance(node, ast.Call):
        args = [_eval_node(a, env) for a in node.args]
        if not isinstance(node.func, ast.Name):
            raise ExpressionError("只支持按名称调用内置函数")
        return _call_function(node.func.id, args)
    if isinstance(node, ast.Subscript):
        if not isinstance(node.value, ast.Name):
            raise ExpressionError("下标只能用于命名序列变量")
        seq = env[node.value.id]
        idx = _const_int(node.slice)
        if idx is None or not _is_seq(seq):
            raise ExpressionError("下标只能用于 series 变量")
        if idx >= len(seq) or idx < -len(seq):
            raise ExpressionError(f"下标越界: {idx}（长度 {len(seq)}）")
        return _num(seq[idx], what="序列元素")
    if isinstance(node, (ast.List, ast.Tuple)):
        vals = [_eval_node(e, env) for e in node.elts]
        for v in vals:
            if _is_seq(v):
                raise ExpressionError("列表字面量里不允许嵌套序列")
        return vals
    raise ExpressionError(f"不支持的语法 {type(node).__name__}")


def evaluate_expression(expr: str, env: Mapping[str, Any], *, names: Mapping[str, str] | None = None) -> float:
    """求值受控表达式并返回**标量**结果（纯函数）。

    :param expr: 受控表达式（白名单语法）
    :param env: 变量绑定（series = list/tuple 数字；scalar = 数字）
    :param names: 变量名 → 类型（缺省从 env 推断：序列→series，否则 scalar）
    """
    if names is None:
        names = {
            k: ("series" if _is_seq(v) else "scalar")
            for k, v in env.items()
        }
    tree = _check_expr(expr, names)
    result = _eval_node(tree, env)
    if _is_seq(result):
        raise ExpressionError("公式结果必须是标量（当前得到序列）")
    return _num(result, what="公式结果")


# ============================================================
# 解析（字段级校验，不降级）
# ============================================================


def _unknown(item: Mapping[str, Any], allowed: frozenset[str], fp: str, errors: list[tuple[str, str]]) -> None:
    for key in sorted(set(item) - allowed):
        errors.append((f"{fp}.{key}", "未知字段"))


def _str_field(
    item: Mapping[str, Any], key: str, fp: str, errors: list[tuple[str, str]], *, required: bool = True, default: str = ""
) -> str:
    value = item.get(key, None)
    if value is None:
        if required:
            errors.append((f"{fp}.{key}", "必填"))
        return default
    if not isinstance(value, str):
        errors.append((f"{fp}.{key}", "必须是字符串"))
        return default
    if required and not value.strip():
        errors.append((f"{fp}.{key}", "不能为空"))
    return value.strip()


def _number_field(
    item: Mapping[str, Any], key: str, fp: str, errors: list[tuple[str, str]]
) -> float | None:
    value = item.get(key, None)
    if value is None:
        errors.append((f"{fp}.{key}", "必填"))
        return None
    if not _is_number(value):
        errors.append((f"{fp}.{key}", "必须是数字（布尔不算）"))
        return None
    out = float(value)
    if not math.isfinite(out):
        errors.append((f"{fp}.{key}", "必须是有限数"))
        return None
    return out


def _str_list(
    item: Mapping[str, Any],
    key: str,
    fp: str,
    errors: list[tuple[str, str]],
    *,
    required: bool = True,
    non_empty: bool = False,
) -> tuple[str, ...]:
    value = item.get(key, None)
    if value is None:
        if required:
            errors.append((f"{fp}.{key}", "必填"))
        return ()
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        errors.append((f"{fp}.{key}", "必须是字符串列表"))
        return ()
    out = tuple(x.strip() for x in value)
    if non_empty and not out:
        errors.append((f"{fp}.{key}", "不能为空列表"))
    return out


def _severity_field(item: Mapping[str, Any], fp: str, errors: list[tuple[str, str]]) -> str:
    value = item.get("severity", "warn")
    if value not in SEVERITIES:
        errors.append((f"{fp}.severity", f"必须是 {sorted(SEVERITIES)} 之一"))
        return "warn"
    return str(value)


def _parse_threshold(item: dict[str, Any], fp: str, errors: list[tuple[str, str]]) -> ThresholdMechanism | None:
    _unknown(item, _THRESHOLD_KEYS, fp, errors)
    mid = _str_field(item, "id", fp, errors)
    label = _str_field(item, "label", fp, errors, required=False)
    description = _str_field(item, "description", fp, errors, required=False)
    evidence = _str_field(item, "evidence", fp, errors)
    inp = _str_field(item, "input", fp, errors)
    if inp and not all(p.isidentifier() for p in inp.split(".")):
        errors.append((f"{fp}.input", "必须是变量路径（如 equipment.temperature_c）"))
    op = _str_field(item, "op", fp, errors)
    if op and op not in OPS:
        errors.append((f"{fp}.op", f"必须是 {sorted(OPS)} 之一"))
    value = _number_field(item, "value", fp, errors)
    message = _str_field(item, "message", fp, errors)
    unit = _str_field(item, "unit", fp, errors, required=False)
    severity = _severity_field(item, fp, errors)
    if not mid or value is None or not inp or op not in OPS:
        return None
    return ThresholdMechanism(
        id=mid,
        label=label,
        input=inp,
        op=op,
        value=value,
        unit=unit,
        severity=severity,
        message=message,
        evidence=evidence,
        description=description,
    )


def _parse_formula(item: dict[str, Any], fp: str, errors: list[tuple[str, str]]) -> FormulaMechanism | None:
    _unknown(item, _FORMULA_KEYS, fp, errors)
    mid = _str_field(item, "id", fp, errors)
    label = _str_field(item, "label", fp, errors, required=False)
    description = _str_field(item, "description", fp, errors, required=False)
    evidence = _str_field(item, "evidence", fp, errors)
    expr = _str_field(item, "expr", fp, errors)

    inputs: list[InputSpec] = []
    raw_inputs = item.get("inputs", None)
    if raw_inputs is None:
        errors.append((f"{fp}.inputs", "必填"))
    elif not isinstance(raw_inputs, list) or not raw_inputs:
        errors.append((f"{fp}.inputs", "必须是非空列表"))
    else:
        seen: set[str] = set()
        for j, raw in enumerate(raw_inputs):
            ifp = f"{fp}.inputs[{j}]"
            if not isinstance(raw, dict):
                errors.append((ifp, "必须是映射"))
                continue
            _unknown(raw, _INPUT_KEYS, ifp, errors)
            name = _str_field(raw, "name", ifp, errors)
            itype = raw.get("type", "scalar")
            if itype not in ("series", "scalar"):
                errors.append((f"{ifp}.type", "必须是 series 或 scalar"))
            if name and not name.isidentifier():
                errors.append((f"{ifp}.name", "必须是合法标识符"))
            if name in SAFE_FUNCTIONS:
                errors.append((f"{ifp}.name", f"不能与白名单函数同名: {name}"))
            if name in seen:
                errors.append((f"{ifp}.name", f"重复的输入名: {name}"))
            seen.add(name)
            inputs.append(
                InputSpec(
                    name=name,
                    type=str(itype),
                    unit=_str_field(raw, "unit", ifp, errors, required=False),
                    description=_str_field(raw, "description", ifp, errors, required=False),
                )
            )

    outputs = item.get("outputs", None)
    out_name, out_unit = "", ""
    if outputs is None:
        errors.append((f"{fp}.outputs", "必填"))
    elif not isinstance(outputs, dict) or len(outputs) != 1:
        errors.append((f"{fp}.outputs", "必须是只含一个输出名的映射（如 {rms: mm/s}）"))
    else:
        out_name, out_unit = next(iter(outputs.items()))
        if not isinstance(out_name, str) or not out_name.strip():
            errors.append((f"{fp}.outputs", "输出名不能为空"))
            out_name = ""
        if not isinstance(out_unit, str):
            errors.append((f"{fp}.outputs.{out_name}", "单位必须是字符串"))
            out_unit = ""

    thresholds: list[FormulaThreshold] = []
    raw_thresholds = item.get("thresholds", [])
    if raw_thresholds is None:
        raw_thresholds = []
    if not isinstance(raw_thresholds, list):
        errors.append((f"{fp}.thresholds", "必须是列表"))
        raw_thresholds = []
    for k, raw in enumerate(raw_thresholds):
        tfp = f"{fp}.thresholds[{k}]"
        if not isinstance(raw, dict):
            errors.append((tfp, "必须是映射"))
            continue
        _unknown(raw, _FORMULA_THRESHOLD_KEYS, tfp, errors)
        op = _str_field(raw, "op", tfp, errors)
        if op and op not in OPS:
            errors.append((f"{tfp}.op", f"必须是 {sorted(OPS)} 之一"))
        value = _number_field(raw, "value", tfp, errors)
        severity = _severity_field(raw, tfp, errors)
        message = _str_field(raw, "message", tfp, errors, required=False)
        tevidence = _str_field(raw, "evidence", tfp, errors)
        ref = _str_field(raw, "mechanism_ref", tfp, errors, required=False)
        if op in OPS and value is not None:
            thresholds.append(
                FormulaThreshold(
                    op=op,
                    value=value,
                    severity=severity,
                    message=message,
                    evidence=tevidence,
                    mechanism_ref=ref,
                )
            )

    if expr and inputs:
        names = {i.name: i.type for i in inputs if i.name}
        try:
            _check_expr(expr, names, prefix=f"{fp}.expr")
        except ExpressionError as exc:
            errors.append((f"{fp}.expr", str(exc).split(": ", 1)[-1]))

    if not mid or not out_name or not expr:
        return None
    return FormulaMechanism(
        id=mid,
        label=label,
        inputs=tuple(inputs),
        expr=expr,
        output_name=out_name,
        output_unit=out_unit,
        thresholds=tuple(thresholds),
        evidence=evidence,
        description=description,
    )


def _parse_tree(item: dict[str, Any], fp: str, errors: list[tuple[str, str]]) -> FaultTree | None:
    _unknown(item, _TREE_KEYS, fp, errors)
    tid = _str_field(item, "id", fp, errors)
    label = _str_field(item, "label", fp, errors)
    symptom = _str_field(item, "symptom", fp, errors)
    description = _str_field(item, "description", fp, errors, required=False)
    keywords = _str_list(item, "keywords", fp, errors, required=True, non_empty=True)
    evidence_required = _str_list(item, "evidence_required", fp, errors, required=True, non_empty=True)
    actions = _str_list(item, "actions", fp, errors, required=False)
    related = _str_list(item, "related_mechanisms", fp, errors, required=False)

    causes: list[FaultCause] = []
    raw_causes = item.get("causes", None)
    if raw_causes is None:
        errors.append((f"{fp}.causes", "必填"))
    elif not isinstance(raw_causes, list):
        errors.append((f"{fp}.causes", "必须是列表"))
    else:
        for j, raw in enumerate(raw_causes):
            cfp = f"{fp}.causes[{j}]"
            if not isinstance(raw, dict):
                errors.append((cfp, "必须是映射"))
                continue
            _unknown(raw, _CAUSE_KEYS, cfp, errors)
            name = _str_field(raw, "name", cfp, errors)
            if name:
                causes.append(
                    FaultCause(
                        name=name,
                        description=_str_field(raw, "description", cfp, errors, required=False),
                        evidence=_str_field(raw, "evidence", cfp, errors, required=False),
                    )
                )

    if not tid or not label or not symptom:
        return None
    return FaultTree(
        id=tid,
        label=label,
        symptom=symptom,
        keywords=keywords,
        causes=tuple(causes),
        evidence_required=evidence_required,
        actions=actions,
        related_mechanisms=related,
        description=description,
    )


def parse_mechanism_yaml(text: str) -> MechanismDoc:
    """解析 mechanism.yaml 文本（字段级校验 + 引用完整性；非法即抛 MechanismError）。"""
    if not isinstance(text, str) or not text.strip():
        raise MechanismError([("root", "mechanism.yaml 内容为空")])
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise MechanismError([("root", f"YAML 解析失败: {exc}")]) from exc
    if not isinstance(data, dict):
        raise MechanismError([("root", "顶层必须是映射")])

    errors: list[tuple[str, str]] = []
    _unknown(data, _TOP_KEYS, "", errors)
    # `_unknown` 会给顶层字段加前导点 → 清掉
    errors = [(p.lstrip("."), m) for p, m in errors]

    version = data.get("version", None)
    if not isinstance(version, int) or isinstance(version, bool) or version != SUPPORTED_VERSION:
        errors.append(("version", f"必须是整数 {SUPPORTED_VERSION}"))

    mechanisms: list[ThresholdMechanism | FormulaMechanism] = []
    raw_mechs = data.get("mechanisms", [])
    if raw_mechs is None:
        raw_mechs = []
    if not isinstance(raw_mechs, list):
        errors.append(("mechanisms", "必须是列表"))
        raw_mechs = []
    for i, item in enumerate(raw_mechs):
        fp = f"mechanisms[{i}]"
        if not isinstance(item, dict):
            errors.append((fp, "必须是映射"))
            continue
        kind = item.get("kind")
        parsed: ThresholdMechanism | FormulaMechanism | None
        if kind == "threshold":
            parsed = _parse_threshold(item, fp, errors)
        elif kind == "formula":
            parsed = _parse_formula(item, fp, errors)
        else:
            errors.append((f"{fp}.kind", "必须是 threshold 或 formula"))
            continue
        if parsed is not None:
            mechanisms.append(parsed)

    trees: list[FaultTree] = []
    raw_trees = data.get("fault_trees", [])
    if raw_trees is None:
        raw_trees = []
    if not isinstance(raw_trees, list):
        errors.append(("fault_trees", "必须是列表"))
        raw_trees = []
    for i, item in enumerate(raw_trees):
        fp = f"fault_trees[{i}]"
        if not isinstance(item, dict):
            errors.append((fp, "必须是映射"))
            continue
        parsed_tree = _parse_tree(item, fp, errors)
        if parsed_tree is not None:
            trees.append(parsed_tree)

    # ---------- 唯一性 ----------
    mech_ids = [m.id for m in mechanisms]
    seen_ids: set[str] = set()
    for mid in mech_ids:
        if mid in seen_ids:
            errors.append((f"mechanisms[{mid}]", "id 重复"))
        seen_ids.add(mid)
    tree_ids = [t.id for t in trees]
    seen_trees: set[str] = set()
    for tid in tree_ids:
        if tid in seen_trees:
            errors.append((f"fault_trees[{tid}]", "id 重复"))
        seen_trees.add(tid)

    # ---------- 引用完整性 ----------
    mech_id_set = set(mech_ids)
    for i, m in enumerate(mechanisms):
        if isinstance(m, FormulaMechanism):
            for k, th in enumerate(m.thresholds):
                if th.mechanism_ref and th.mechanism_ref not in mech_id_set:
                    errors.append(
                        (f"mechanisms[{i}].thresholds[{k}].mechanism_ref", f"引用了不存在的机制 {th.mechanism_ref!r}")
                    )
                elif th.mechanism_ref == m.id:
                    errors.append((f"mechanisms[{i}].thresholds[{k}].mechanism_ref", "不能引用自身"))
    for i, t in enumerate(trees):
        for k, ref in enumerate(t.related_mechanisms):
            if ref not in mech_id_set:
                errors.append((f"fault_trees[{i}].related_mechanisms[{k}]", f"引用了不存在的机制 {ref!r}"))

    if errors:
        raise MechanismError(errors)
    assert isinstance(version, int) and not isinstance(version, bool)
    return MechanismDoc(version=version, mechanisms=tuple(mechanisms), fault_trees=tuple(trees))


def load_mechanism_file(path: str | Path) -> MechanismDoc:
    """从磁盘读 mechanism.yaml（唯一的文件 I/O 入口）。"""
    p = Path(path)
    if not p.exists():
        raise MechanismError([("root", f"mechanism 文件不存在: {p}")])
    return parse_mechanism_yaml(p.read_text(encoding="utf-8"))


# ============================================================
# 求值（纯函数）
# ============================================================


def _compare(actual: float, op: str, threshold: float) -> bool:
    if op == ">":
        return actual > threshold
    if op == ">=":
        return actual >= threshold
    if op == "<":
        return actual < threshold
    if op == "<=":
        return actual <= threshold
    if op == "==":
        return actual == threshold
    if op == "!=":
        return actual != threshold
    raise ExpressionError(f"未知比较符 {op!r}")


def _resolve_input(input_path: str, values: Mapping[str, Any]) -> Any:
    """按 `a.b` 路径取值：先精确键，再逐段下钻（与本包工具/控制层同口径）。"""
    if not isinstance(values, Mapping):
        raise InputTypeError("values 必须是映射")
    if input_path in values:
        return values[input_path]
    cur: Any = values
    parts = input_path.split(".")
    for part in parts:
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            cur = None
            break
    if cur is not None:
        return cur
    # 回退：允许调用方用属性短名（`temperature_c`）传值
    tail = parts[-1]
    if tail != input_path and tail in values:
        return values[tail]
    return None


@dataclass(frozen=True)
class ThresholdResult:
    mechanism_id: str
    kind: str
    triggered: bool
    value: float
    op: str
    threshold: float
    unit: str = ""
    severity: str = "warn"
    message: str = ""
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "mechanism_id": self.mechanism_id,
            "kind": self.kind,
            "triggered": self.triggered,
            "value": self.value,
            "op": self.op,
            "threshold": self.threshold,
            "unit": self.unit,
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class FormulaThresholdHit:
    op: str
    threshold: float
    triggered: bool
    severity: str = "warn"
    message: str = ""
    evidence: str = ""
    mechanism_ref: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "threshold": self.threshold,
            "triggered": self.triggered,
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
            "mechanism_ref": self.mechanism_ref,
        }


@dataclass(frozen=True)
class FormulaResult:
    mechanism_id: str
    kind: str
    output_name: str
    value: float
    unit: str = ""
    thresholds: tuple[FormulaThresholdHit, ...] = ()
    evidence: str = ""

    @property
    def triggered(self) -> bool:
        return any(t.triggered for t in self.thresholds)

    @property
    def triggered_thresholds(self) -> tuple[FormulaThresholdHit, ...]:
        return tuple(t for t in self.thresholds if t.triggered)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mechanism_id": self.mechanism_id,
            "kind": self.kind,
            "output": self.output_name,
            "value": self.value,
            "unit": self.unit,
            "triggered": self.triggered,
            "thresholds": [t.to_dict() for t in self.thresholds],
            "evidence": self.evidence,
        }


@dataclass(frozen=True)
class FaultTreeMatch:
    id: str
    label: str
    symptom: str
    causes: tuple[FaultCause, ...] = ()
    evidence_required: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    related_mechanisms: tuple[str, ...] = ()
    matched_keywords: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "symptom": self.symptom,
            "causes": [c.to_dict() for c in self.causes],
            "evidence_required": list(self.evidence_required),
            "actions": list(self.actions),
            "related_mechanisms": list(self.related_mechanisms),
            "matched_keywords": list(self.matched_keywords),
        }


@dataclass(frozen=True)
class EvaluationReport:
    results: tuple[ThresholdResult | FormulaResult, ...] = ()
    errors: tuple[dict[str, str], ...] = ()

    @property
    def triggered(self) -> tuple[ThresholdResult | FormulaResult, ...]:
        return tuple(r for r in self.results if r.triggered)

    def to_dict(self) -> dict[str, Any]:
        return {
            "results": [r.to_dict() for r in self.results],
            "errors": list(self.errors),
            "triggered": [r.mechanism_id for r in self.triggered],
        }


def evaluate_threshold(mechanism: ThresholdMechanism, values: Mapping[str, Any]) -> ThresholdResult:
    raw = _resolve_input(mechanism.input, values)
    if raw is None:
        raise MissingInputError(mechanism.id, mechanism.input)
    if not _is_number(raw):
        raise InputTypeError(
            f"机制 {mechanism.id} 的输入 {mechanism.input!r} 必须是数字，实际 {type(raw).__name__}"
        )
    actual = _num(raw, what=f"输入 {mechanism.input}")
    return ThresholdResult(
        mechanism_id=mechanism.id,
        kind=mechanism.kind,
        triggered=_compare(actual, mechanism.op, mechanism.value),
        value=actual,
        op=mechanism.op,
        threshold=mechanism.value,
        unit=mechanism.unit,
        severity=mechanism.severity,
        message=mechanism.message,
        evidence=mechanism.evidence,
    )


def evaluate_formula(mechanism: FormulaMechanism, values: Mapping[str, Any]) -> FormulaResult:
    env: dict[str, Any] = {}
    for spec in mechanism.inputs:
        if spec.name not in values:
            raise MissingInputError(mechanism.id, spec.name)
        raw = values[spec.name]
        if spec.type == "series":
            if not _is_seq(raw) or isinstance(raw, (str, bytes)):
                raise InputTypeError(
                    f"机制 {mechanism.id} 的输入 {spec.name!r} 必须是数字序列，实际 {type(raw).__name__}"
                )
            seq = list(raw)
            if not seq:
                raise MissingInputError(mechanism.id, f"{spec.name}(空序列)")
            env[spec.name] = [_num(x, what=f"输入 {spec.name}") for x in seq]
        else:
            if _is_seq(raw) or not _is_number(raw):
                raise InputTypeError(
                    f"机制 {mechanism.id} 的输入 {spec.name!r} 必须是数字，实际 {type(raw).__name__}"
                )
            env[spec.name] = _num(raw, what=f"输入 {spec.name}")

    names = {i.name: i.type for i in mechanism.inputs}
    value = evaluate_expression(mechanism.expr, env, names=names)
    hits = tuple(
        FormulaThresholdHit(
            op=t.op,
            threshold=t.value,
            triggered=_compare(value, t.op, t.value),
            severity=t.severity,
            message=t.message,
            evidence=t.evidence,
            mechanism_ref=t.mechanism_ref,
        )
        for t in mechanism.thresholds
    )
    return FormulaResult(
        mechanism_id=mechanism.id,
        kind=mechanism.kind,
        output_name=mechanism.output_name,
        value=value,
        unit=mechanism.output_unit,
        thresholds=hits,
        evidence=mechanism.evidence,
    )


def evaluate_mechanism(
    doc: MechanismDoc, mechanism_id: str, values: Mapping[str, Any]
) -> ThresholdResult | FormulaResult:
    """按 id 求值一个机制；不存在抛 UnknownMechanismError。"""
    mech = doc.mechanism(mechanism_id)
    if mech is None:
        raise UnknownMechanismError(f"未知机制 id: {mechanism_id!r}")
    if isinstance(mech, ThresholdMechanism):
        return evaluate_threshold(mech, values)
    return evaluate_formula(mech, values)


def evaluate_all(doc: MechanismDoc, values: Mapping[str, Any]) -> EvaluationReport:
    """求值全部机制：输入缺失/类型错误**逐条记录到 errors**，不中断其余机制。"""
    results: list[ThresholdResult | FormulaResult] = []
    errors: list[dict[str, str]] = []
    for mech in doc.mechanisms:
        try:
            results.append(evaluate_mechanism(doc, mech.id, values))
        except (MissingInputError, InputTypeError, ExpressionError) as exc:
            errors.append({"mechanism_id": mech.id, "error": f"{type(exc).__name__}: {exc}"})
    return EvaluationReport(results=tuple(results), errors=tuple(errors))


# ============================================================
# 故障树匹配（纯函数）
# ============================================================


def match_fault_trees(doc: MechanismDoc, query: str) -> list[FaultTreeMatch]:
    """按症状描述 / 关键词 / 关联机制 id 匹配故障树（确定性，按命中强度排序）。

    ⚠️ 空查询 ⇒ 空列表（不返回全部，避免把"没问"当成"匹配所有"）。
    """
    text = (query or "").strip().lower()
    if not text:
        return []
    matches: list[FaultTreeMatch] = []
    for tree in doc.fault_trees:
        hits: list[str] = []
        for kw in tree.keywords:
            k = kw.strip().lower()
            if k and k in text and kw not in hits:
                hits.append(kw)
        if tree.symptom.strip().lower() in text and tree.symptom not in hits:
            hits.append(tree.symptom)
        if tree.id.lower() in text and tree.id not in hits:
            hits.append(tree.id)
        for ref in tree.related_mechanisms:
            if ref and ref.lower() in text and ref not in hits:
                hits.append(ref)
        if hits:
            matches.append(
                FaultTreeMatch(
                    id=tree.id,
                    label=tree.label,
                    symptom=tree.symptom,
                    causes=tree.causes,
                    evidence_required=tree.evidence_required,
                    actions=tree.actions,
                    related_mechanisms=tree.related_mechanisms,
                    matched_keywords=tuple(hits),
                )
            )
    matches.sort(key=lambda m: (-len(m.matched_keywords), m.id))
    return matches


def query_fault_trees(doc: MechanismDoc, query: str) -> list[dict[str, Any]]:
    """故障树查询（工具侧序列化形态）。"""
    return [m.to_dict() for m in match_fault_trees(doc, query)]


def fault_tree_detail(doc: MechanismDoc, tree_id: str) -> dict[str, Any]:
    tree = doc.fault_tree(tree_id)
    if tree is None:
        raise UnknownFaultTreeError(f"未知故障树 id: {tree_id!r}")
    return tree.to_dict()
