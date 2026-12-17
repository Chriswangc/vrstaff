"""
================================================================
模块名: app/ontology/alignment.py
作用: L2 本体对齐（alignment）—— 五类映射的闸门、置信度折减与值换算
级别: L2 · 本体契约层
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.4 / S2
================================================================

设计思路:
  1. ⭐ **`equivalent` 是一个需要资质的声明**：只有 `confidence >= 0.95`
     且 `review == approved` 才允许等价；否则一律按声明的 conversion /
     conditional / alias / aggregate 处理，并带上「未复核 / 低置信度」标记。
  2. ⭐ **相似度不是等价**：自动候选的置信度 = 相似度 × 0.8（0.92 → 0.736），
     且候选类型**永远不能**是 equivalent（相似度再高也只能是待复核候选）。
  3. ⭐ **纯函数零 I/O**：本模块不读文件、不连数据库、不调 LLM ——
     规则判定的可复跑性从这里开始。
  4. ⚠️ 被驳回（rejected）的对齐映射不可用于换算 ⇒ 返回 `usable=False`，
     调用方必须把它当作「此路不通」而不是静默透传。

抽象映射:
  `validate_alignment(...)`   —— 加载期闸门（不合格 ⇒ 拒绝加载）
  `resolve_alignment(...)`    —— 运行时解析（带未复核/低置信度标记）
  `propose_alignment(...)`    —— AO 初稿候选生成（折减置信度 + 待复核）

运行方式: 被 `app/ontology/contract.py` / `service.py` / `draft_import.py` 调用。
================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

#: 五类对齐映射
ALIGNMENT_TYPES: tuple[str, ...] = (
    "equivalent",
    "conversion",
    "alias",
    "conditional",
    "aggregate",
)

#: 人工复核状态
REVIEW_STATES: tuple[str, ...] = ("pending", "approved", "rejected")

#: `equivalent` 所需的最低置信度
EQUIVALENT_MIN_CONFIDENCE = 0.95

#: 自动候选的置信度折减系数（0.92 × 0.8 = 0.736）
AUTO_CANDIDATE_DISCOUNT = 0.8


@dataclass(frozen=True)
class AlignmentResolution:
    """一次对齐解析的结果（带审计标记，供工具结果与答案引用携带）。"""

    id: str
    declared_type: str
    effective_type: str
    confidence: float
    review: str
    condition: str
    source: str
    is_equivalent: bool
    pending_review: bool
    low_confidence: bool
    unverified: bool
    usable: bool
    value: Any = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "declared_type": self.declared_type,
            "effective_type": self.effective_type,
            "confidence": self.confidence,
            "review": self.review,
            "condition": self.condition,
            "source": self.source,
            "is_equivalent": self.is_equivalent,
            "pending_review": self.pending_review,
            "low_confidence": self.low_confidence,
            "unverified": self.unverified,
            "usable": self.usable,
            "value": self.value,
            "note": self.note,
        }


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """同时支持 dataclass（`AlignmentSpec`）与原始 dict。"""
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def gate_errors(
    *,
    alignment_type: str,
    confidence: float,
    review: str,
    condition: str = "",
    source: str = "",
) -> list[str]:
    """检查一条对齐映射是否满足闸门（返回错误消息，空列表 = 通过）。

    ⚠️ 这里**独立于 contract.py** 实现一遍：对齐闸门是安全判据，
      不能只依赖 contract 里的那一份调用（守卫会独立重算）。
    """
    errors: list[str] = []
    if alignment_type not in ALIGNMENT_TYPES:
        errors.append(f"type 必须是 {list(ALIGNMENT_TYPES)} 之一，实际 {alignment_type!r}")
    if review not in REVIEW_STATES:
        errors.append(f"review 必须是 {list(REVIEW_STATES)} 之一，实际 {review!r}")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        errors.append(f"confidence 必须是 0~1 的数值，实际 {confidence!r}")
    elif not (0.0 <= float(confidence) <= 1.0):
        errors.append(f"confidence 必须在 [0, 1] 范围内，实际 {confidence!r}")
    if not str(source or "").strip():
        errors.append("source 不能为空（对齐映射必须可追溯来源）")
    if alignment_type != "equivalent" and not str(condition or "").strip():
        errors.append(f"{alignment_type} 类型必须给出 condition（转换/映射条件）")
    if alignment_type == "equivalent":
        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool):
            if float(confidence) < EQUIVALENT_MIN_CONFIDENCE:
                errors.append(
                    f"equivalent 要求 confidence >= {EQUIVALENT_MIN_CONFIDENCE}，"
                    f"实际 {confidence}（低置信度映射不得标为等价）"
                )
        if review != "approved":
            errors.append(
                f"equivalent 要求 review == 'approved'（人工批准），实际 {review!r}"
            )
    return errors


def is_effective_equivalent(alignment: Any) -> bool:
    """运行时判据：只有闸门全部满足才算**真正等价**。"""
    atype = str(_get(alignment, "type", "") or "")
    if atype != "equivalent":
        return False
    conf = _get(alignment, "confidence", 0.0)
    review = str(_get(alignment, "review", "") or "")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)):
        return False
    return float(conf) >= EQUIVALENT_MIN_CONFIDENCE and review == "approved"


def discounted_confidence(similarity: float) -> float:
    """自动候选的置信度 = 相似度 × 0.8（0.92 → 0.736）。

    :raises ValueError: similarity 不在 [0, 1]
    """
    if isinstance(similarity, bool) or not isinstance(similarity, (int, float)):
        raise ValueError(f"similarity 必须是 0~1 的数值，实际 {similarity!r}")
    sim = float(similarity)
    if not (0.0 <= sim <= 1.0):
        raise ValueError(f"similarity 必须在 [0, 1] 范围内，实际 {similarity!r}")
    return round(sim * AUTO_CANDIDATE_DISCOUNT, 3)


def propose_alignment(
    *,
    alignment_id: str,
    from_ref: str,
    to_ref: str,
    similarity: float,
    kind: str = "alias",
    condition: str = "",
    source: str = "AO 初稿（离线导入）",
    description: str = "",
) -> dict[str, Any]:
    """由 AO 初稿/相似度候选生成一条**待复核**对齐映射。

    ⚠️ 相似度再高也不得自动等价：`kind == "equivalent"` 直接拒绝。
      候选类型只允许 conversion / conditional / alias / aggregate。
    """
    if kind == "equivalent" or kind not in ALIGNMENT_TYPES:
        raise ValueError(
            "自动候选不得标为 equivalent（相似度再高也只能是待复核候选）；"
            f"允许的候选类型: conversion / conditional / alias / aggregate，实际 {kind!r}"
        )
    if not str(condition or "").strip():
        raise ValueError("候选对齐映射必须给出非空的 condition（映射/转换条件）")
    return {
        "id": alignment_id,
        "from": from_ref,
        "to": to_ref,
        "type": kind,
        "condition": condition,
        "confidence": discounted_confidence(similarity),
        "source": source,
        "review": "pending",
        "description": description,
    }


#: 受控线性换算表达式：`K - 273.15` / `x * 1.8 + 32`（只支持单变量线性式）
_LINEAR_RE = re.compile(
    r"^\s*(?:value|[xX]|K|℃|C)\s*"
    r"(?:(?P<op1>[+\-*])\s*(?P<num1>\d+(?:\.\d+)?))?\s*"
    r"(?:(?P<op2>[+\-])\s*(?P<num2>\d+(?:\.\d+)?))?\s*$"
)


def _apply_linear(condition: str, value: float) -> tuple[bool, float]:
    """把受控线性表达式应用到数值；无法解析返回 `(False, value)`。"""
    if not isinstance(condition, str):
        return False, value
    m = _LINEAR_RE.match(condition)
    if not m:
        return False, value
    result = float(value)
    op1, num1 = m.group("op1"), m.group("num1")
    op2, num2 = m.group("op2"), m.group("num2")
    if not op1 and not op2:
        return False, value
    if op1:
        n1 = float(num1)
        if op1 == "+":
            result = result + n1
        elif op1 == "-":
            result = result - n1
        elif op1 == "*":
            result = result * n1
    if op2:
        n2 = float(num2)
        if op2 == "+":
            result = result + n2
        elif op2 == "-":
            result = result - n2
    return True, round(result, 6)


def resolve_alignment(alignment: Any, value: Any = None) -> AlignmentResolution:
    """对齐解析：按声明类型做换算/条件映射，并带出未复核/低置信度标记。

    ⚠️ 只有 `is_effective_equivalent` 为真才算等价；其余任何情况都**不得**
      在结果里把两个口径画等号。
    """
    aid = str(_get(alignment, "id", "") or "")
    atype = str(_get(alignment, "type", "") or "")
    confidence = float(_get(alignment, "confidence", 0.0) or 0.0)
    review = str(_get(alignment, "review", "") or "")
    condition = str(_get(alignment, "condition", "") or "")
    source = str(_get(alignment, "source", "") or "")

    equivalent = is_effective_equivalent(alignment)
    # 声明为 equivalent 却不满足闸门 ⇒ 运行时降级为 unverified（绝不画等号）
    if atype == "equivalent" and not equivalent:
        effective_type = "unverified"
    else:
        effective_type = atype

    pending = review == "pending"
    low_conf = confidence < EQUIVALENT_MIN_CONFIDENCE
    unverified = (not equivalent) and (pending or low_conf or review == "rejected")
    usable = review != "rejected"

    out_value = value
    notes: list[str] = []
    if review == "rejected":
        notes.append("对齐映射已被人工驳回，不得用于换算")
    if atype == "conversion" and usable and isinstance(value, (int, float)) and not isinstance(
        value, bool
    ):
        applied, converted = _apply_linear(condition, float(value))
        if applied:
            out_value = converted
            notes.append(f"按换算条件「{condition}」转换")
        else:
            notes.append(f"换算条件「{condition}」无法解析为受控线性表达式，保持原值")
    elif atype == "alias" and usable:
        notes.append(f"别名解析条件：{condition}")
    elif atype == "conditional" and usable:
        notes.append(f"条件映射：{condition}")
    elif atype == "aggregate" and usable:
        notes.append(f"聚合映射：{condition}")

    if equivalent:
        notes.append("已人工批准且置信度达标：等价映射")
    elif pending:
        notes.append(f"待人工复核（confidence={confidence}）")
    if low_conf and not equivalent:
        notes.append(f"低置信度（confidence={confidence} < {EQUIVALENT_MIN_CONFIDENCE}）")

    return AlignmentResolution(
        id=aid,
        declared_type=atype,
        effective_type=effective_type,
        confidence=confidence,
        review=review,
        condition=condition,
        source=source,
        is_equivalent=equivalent,
        pending_review=pending,
        low_confidence=low_conf,
        unverified=unverified,
        usable=usable,
        value=out_value,
        note="；".join(notes),
    )


def warning_text(resolution: AlignmentResolution) -> str:
    """给工具结果 / 答案引用写的一句确定性提示（空串 = 无需提示）。"""
    if resolution.is_equivalent and resolution.usable:
        return ""
    parts: list[str] = [
        f"对齐映射 {resolution.id} 不是已批准的等价映射"
        f"（type={resolution.declared_type}, confidence={resolution.confidence}, "
        f"review={resolution.review}）"
    ]
    if not resolution.usable:
        parts.append("该项已被人工驳回，不得用于处置决策")
    elif resolution.unverified:
        parts.append("未复核或置信度不足，结果仅作参考，须人工复核后再用于处置决策")
    return "；".join(parts)
