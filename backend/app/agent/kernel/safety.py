"""
================================================================
模块名: app/agent/kernel/safety.py
作用: **随包的合规层**（提示条款 / 脱敏 / 保密 / 转人工）
================================================================
设计思路:
  1. ⭐ 这是**承重墙**："每条对外答案必过合规层"。
     内核的拓扑保证它：agent 节点只有一条出路 —— safety 节点（规约决策 5）。
     ⭐ 而"每条对外答案都带常驻条款"是**内容判定**（按条款文本在不在答案里），
       不是"标志位判定" —— 标志的作用域是整轮，答案的作用域是每一条，
       用标志把门必然漏（这正是旧实现踩过的坑）。

  2. ⭐ **两层保证**（规约决策 19）：
     · 常驻条款：合规层**确定性保证**每条答案都带（缺失就补）。
     · 条件条款：系统提示里写自然语言条件（期望模型自己附），
       合规层再做**关键词兜底**（命中 keywords 而条款缺失时补上）。

  3. ⭐ 幂等：同一段文本重复过闸**不重复加**（按内容判定）。
     判据是"条款全文是否已在答案里"，不是"这轮加过没有"。

  4. ⚠️ 顺序有讲究：**先脱敏，后加条款**。
     反过来的话，条款文案本身可能被脱敏规则命中（"身份证"三个字命中身份证规则？）
     —— 或者更糟：脱敏后的正文里再出现条款，等于把"已脱敏"这件事说两遍。
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.packs.models import Pack
from app.packs.redaction import CompiledRules, compile_rules


@dataclass
class ComplianceResult:
    """合规层处理结果。"""

    answer: str
    checks: dict = field(default_factory=dict)
    #: 本轮由合规层**补上**（模型没写）的条款 id。
    added_notice_ids: list[str] = field(default_factory=list)
    #: 是否应该转人工。
    should_transfer: bool = False
    #: 转人工的受理组 id（来自包）。
    transfer_group: str = ""
    #: 本轮是否"没解决"（连续未解决计数要 +1）。
    unresolved: bool = False


def _contains(answer: str, text: str) -> bool:
    """条款文本是否已在答案里（幂等判据）。

    ⭐ 用 **strip 后的子串**判定：条款文本在包里是带缩进的多行文本，
      模型写出来时可能去了首尾空白 —— 不 strip 就会判定成"没带"，
      于是每次过闸都追加一遍（答案是"同一段话出现 N 次"）。
    """
    needle = text.strip()
    if not needle:
        return False
    return needle in answer


def contains_notice(answer: str, text: str) -> bool:
    """⭐ **公开**的条款文本判定（评估层与合规层同款语义，单一真相源）。

    ⚠️ 为什么要有这个公开入口：评估层（`app/evaluation/pack_golden.py`）
       要判"这条答案带没带某条条款" —— 若它自己写一份判据（严格相等 /
       不 strip），就会出现"合规层认为带了、评估层认为没带"⇒ 门禁恒红，
       而根因藏在两个文件的措辞差异里。
       ⇒ 判据只有一份，两个消费方都从这里取。

    读取方：`app/evaluation/pack_golden.py`。
    """
    return _contains(answer, text)


def _append(answer: str, text: str) -> str:
    """把一段文本追加到答案末尾（保持可读的分隔）。"""
    body = text.strip()
    if not body:
        return answer
    if not answer.strip():
        return body
    return answer.rstrip() + "\n\n" + body


def apply_compliance(
    answer: str,
    *,
    pack: Pack,
    question: str = "",
    transfer_requested: bool = False,
    transfer_group: str = "",
    compiled_rules: CompiledRules | None = None,
) -> ComplianceResult:
    """跑一遍合规层。

    :param answer: 上游产出的答案正文
    :param pack: 当前领域包（条款/脱敏/转人工/保密都在包里）
    :param question: 本轮用户问题（关键词兜底时一起匹配）
    :param transfer_requested: 模型是否调用了 `transfer_to_human`
    :param transfer_group: 模型指定的受理组 id
    :param compiled_rules: 预编译的脱敏规则（启动期编译一次，避免每轮重编译）
    """
    result = ComplianceResult(answer=answer)
    checks: dict = {
        "notice_added": False,
        "sensitive_masked": False,
        "confidential_notice_added": False,
        "should_transfer": False,
        "added_notice_ids": [],
    }
    text = answer or ""
    safety = pack.safety

    # ---- 1. 脱敏（先于加条款）----
    rules = compiled_rules if compiled_rules is not None else compile_rules(safety.redaction.rules)
    masked = rules.apply(text)
    if masked != text:
        text = masked
        checks["sensitive_masked"] = True

    # ⭐⭐ **上游答案正文**（脱敏后、加条款前）—— 「本轮是否没解决」只看它。
    #   为什么不能看最终 text：合规层自己补的**常驻条款**里就带着
    #   「请联系运维」（it_support 包原文），而同一个包的
    #   `unresolved_keywords` 里也有「联系运维」——
    #   ⇒ 先加条款再判未解决 ⇒ **每一条正常答案都被记成"没解决"**，
    #   连续未解决计数只增不减，转人工阈值因此形同虚设。
    #   语义上也应该是「**答案自己**说没答上来」，而不是「我们补的板子说没答上来」。
    body = text

    # ---- 2. 脱敏说明（包声明的条款）----
    notice_id = safety.redaction.notice_id
    if checks["sensitive_masked"] and notice_id:
        notice = next((n for n in safety.notices if n.id == notice_id), None)
        if notice and not _contains(text, notice.text):
            text = _append(text, notice.text)
            result.added_notice_ids.append(notice.id)
            checks["notice_added"] = True

    # ---- 3. 保密提示 ----
    if safety.confidential and safety.confidential_notice:
        if any(kw in text for kw in safety.confidential):
            if not _contains(text, safety.confidential_notice):
                text = _append(text, safety.confidential_notice)
                checks["confidential_notice_added"] = True

    # ---- 4. 常驻条款（确定性保证）----
    for notice in safety.always_notices:
        if not _contains(text, notice.text):
            text = _append(text, notice.text)
            result.added_notice_ids.append(notice.id)
            checks["notice_added"] = True

    # ---- 5. 条件条款（关键词兜底）----
    haystack = f"{question}\n{text}"
    for notice in safety.conditional_notices:
        if not notice.keywords:
            continue
        if not any(kw in haystack for kw in notice.keywords):
            continue
        if _contains(text, notice.text):
            continue
        text = _append(text, notice.text)
        result.added_notice_ids.append(notice.id)
        checks["notice_added"] = True

    # ---- 6. 转人工 ----
    # 明确的转人工请求（关键词兜底）或模型调用了 transfer_to_human。
    transfer = safety.transfer
    request_hit = bool(transfer.keywords) and any(kw in question for kw in transfer.keywords)
    if transfer_requested or request_hit:
        if transfer.handoff_text and not _contains(text, transfer.handoff_text):
            text = _append(text, transfer.handoff_text)
        checks["should_transfer"] = True
        result.should_transfer = True
        result.transfer_group = transfer_group or _default_group(transfer)

    # ---- 7. 本轮是否"没解决"（连续未解决计数）----
    # ⚠️ 只在**有答案**时判定：上游没给答案是系统故障，不是"用户的问题解决了"。
    # ⚠️ 只看**上游正文**（`body`）：见上面 `body` 的注释 ——
    #   拿加了条款的 text 判 ⇒ 合规层自己的免责声明会把每条答案都变成"未解决"。
    if body.strip() and transfer.unresolved_keywords:
        if any(kw in body for kw in transfer.unresolved_keywords):
            result.unresolved = True

    result.answer = text
    result.checks = checks
    return result


def _default_group(transfer) -> str:
    """默认受理组（包声明的第一个）。"""
    if transfer.groups:
        return transfer.groups[0].id
    return ""
