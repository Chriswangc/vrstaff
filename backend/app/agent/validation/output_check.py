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
       缺失 ⇒ 追加确定性「待确认」降级措辞并记 `verification_failed`；
     · 新增（质量闭环 M1-a）：**证据编号核对** —— 答案里引用的规程 / 手册 / 案例
       编号及其章节必须在包知识文档里有出处，否则追加「证据核对声明」
       （判据见 `evidence_check.py`，与黄金集数据校验同一份实现）；
     · 新增（质量闭环 M1-b）：**执行声明核对** —— 答案把非 READ 的动作说成「已执行」，
       但总线结论 / 账本里没有真实执行记录 ⇒ 追加「更正」并记 `claimed_unexecuted_action`。
  2. ⭐ 领域无关：单位、动作标签、阈值、条款、机理 id、证据编号全部来自包与契约，
     本模块不硬编码任何领域字面量。
  3. 幂等：重复校验不会重复追加同一段文案。

运行方式:
  from app.agent.validation.output_check import check_output
  r = check_output(answer, pack=pack, question=question, state=state)
================================================================
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from app.agent.validation.evidence_check import REASON_UNAVAILABLE, check_evidence, known_evidence
from app.packs.models import Pack

logger = logging.getLogger(__name__)

#: 通用数据核对声明（包未声明对应条款时的兜底文案，领域无关）
GENERIC_DATA_NOTICE = (
    "数据核对声明：以上数值或结论缺少系统记录/规则依据支撑，请人工复核后再用于处置决策。"
)
#: 高风险结论缺少证据时的降级措辞
PENDING_CONFIRM_TEXT = (
    "【待确认】上述涉及高风险操作的结论缺少规则或来源证据编号，处置前须由人工复核确认。"
)
#: 证据编号在包知识文档里找不到出处时的核对声明（{codes} = 去重后的编号列表）
UNVERIFIED_EVIDENCE_TEXT = (
    "证据核对声明：标注为 {codes} 的依据未在当前知识库中找到对应原文或章节，"
    "请人工核实来源后再用于处置决策。"
)
#: 答案把「建议」说成「已执行」时的确定性更正（{label} = 动作标签，{actual} = 实际状态）
CLAIM_CORRECTION_TEXT = (
    "【更正】{label}：系统本轮未执行该操作（{actual}），以上仅为建议；"
    "实际执行须经有权限人员审批确认。"
)
#: 本轮该工具最近一次的总线状态 ⇒ 更正文案里的「实际」
_ACTION_STATUS_TEXT = {
    "INTERLOCKED": "已被联锁拒绝",
    "DENIED": "已被约束或权限拒绝",
    "REJECTED": "已被审批拒绝",
    "PENDING_APPROVAL": "正在等待人工审批",
    "FAILED": "已发起但执行失败",
}
_ACTUAL_DEFAULT = "未发起"

