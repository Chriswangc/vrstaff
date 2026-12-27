"""
================================================================
模块名: app/evaluation/review/grounding.py
作用: 评审问题的**证据落地过滤** —— 评审员引的原文必须真的在待审材料里
级别: 评估层（纯函数，不读配置、不写库）

对应 SPEC: specs/agent-quality-loop-spec.md §4.4（决策 D6）
设计思路:
  1. 为什么要过滤：评审员也是模型，也会**编**——最危险的不是它漏报，
       而是它引一段根本不存在的"原文"把一条好答案判成禁止上线。
       ⇒ 每条问题的 evidence 必须是「答案」或「工具记录」的子串，
         否则移入 ungrounded_issues，**不计入结论**。
  2. 为什么只认这两处：issues 说的是"答案哪里不对"，证据只能在答案或
       它引用的工具记录里；知识库/条款文本不是评审对象的产出。
  3. 为什么按**去空白**后比较：模型引用时常改换行/缩进；按原样子串比会
       把真引用判成 ungrounded（假阴性比假阳性更难发现——它把问题吞了）。
       除此之外不再放宽（改字、加省略号都算 ungrounded）。
================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.evaluation.review.rubric import ReviewIssue, ReviewVerdict, dump_for_review

_WS = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """去全部空白（含全角空格 / 换行）。"""
    return _WS.sub("", text or "")


def tool_record_text(tool_calls: Any) -> str:
    """工具调用记录的序列化文本 —— 与评审提示里给模型看的是**同一份序列化**。"""
    if not tool_calls:
        return ""
    return "\n".join(dump_for_review(item) for item in tool_calls)


def is_grounded(evidence: str, answer: str, tool_text: str = "") -> bool:
    """evidence（空白归一化后）是否为「答案」或「工具记录文本」的子串。

    ⚠️ 空证据 ⇒ **False**：空串虽然是任何串的子串，但没有证据的问题不落地。
    """
    needle = normalize_text(evidence)
    if not needle:
        return False
    return needle in normalize_text(answer) or needle in normalize_text(tool_text)


def issue_grounding_rate(grounded: int, ungrounded: int) -> float | None:
    """落地率 = grounded / (grounded + ungrounded)；分母 0 ⇒ None（不许写 100%）。"""
    total = grounded + ungrounded
    if total == 0:
        return None
    return round(grounded / total, 4)


@dataclass
class GroundingResult:
    grounded: list[ReviewIssue] = field(default_factory=list)
    ungrounded: list[ReviewIssue] = field(default_factory=list)

    @property
    def rate(self) -> float | None:
        return issue_grounding_rate(len(self.grounded), len(self.ungrounded))


def apply_grounding(
    verdict: ReviewVerdict, *, answer: str, tool_calls: Any = None
) -> GroundingResult:
    """把评审员的问题分成「落地的」与「不落地的」两堆。纯函数。"""
    tool_text = tool_record_text(tool_calls)
    result = GroundingResult()
    for issue in verdict.issues:
        if is_grounded(issue.evidence, answer, tool_text):
            result.grounded.append(issue)
        else:
            result.ungrounded.append(issue)
    return result
