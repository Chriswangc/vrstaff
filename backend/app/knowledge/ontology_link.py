"""
================================================================
模块名: app/knowledge/ontology_link.py
作用: L3 本体语义增强 —— 从问题解析相关本体对象/属性/约束/对齐映射，产出检索扩展词与规则证据编号
级别: L3 · 知识层（只向下依赖 L2 本体契约）
对应 SPEC: 工业垂类四层架构重构计划 §2.5 / S3
设计思路:
  1. ⭐ 「本体语义」一路不是第二套文档检索，而是**确定性前置解析**：
     拿当前包的本体契约（L2，运行时唯一真相源）当词典，从用户问题里匹配
     对象 / 属性 / 关系 / 动作 → 由此带出：
       · 相关约束的**证据编号**（constraint id / evidence / mechanism_ref）；
       · 相关对齐映射的**复核状态与警示**（未复核 / 低置信度不得视为等价）；
       · 关键词扩展词（对象/属性/动作/约束措辞）—— 交给 BM25 做词法召回，
         让「用户口语」与「规程书面语」在词法路上能对上（向量路仍用原问题）。
  2. ⭐ 全部从契约**现算**：产品代码不写任何包内字面量（换垂类只改契约文件）。
  3. ⚠️ 对齐警示只读 `app.ontology.alignment.resolve_alignment`（唯一口径）——
     「未复核的映射不得视为等价」这条判据不在本模块重写第二份。
  4. ⚠️ 契约不可用（缺文件/非法）⇒ `resolve_question_links` 返回带 `error` 的空结果
     （**可见的降级**，不是静默空列表）。
================================================================
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.ontology.alignment import resolve_alignment, warning_text

logger = logging.getLogger(__name__)

#: 关键词最短长度（单字关键词噪音太大：如「的」「值」）
MIN_KEYWORD_LEN = 2

#: 关键词扩展上限（避免把 BM25 查询撑成一大段话）
MAX_EXPANSION_TERMS = 12
MAX_EXPANSION_CHARS = 240

_SEP_CHARS = ("（", "(", "：", ":", "，", ",", "；", ";", "。", "、", "/")
_SPLIT_CHARS = re.compile(r"[/、，,；;（(]", re.UNICODE)
_VAR_PATTERN = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_.]*)")


@dataclass(frozen=True)
class OntologyMention:
    """问题里命中的一个本体条目（对象 / 属性 / 关系 / 动作）。"""

    kind: str  # object | attribute | relation | action
    id: str
    label: str
    matched_keyword: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "id": self.id,
            "label": self.label,
            "matched_keyword": self.matched_keyword,
        }


@dataclass(frozen=True)
class ConstraintHint:
    """问题相关的约束（带证据编号与机制引用）。"""

    id: str
    scope: str
    when: str
    severity: str
    message: str
    evidence: str
    mechanism_ref: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "scope": self.scope,
            "when": self.when,
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
            "mechanism_ref": self.mechanism_ref,
        }


@dataclass(frozen=True)
class AlignmentHint:
    """问题相关的对齐映射（含复核状态 / 警示语）。"""

    id: str
    declared_type: str
    effective_type: str
    confidence: float
    review: str
    usable: bool
    is_equivalent: bool
    unverified: bool
    condition: str
    warning: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "declared_type": self.declared_type,
            "effective_type": self.effective_type,
            "confidence": self.confidence,
            "review": self.review,
            "usable": self.usable,
            "is_equivalent": self.is_equivalent,
            "unverified": self.unverified,
            "condition": self.condition,
            "warning": self.warning,
        }


@dataclass(frozen=True)
class OntologyLinks:
    """一次问题解析的本体语义结果（空结果 = 问题没命中任何本体条目）。"""

    mentions: tuple[OntologyMention, ...] = ()
    constraints: tuple[ConstraintHint, ...] = ()
    alignments: tuple[AlignmentHint, ...] = ()
    evidence: tuple[str, ...] = ()
    mechanism_refs: tuple[str, ...] = ()
    expansion_terms: tuple[str, ...] = ()
    error: str = ""

    @property
    def empty(self) -> bool:
        return not (self.mentions or self.constraints or self.alignments or self.evidence)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "mentions": [m.to_dict() for m in self.mentions],
            "constraints": [c.to_dict() for c in self.constraints],
            "alignments": [a.to_dict() for a in self.alignments],
            "evidence": list(self.evidence),
            "mechanism_refs": list(self.mechanism_refs),
            "expansion_terms": list(self.expansion_terms),
        }
        if self.error:
            out["error"] = self.error
        return out

    def render(self) -> str:
        """给工具输出用的确定性文本块（空串 = 无内容可写）。"""
        lines: list[str] = []
        if self.error:
            lines.append(f"[本体语义] 不可用: {self.error}")
        if self.constraints:
            lines.append("[本体语义 · 规则证据]")
            for c in self.constraints:
                ev = c.evidence or "（无证据编号）"
                extra = f"；机制: {c.mechanism_ref}" if c.mechanism_ref else ""
                lines.append(f"- {c.id}: {c.when} → {c.message}（证据: {ev}{extra}）")
        if self.alignments:
            lines.append("[本体语义 · 对齐映射]")
            for a in self.alignments:
                state = "已批准等价" if a.is_equivalent else (
                    "已驳回（不可用）" if not a.usable else "未复核/低置信度（仅作参考）"
                )
                lines.append(
                    f"- {a.id}（{a.declared_type}/{a.effective_type}, "
                    f"confidence={a.confidence}, review={a.review}）: {state}"
                )
                if a.warning:
                    lines.append(f"  ⚠️ {a.warning}")
        if not lines:
            return ""
        if self.evidence:
            lines.append("[证据编号] " + "；".join(self.evidence))
        return "\n".join(lines)


# ============================================================
# 词典（全部从契约现算）
# ============================================================


def _lead_phrase(text: str) -> str:
    """取描述的首个短语（到第一个标点/括号为止）。"""
    out = (text or "").strip()
    for sep in _SEP_CHARS:
        idx = out.find(sep)
        if idx > 0:
            out = out[:idx]
    return out.strip()


def _split_terms(text: str) -> list[str]:
    return [t.strip() for t in _SPLIT_CHARS.split(text or "") if t.strip()]


def _usable_keywords(candidates: Iterable[str]) -> list[str]:
    """过滤噪音关键词（太短 / 纯标点 / 重复）。"""
    out: list[str] = []
    for raw in candidates:
        kw = (raw or "").strip()
        if len(kw) < MIN_KEYWORD_LEN:
            continue
        if kw.lower() not in {x.lower() for x in out}:
            out.append(kw)
    return out


def _phrase_keywords(phrase: str) -> list[str]:
    """短语 → 关键词候选：首个短语 + 按分隔符拆开的词（不生成 n-gram，避免噪音命中）。"""
    base = _lead_phrase(phrase)
    out: list[str] = []
    if base:
        out.append(base)
        out.extend(_split_terms(base))
    return out


#: 对象中文名常见的概括后缀（去掉后得到更短的通用称呼，如「报警事件」→「报警」）
_OBJECT_SUFFIXES = ("事件", "记录", "信息", "对象")


def _object_keywords(label: str, obj_id: str) -> list[str]:
    out = [label, obj_id]
    for suffix in _OBJECT_SUFFIXES:
        if label.endswith(suffix) and len(label) - len(suffix) >= 2:
            out.append(label[: -len(suffix)])
    return out


def _entity_prefixes(text: str) -> set[str]:
    """从文本里抽实体编号前缀（`EQ-0001` → `EQ`；`M-*` → `M`）。"""
    return set(re.findall(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9_]*)-(?:\*|\d|[A-Za-z0-9]*\d)", text or ""))


def _object_attr_vars(contract: Any) -> dict[str, dict[str, str]]:
    """`{object_id: {attr_id: attr_label}}`（用于约束变量归属）。"""
    out: dict[str, dict[str, str]] = {}
    for obj in getattr(contract, "objects", ()) or ():
        attrs: dict[str, str] = {}
        for attr in getattr(obj, "attributes", ()) or ():
            attrs[attr.id] = (attr.description or attr.id).strip()
        out[obj.id] = attrs
    return out


def _match_question_keywords(question_lower: str, keywords: Iterable[str]) -> list[str]:
    hits: list[str] = []
    for kw in keywords:
        if kw and kw.lower() in question_lower and kw not in hits:
            hits.append(kw)
    return hits


# ============================================================
# 纯函数：从契约解析
# ============================================================


def build_links(contract: Any, question: str) -> OntologyLinks:
    """从问题解析本体语义（纯函数，仅读契约对象）。"""
    q = (question or "").strip()
    if not q or contract is None:
        return OntologyLinks()
    q_lower = q.lower()

    mentions: list[OntologyMention] = []
    matched_attr_bare: set[str] = set()
    matched_action_ids: set[str] = set()
    expansion: list[str] = []

    # ---- 对象 ----
    for obj in getattr(contract, "objects", ()) or ():
        kws = _usable_keywords(_object_keywords(obj.label or "", obj.id))
        hits = _match_question_keywords(q_lower, kws)
        if hits:
            mentions.append(OntologyMention("object", obj.id, obj.label or obj.id, hits[0]))
            expansion.append(obj.label or obj.id)
        for attr in getattr(obj, "attributes", ()) or ():
            akws = _usable_keywords(
                [attr.id, _lead_phrase(attr.description or "")]
            )
            ahits = _match_question_keywords(q_lower, akws)
            if ahits:
                matched_attr_bare.add(attr.id)
                mentions.append(
                    OntologyMention("attribute", f"{obj.id}.{attr.id}", attr.id, ahits[0])
                )
                expansion.append(_lead_phrase(attr.description or "") or attr.id)

    # ---- 关系 ----
    for rel in getattr(contract, "relations", ()) or ():
        kws = _usable_keywords([rel.id, *_split_terms(rel.label or "")])
        hits = _match_question_keywords(q_lower, kws)
        if hits:
            mentions.append(OntologyMention("relation", rel.id, rel.label or rel.id, hits[0]))
            expansion.append(rel.label or rel.id)

    # ---- 动作 ----
    for act in getattr(contract, "actions", ()) or ():
        kws = _usable_keywords([act.id, *_split_terms(act.label or "")])
        hits = _match_question_keywords(q_lower, kws)
        if hits:
            matched_action_ids.add(act.id)
            mentions.append(OntologyMention("action", act.id, act.label or act.id, hits[0]))
            expansion.append(act.label or act.id)

    # ---- 约束 ----
    attr_owner = _object_attr_vars(contract)
    constraints: list[ConstraintHint] = []
    evidence: list[str] = []
    mech_refs: list[str] = []
    for con in getattr(contract, "constraints", ()) or ():
        scope_attrs = attr_owner.get(con.scope, {})
        m = _VAR_PATTERN.match(con.when or "")
        var = (m.group(1) if m else "").split(".")[-1]
        relevant = False
        if var and var in scope_attrs and var in matched_attr_bare:
            relevant = True
        if not relevant and con.id.lower() in q_lower:
            relevant = True
        if not relevant and con.evidence and con.evidence.lower() in q_lower:
            relevant = True
        effect_actions = set(getattr(con.effect, "forbid_actions", ()) or ()) | set(
            getattr(con.effect, "require_actions", ()) or ()
        )
        if not relevant and effect_actions & matched_action_ids:
            relevant = True
        if not relevant:
            continue
        constraints.append(
            ConstraintHint(
                id=con.id,
                scope=con.scope,
                when=con.when,
                severity=con.severity,
                message=con.message,
                evidence=con.evidence,
                mechanism_ref=con.mechanism_ref,
            )
        )
        if con.evidence and con.evidence not in evidence:
            evidence.append(con.evidence)
        if con.mechanism_ref and con.mechanism_ref not in mech_refs:
            mech_refs.append(con.mechanism_ref)
        if con.message:
            expansion.append(con.message)

    # ---- 对齐映射 ----
    question_prefixes = _entity_prefixes(q)
    alignments: list[AlignmentHint] = []
    for al in getattr(contract, "alignments", ()) or ():
        from_ref = getattr(al, "from_ref", "") or ""
        to_ref = getattr(al, "to_ref", "") or ""
        to_tail = to_ref.split(".")[-1]
        relevant = False
        if to_tail and to_tail in matched_attr_bare:
            relevant = True
        if not relevant and al.id.lower() in q_lower:
            relevant = True
        if not relevant:
            desc_kws = _usable_keywords([_lead_phrase(al.description or "")])
            if _match_question_keywords(q_lower, desc_kws):
                relevant = True
        if not relevant and question_prefixes:
            # 目标口径的编号前缀（从目标属性描述里现算，如「形如 EQ-0001」→ EQ）
            target_prefixes: set[str] = set()
            for obj in getattr(contract, "objects", ()) or ():
                if not to_ref.startswith(f"{obj.id}."):
                    continue
                attr_id = to_ref.split(".", 1)[1]
                for attr in getattr(obj, "attributes", ()) or ():
                    if attr.id == attr_id:
                        target_prefixes = _entity_prefixes(attr.description or "")
            # 对齐申明的「非目标口径」前缀（条件/描述里的 M-* 等，去掉目标前缀）
            declared = _entity_prefixes(
                " ".join([from_ref, al.condition or "", al.description or ""])
            )
            foreign = declared - target_prefixes
            if foreign & question_prefixes:
                relevant = True
        if not relevant:
            continue
        res = resolve_alignment(al)
        alignments.append(
            AlignmentHint(
                id=res.id,
                declared_type=res.declared_type,
                effective_type=res.effective_type,
                confidence=res.confidence,
                review=res.review,
                usable=res.usable,
                is_equivalent=res.is_equivalent,
                unverified=res.unverified,
                condition=res.condition,
                warning=warning_text(res),
            )
        )
        if res.condition:
            expansion.append(res.condition)

    # ---- 关键词扩展（去重 + 限额） ----
    terms: list[str] = []
    char_count = 0
    for raw in expansion:
        term = " ".join(str(raw).split())
        if not term or term.lower() in {t.lower() for t in terms}:
            continue
        if len(terms) >= MAX_EXPANSION_TERMS or char_count + len(term) > MAX_EXPANSION_CHARS:
            continue
        terms.append(term)
        char_count += len(term)

    # 去重 mentions（同一 id 可能命中多个关键词）
    seen_mentions: set[tuple[str, str]] = set()
    uniq_mentions: list[OntologyMention] = []
    for mention in mentions:
        key = (mention.kind, mention.id)
        if key in seen_mentions:
            continue
        seen_mentions.add(key)
        uniq_mentions.append(mention)

    return OntologyLinks(
        mentions=tuple(uniq_mentions),
        constraints=tuple(constraints),
        alignments=tuple(alignments),
        evidence=tuple(evidence),
        mechanism_refs=tuple(mech_refs),
        expansion_terms=tuple(terms),
    )


def resolve_question_links(question: str) -> OntologyLinks:
    """用当前包的激活契约解析问题（契约不可用 ⇒ 返回带 error 的空结果）。"""
    try:
        from app.ontology.service import get_contract_service

        contract = get_contract_service().bundle().contract
    except Exception as exc:  # noqa: BLE001 - 降级必须可见（写进 error 字段）
        logger.warning("[knowledge.ontology_link] 本体契约不可用: %s: %s", type(exc).__name__, exc)
        return OntologyLinks(error=f"{type(exc).__name__}: {exc}")
    return build_links(contract, question)


def relation_summary(contract: Any) -> list[str]:
    """契约关系语义摘要（给 `graph_query` 的 schema 提示：设备拓扑怎么走）。"""
    out: list[str] = []
    for rel in getattr(contract, "relations", ()) or ():
        label = rel.label or rel.id
        src = f" [{rel.source}]" if rel.source else ""
        line = f"- {rel.id}（{label}）: {rel.from_object} -> {rel.to_object}{src}"
        if rel.description:
            line += f" —— {rel.description}"
        out.append(line)
    return out


def relation_hints(contract: Any, entity_types: Mapping[str, str] | None = None) -> list[str]:
    """给图谱工具用的关系语义提示（对象 → 图谱标签，含拓扑遍历提示）。

    `entity_types`: `{object_id: kg_label}`（来自包 kg/schema.yaml 的 entity_types；
    映射不到对象时退回对象 id）。
    """
    mapping = dict(entity_types or {})
    out: list[str] = []
    for rel in getattr(contract, "relations", ()) or ():
        label = rel.label or rel.id
        src_type = mapping.get(rel.from_object, rel.from_object)
        dst_type = mapping.get(rel.to_object, rel.to_object)
        kg_rel = ""
        source = rel.source or ""
        if source.startswith("kg:"):
            kg_rel = source.split(":", 1)[1].strip()
        arrow = f"-[:{kg_rel}]->" if kg_rel else "->"
        line = f"- {rel.id}（{label}）: (:{src_type}){arrow}(:{dst_type})"
        if rel.description:
            line += f" —— {rel.description}"
        if kg_rel and rel.from_object == rel.to_object:
            line += f"；同类型上下游可用变长关系 [*1..2]（如 (:{src_type})-[:{kg_rel}*1..2]->(:{dst_type})）"
        out.append(line)
    return out


def active_relation_hints(entity_types: Mapping[str, str] | None = None) -> tuple[list[str], str]:
    """用激活契约生成图谱关系提示；返回 `(lines, error)`。"""
    try:
        from app.ontology.service import get_contract_service

        contract = get_contract_service().bundle().contract
    except Exception as exc:  # noqa: BLE001
        return [], f"{type(exc).__name__}: {exc}"
    return relation_hints(contract, entity_types), ""


def active_relation_summary() -> tuple[list[str], str]:
    """用激活契约生成关系摘要；返回 `(lines, error)`。"""
    try:
        from app.ontology.service import get_contract_service

        contract = get_contract_service().bundle().contract
    except Exception as exc:  # noqa: BLE001
        return [], f"{type(exc).__name__}: {exc}"
    return relation_summary(contract), ""


def evidence_for_mechanisms(links: OntologyLinks) -> list[str]:
    """本结果里可被引用的证据编号（去重保序）。"""
    out: list[str] = []
    for ev in links.evidence:
        if ev and ev not in out:
            out.append(ev)
    return out


def links_from_dict(payload: Mapping[str, Any] | None) -> dict[str, list[str]]:
    """从 `retrieval_results["ontology"]` 里取证据 / 机制引用（供上层出口校验用）。"""
    if not isinstance(payload, Mapping):
        return {"evidence": [], "mechanism_refs": [], "alignment_ids": []}
    return {
        "evidence": [str(x) for x in (payload.get("evidence") or []) if str(x).strip()],
        "mechanism_refs": [
            str(x) for x in (payload.get("mechanism_refs") or []) if str(x).strip()
        ],
        "alignment_ids": [
            str(a.get("id"))
            for a in (payload.get("alignments") or [])
            if isinstance(a, Mapping) and a.get("id")
        ],
    }
