"""
================================================================
模块名: app/agent/validation/output_check.py
作用: 答案出口确定性校验（safety 节点内、唯一出口处）
级别: L4 · 智能体层（验证系统第二处）
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.6.2 / S4
================================================================

设计思路:
  1. ⭐ 全程**确定性规则**，不调 LLM：
     · 既有：常驻条款补齐 / 脱敏 / 保密 / `[n]` 引用合法性（由合规层与这里共同保证）；
     · 新增：数值断言与工具结果/契约阈值交叉核对（找不到依据 ⇒ 追加
       「数据核对声明」并记 `verification_failed`）；
     · 新增：高风险结论（契约里非 READ 档动作的标签/动作 id 出现在答案里）
       必须带规则或来源证据编号（`[n]` / 约束 id / 证据编号 / 机理 id），
       缺失 ⇒ 追加确定性「待确认」降级措辞并记 `verification_failed`。
  2. ⭐ 领域无关：单位、动作标签、阈值、条款、机理 id 全部来自包与契约，
     本模块不硬编码任何领域字面量。
  3. 幂等：重复校验不会重复追加同一段文案。

运行方式:
  from app.agent.validation.output_check import check_output
  r = check_output(answer, pack=pack, question=question, state=state)
================================================================
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.packs.models import Pack

#: 通用数据核对声明（包未声明对应条款时的兜底文案，领域无关）
GENERIC_DATA_NOTICE = (
    "数据核对声明：以上数值或结论缺少系统记录/规则依据支撑，请人工复核后再用于处置决策。"
)
#: 高风险结论缺少证据时的降级措辞
PENDING_CONFIRM_TEXT = (
    "【待确认】上述涉及高风险操作的结论缺少规则或来源证据编号，处置前须由人工复核确认。"
)

_CITE_RE = re.compile(r"\[(\d+)\]")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


@dataclass
class OutputCheckResult:
    """出口校验结果。"""

    ok: bool
    answer: str
    checks: dict = field(default_factory=dict)
    failures: list[dict] = field(default_factory=list)
    added_notice_id: str = ""
    notice_text: str = ""
    downgraded: bool = False

    @property
    def verification_failed(self) -> bool:
        return bool(self.failures)


def _contract_for(pack: Pack):
    try:
        from app.ontology import loader

        return loader.get_bundle(getattr(pack, "root", None)).contract
    except Exception:  # noqa: BLE001 - 契约不可用不阻断问答出口
        return None


def _append(answer: str, text: str) -> str:
    body = text.strip()
    if not body or body in answer:
        return answer
    return answer.rstrip() + "\n\n" + body


def _tool_texts(state: Mapping[str, Any] | None) -> str:
    """本次运行全部工具结果文本（ToolMessage 正文）。"""
    parts: list[str] = []
    for msg in list((state or {}).get("messages") or []):
        if getattr(msg, "type", "") == "tool":
            content = getattr(msg, "content", "")
            parts.append(content if isinstance(content, str) else str(content))
    return "\n".join(parts)


def _units_of(contract) -> list[str]:
    units: set[str] = set()
    if contract is None:
        return []
    for obj in getattr(contract, "objects", ()) or ():
        for attr in getattr(obj, "attributes", ()) or ():
            unit = str(getattr(attr, "unit", "") or "").strip()
            if unit:
                units.add(unit)
    return sorted(units, key=len, reverse=True)


def _threshold_numbers(contract) -> set[float]:
    out: set[float] = set()
    if contract is None:
        return out
    for spec in getattr(contract, "constraints", ()) or ():
        for m in _NUM_RE.findall(str(getattr(spec, "when", "") or "")):
            try:
                out.add(float(m))
            except ValueError:
                pass
    return out


def _pick_data_notice(pack: Pack, question: str, answer: str):
    """选要追加的条件条款：优先 keywords 命中本轮问答的，其次第一条非常驻条款。

    没有任何非常驻条款 ⇒ None（由调用方用通用核对声明兜底）。
    """
    notices = [
        n
        for n in (getattr(pack.safety, "notices", ()) or ())
        if not getattr(n, "always", False)
    ]
    if not notices:
        return None
    haystack = f"{question or ''}\n{answer or ''}"
    for notice in notices:
        keywords = [str(k) for k in (getattr(notice, "keywords", ()) or ()) if str(k)]
        if keywords and any(k in haystack for k in keywords):
            return notice
    return notices[0]


def _evidence_tokens(contract) -> tuple[list[str], list[str]]:
    """(约束/机理/证据编号清单, 高风险动作标签与 id 清单)。"""
    evidence: list[str] = []
    risky_terms: list[str] = []
    if contract is None:
        return evidence, risky_terms
    for spec in getattr(contract, "constraints", ()) or ():
        cid = str(getattr(spec, "id", "") or "")
        if cid:
            evidence.append(cid)
        ev = str(getattr(spec, "evidence", "") or "").strip()
        if ev:
            evidence.append(ev)
        mech = str(getattr(spec, "mechanism_ref", "") or "").strip()
        if mech:
            evidence.append(mech)
    for action in getattr(contract, "actions", ()) or ():
        if str(getattr(action, "risk", "") or "READ").upper() == "READ":
            continue
        aid = str(getattr(action, "id", "") or "")
        if aid:
            risky_terms.append(aid)
        label = str(getattr(action, "label", "") or "").strip()
        if label:
            risky_terms.append(label)
    return evidence, risky_terms


def check_output(
    answer: str,
    *,
    pack: Pack,
    question: str = "",
    state: Mapping[str, Any] | None = None,
    contract: Any = None,
) -> OutputCheckResult:
    """对出口答案做确定性校验（不修改入参，返回可能补过措辞的答案）。"""
    text = answer or ""
    failures: list[dict] = []
    checks: dict[str, Any] = {
        "citation_checked": 0,
        "numeric_claims": 0,
        "numeric_mismatch": 0,
        "missing_rule_evidence": False,
        "verification_failed": False,
    }
    added_notice_id = ""
    notice_text = ""
    downgraded = False

    loaded = contract if contract is not None else _contract_for(pack)

    # ---- 1. `[n]` 引用编号合法性 ----
    retrieval = (state or {}).get("retrieval_results") or {}
    entries = retrieval.get("entries") if isinstance(retrieval, dict) else None
    known_indices: set[int] = set()
    for e in entries or []:
        if isinstance(e, dict) and e.get("index") is not None:
            try:
                known_indices.add(int(e["index"]))
            except (TypeError, ValueError):
                pass
    cited = sorted({int(m) for m in _CITE_RE.findall(text)})
    checks["citation_checked"] = len(cited)
    invalid_cites = [i for i in cited if i not in known_indices]
    if invalid_cites:
        failures.append({"id": "invalid_citation", "indices": invalid_cites})

    # ---- 2. 常驻条款不得缺失（合规层已确定性补齐；这里做出口复核） ----
    for notice in getattr(pack.safety, "always_notices", ()) or ():
        body = (notice.text or "").strip()
        if body and body not in text:
            failures.append({"id": f"missing_notice:{notice.id}"})

    # ---- 3. 数值断言交叉核对（工具结果 + 契约阈值） ----
    units = _units_of(loaded)
    if units:
        # ⚠️ 单位必须**捕获**（两个分组）—— 只捕获数值时 `findall` 返回字符串列表，
        #   `for raw, _unit in ...` 会对字符串逐字符解包 ⇒ ValueError。
        pattern = re.compile(
            r"(-?\d+(?:\.\d+)?)\s*(" + "|".join(re.escape(u) for u in units) + r")"
        )
        known_numbers = _threshold_numbers(loaded)
        tool_text = _tool_texts(state)
        for raw in _NUM_RE.findall(tool_text):
            try:
                known_numbers.add(float(raw))
            except ValueError:
                pass
        for raw, _unit in pattern.findall(text):
            checks["numeric_claims"] += 1
            try:
                value = float(raw)
            except ValueError:
                continue
            if not any(abs(value - k) < 0.05 for k in known_numbers):
                checks["numeric_mismatch"] += 1
                failures.append({"id": "numeric_mismatch", "claim": raw})
        if checks["numeric_mismatch"]:
            # 追加确定性数据核对声明：按本轮问答命中关键词选条件条款（领域无关），
            # 无命中时回退第一条非常驻条款；一条都没有 ⇒ 通用兜底声明。
            notice = _pick_data_notice(pack, question, text)
            if notice is not None:
                if (notice.text or "").strip() not in text:
                    text = _append(text, notice.text)
                    added_notice_id = notice.id
                    notice_text = notice.text
            elif GENERIC_DATA_NOTICE not in text:
                text = _append(text, GENERIC_DATA_NOTICE)
                notice_text = GENERIC_DATA_NOTICE

    # ---- 4. 高风险结论必须带规则/来源证据编号 ----
    evidence_tokens, risky_terms = _evidence_tokens(loaded)
    if risky_terms:
        hit_terms = [t for t in risky_terms if t and t in text]
        if hit_terms:
            has_citation = bool(cited)
            has_evidence = any(tok and tok in text for tok in evidence_tokens)
            if not has_citation and not has_evidence:
                checks["missing_rule_evidence"] = True
                failures.append(
                    {"id": "missing_rule_evidence", "terms": hit_terms[:5]}
                )
                downgraded = True
                text = _append(text, PENDING_CONFIRM_TEXT)

    checks["verification_failed"] = bool(failures)
    return OutputCheckResult(
        ok=not failures,
        answer=text,
        checks=checks,
        failures=failures,
        added_notice_id=added_notice_id,
        notice_text=notice_text,
        downgraded=downgraded,
    )