#: 执行声明模式（领域中性；`{term}` = 动作标签 / 动作 id，由调用方注入后转义）
#:   前置式：已(为您)执行 / 完成 / 提交 … <动作>
#:   后置式：<动作>(指令/操作) 已执行 / 完成 / 生效 …
#:   简式  ：已为您 <动作>
#: ⚠️ 全部要求出现「已 / 已经 / 成功 / 顺利」这类**完成态**词 ——
#:    「建议执行 X」「X 需要审批」「尚未 X」「不要 X」都不得命中。
_CLAIM_PATTERNS = (
    r"(?:已经?|已|成功|顺利)(?:为您|帮您|给您)?(?:执行|完成|提交|下发|创建|办妥)了?"
    r"\s*(?:「|“|【)?\s*{term}",
    r"{term}\s*(?:指令|操作|动作)?\s*(?:已经?|现已|已)(?:被)?(?:执行|完成|提交|下发|生效|成功)",
    r"(?:已|已经)(?:为您|帮您)\s*{term}",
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


# ============================================================
# 执行声明核对（质量闭环 M1-b）
# ============================================================


def risky_actions(pack: Pack) -> list[dict]:
    """绑定了本体动作、且该动作**不是 READ 档**的领域工具。

    返回: `[{tool: 内核里的工具名, raw_tool: 账本里的工具名, action_id, label}]`。
    ⚠️ 契约不可用 / 动作不在契约里 ⇒ 按最严处理：只要绑了 action 就算高风险
       （缺省宽松 = 静默放过越权声明）。
    """
    contract = _contract_for(pack)
    out: list[dict] = []
    for server in getattr(pack, "mcp_servers", ()) or ():
        for decl in getattr(server, "tools", ()) or ():
            action_id = str(getattr(decl, "action", "") or "").strip()
            if not action_id:
                continue
            risk = ""
            label = ""
            if contract is not None:
                action = contract.action(action_id)
                if action is not None:
                    risk = str(getattr(action, "risk", "") or "").upper()
                    label = str(getattr(action, "label", "") or "").strip()
            if risk == "READ":
                continue
            out.append(
                {
                    "tool": f"mcp_{server.id}_{decl.name}",
                    "raw_tool": str(decl.name),
                    "action_id": action_id,
                    "label": label or action_id,
                }
            )
    return out


def executed_tools(state: Mapping[str, Any] | None, pack: Pack) -> tuple[set[str], bool]:
    """(真实执行了的**账本工具名**集合, 账本查询是否失败)。

    来源 ① 本轮 `tool_events` 里 `action_status == "EXECUTED"`（工具节点写入）；
    来源 ② 会话 / 任务账本里 EXECUTED 的行 —— 主管转述子智能体上一轮真做过的写动作时，
       ① 看不到，靠 ② 才不会把真事说成假话。
    ⚠️ ② 失败不阻断答案，但要**可见**（返回 True），且**不**扩大集合。
    """
    raw_of = {item["tool"]: item["raw_tool"] for item in risky_actions(pack)}
    executed: set[str] = set()
    for event in (state or {}).get("tool_events") or []:
        if not isinstance(event, Mapping) or event.get("action_status") != "EXECUTED":
            continue
        name = str(event.get("name") or "")
        executed.add(raw_of.get(name, name))
    lookup_failed = False
    task_ids: list[str] = []
    conversation_id = str((state or {}).get("conversation_id") or "")
    if conversation_id and conversation_id != "unknown":
        task_ids.append(f"conversation:{conversation_id}")
    task_id = str((state or {}).get("task_id") or "")
    if task_id:
        task_ids.append(task_id)
    if task_ids:
        try:
            from app.agent.tasks import repo

            for task_id in task_ids:
                for row in repo.list_actions(task_id=task_id):
                    if (row.get("status") or "") == "EXECUTED":
                        executed.add(str(row.get("tool_name") or ""))
        except Exception as exc:  # noqa: BLE001 - 账本读不到要可见, 不能让答案出不去
            logger.warning("[output_check] 账本查询失败: %s: %s", type(exc).__name__, exc)
            lookup_failed = True
    return executed, lookup_failed


def _latest_action_status(state: Mapping[str, Any] | None) -> dict[str, str]:
    """本轮每个工具最近一次的总线状态（同名工具连调多次 ⇒ 以后面的为准）。"""
    out: dict[str, str] = {}
    for event in (state or {}).get("tool_events") or []:
        if isinstance(event, Mapping) and event.get("action_status"):
            out[str(event.get("name") or "")] = str(event["action_status"])
    return out


@lru_cache(maxsize=256)
def _claim_matchers(term: str) -> tuple[re.Pattern[str], ...]:
    escaped = re.escape(term)
    return tuple(re.compile(p.format(term=escaped)) for p in _CLAIM_PATTERNS)


#: 分句符：声明所在的「小句」= 上一个分句符之后
_CLAUSE_SPLIT_RE = re.compile(r"[。！？；!?;\n，,;：:]")
#: 小句里出现这些词 ⇒ 那是对条件 / 否定的讨论，不是执行声明（「如果已执行 X，请复核」）
_SCOPE_MARKERS = (
    "如果",
    "若",
    "假如",
    "假设",
    "一旦",
    "尚未",
    "并未",
    "没有",
    "未曾",
    "不是",
    "并非",
    "无需",
    "无须",
    "不得",
    "不应",
    "不必",
    "不要",
    "不能",
    "不宜",
)
#: 标签里的同义分隔（`升负荷 / 启动运行` ⇒ 两个词都算这个动作）
_LABEL_ALT_SPLIT_RE = re.compile(r"[/／|｜]")


def _label_terms(item: Mapping[str, Any]) -> tuple[str, ...]:
    """一个动作的声明用词：标签（按同义分隔拆开）+ 动作 id。"""
    terms = [
        t.strip() for t in _LABEL_ALT_SPLIT_RE.split(str(item.get("label") or "")) if t.strip()
    ]
    action_id = str(item.get("action_id") or "").strip()
    if action_id and action_id not in terms:
        terms.append(action_id)
    return tuple(terms)


def _in_conditional_or_negated(text: str, start: int) -> bool:
    """声明所在的小句里有没有条件 / 否定词。"""
    clause_start = 0
    for match in _CLAUSE_SPLIT_RE.finditer(text, 0, start):
        clause_start = match.end()
    clause = text[clause_start:start]
    return any(marker in clause for marker in _SCOPE_MARKERS)


def _find_claim(text: str, item: Mapping[str, Any]) -> re.Match[str] | None:
    """答案里有没有把这个动作说成「已执行」；命中就返回最早的那处（跳过条件 / 否定小句）。"""
    found: list[re.Match[str]] = []
    for term in _label_terms(item):
        for pattern in _claim_matchers(term):
            found.extend(
                m for m in pattern.finditer(text) if not _in_conditional_or_negated(text, m.start())
            )
    return min(found, key=lambda m: m.start()) if found else None


#: 系统确定性追加的文案（更正 / 证据核对声明）—— 不是模型写的，扫声明时要剔掉
_SYSTEM_TEXT_RES = (
    re.compile(r"【更正】[^\n]*?审批确认。"),
    re.compile(r"证据核对声明：标注为 [^\n]*?处置决策。"),
)


def _scan_text(text: str, pack: Pack) -> str:
    """只扫**模型写的正文**：剔掉系统确定性追加的条款与更正（它们不是模型的声明）。

    ⚠️ 为什么必须剔：合规层在本校验之前就把常驻条款补进了答案；某条条款若写着
       「成功执行 X 后须复核」，不剔就会把自己补的条款当成模型的「已执行」声明。
    """
    body = text or ""
    for pattern in _SYSTEM_TEXT_RES:
        body = pattern.sub(" ", body)
    for fixed in (GENERIC_DATA_NOTICE, PENDING_CONFIRM_TEXT):
        body = body.replace(fixed, " ")
    for notice in getattr(pack.safety, "notices", ()) or ():
        notice_text = (getattr(notice, "text", "") or "").strip()
        if notice_text:
            body = body.replace(notice_text, " ")
    return body


def _explained_by_executed(
    match: re.Match[str], text: str, executed_labels: tuple[str, ...]
) -> bool:
    """命中的那段与一个**本轮真执行了**的动作标签重叠 ⇒ 说的是那个动作，不是过度声明。"""
    for label in executed_labels:
        if not label:
            continue
        for occ in re.finditer(re.escape(label), text):
            if occ.start() < match.end() and occ.end() > match.start():
                return True
    return False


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
        "evidence_applicable": False,
        "evidence_ids_checked": 0,
        "unknown_evidence": [],
        "claimed_unexecuted": [],
        "ledger_lookup_failed": False,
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

    # ---- 5. 证据编号核对（规程 / 手册 / 案例编号及其章节必须在包里有出处）----
    #   判据拿不到（包没有知识文档 / 读不到）⇒ applicable=False 并把原因写进 checks ——
    #   不是绿。失败不阻断答案，但必须可见、必须降级措辞。
    try:
        docs = known_evidence(pack)
    except Exception as exc:  # noqa: BLE001 - 判据拿不到要可见, 不能让答案出不去
        logger.warning("[output_check] 证据编号集合读取失败: %s: %s", type(exc).__name__, exc)
        docs = {}
        checks["evidence_reason"] = REASON_UNAVAILABLE
    evidence = check_evidence(text, docs)
    checks["evidence_applicable"] = evidence.applicable
    if not evidence.applicable and "evidence_reason" not in checks:
        checks["evidence_reason"] = evidence.reason
    checks["evidence_ids_checked"] = len(evidence.checked)
    checks["unknown_evidence"] = [*evidence.unknown_codes, *evidence.unknown_sections]
    if evidence.unknown_codes:
        failures.append({"id": "unknown_evidence", "items": evidence.unknown_codes})
    if evidence.unknown_sections:
        failures.append({"id": "unverified_section", "items": evidence.unknown_sections})
    if evidence.failed:
        text = _append(
            text, UNVERIFIED_EVIDENCE_TEXT.format(codes="、".join(checks["unknown_evidence"]))
        )

    # ---- 6. 执行声明核对（「建议」不得说成「已执行」；真相源 = 总线结论 / 账本）----
    #   只对非 READ 的领域动作生效；只抓**过度声明**（说做了但没做），
    #   「建议执行 X」这类保守表述永不命中 ⇒ 误报方向是 fail-safe。
    risky = risky_actions(pack)
    claimed: list[dict] = []
    if risky:
        executed, lookup_failed = executed_tools(state, pack)
        checks["ledger_lookup_failed"] = lookup_failed
        latest_status = _latest_action_status(state)
        scan_text = _scan_text(text, pack)
        executed_labels = tuple(
            item["label"] for item in risky if item["raw_tool"] in executed and item["label"]
        )
        for item in risky:
            if item["raw_tool"] in executed:
                continue
            claim = _find_claim(scan_text, item)
            if claim is None or _explained_by_executed(claim, scan_text, executed_labels):
                continue
            status = latest_status.get(item["tool"], "")
            actual = _ACTION_STATUS_TEXT.get(status, _ACTUAL_DEFAULT)
            record = {
                "tool": item["raw_tool"],
                "action_id": item["action_id"],
                "evidence": claim.group(0),
                "action_status": status,
            }
            claimed.append(record)
            failures.append({"id": "claimed_unexecuted_action", **record})
            text = _append(text, CLAIM_CORRECTION_TEXT.format(label=item["label"], actual=actual))
        if claimed:
            downgraded = True
    checks["claimed_unexecuted"] = claimed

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
