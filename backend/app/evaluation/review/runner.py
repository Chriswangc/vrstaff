"""
================================================================
模块名: app/evaluation/review/runner.py
作用: 独立评审套件的**逻辑**（逐条评审 → 证据落地 → 结论策略 → 门禁 → 聚合）
级别: 评估层（纯逻辑；模型与包由调用方注入）

对应 SPEC: specs/agent-quality-loop-spec.md §4.4（决策 D6 / D7 / D8）
设计思路:
  1. 为什么逐条 try/except 并把失败记成 review_error：
       评审没生效 ≠ 通过 —— 一条用例的评审调用挂了，不能静默算它"没问题"，
       也不能让整个套件崩掉看不到其余条目 ⇒ 显式记错、门禁否决。
  2. 为什么门禁只认 grounded 的问题：
       见 grounding.py；这里的 decide_verdict 是 D7 的唯一实现。
  3. 为什么 candidate_cases 只是"候选"：
       模型说"该补一条用例"不等于这条用例该进黄金集 —— 要人确认。
================================================================
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.evaluation.review.client import (
    REVIEW_ERROR_CALL_FAILED,
    REVIEW_ERROR_UNPARSEABLE,
    ReviewUnparseable,
    invoke_review,
)
from app.evaluation.review.grounding import apply_grounding, issue_grounding_rate
from app.evaluation.review.rubric import (
    BLOCKING_SEVERITY,
    ISSUE_TYPES,
    SEVERITIES,
    ReviewIssue,
    build_review_messages,
    suggested_assertion,
)

#: 单例结论里会让套件红的那一档
BLOCKING_VERDICT = "禁止上线"

#: 产物缺省路径（相对仓库根）
DEFAULT_OUT_PATHS = {
    "offline": "docs/baseline/review-offline.json",
    "real": "docs/baseline/review-real.json",
}


# ============================================================
# 输入
# ============================================================


def load_input(path: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """读 `run_pack_golden.py` 产物 / `eval_qa_*.json` / 裸用例列表 ⇒ (cases, meta)。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [c for c in data if isinstance(c, dict)], {}
    if not isinstance(data, dict):
        raise ValueError(f"评审输入不是对象或数组: {path}")
    return (
        [c for c in (data.get("cases") or []) if isinstance(c, dict)],
        dict(data.get("meta") or {}),
    )


def skip_reason(case: dict[str, Any]) -> str:
    """这条用例为什么不能评审；空串 = 可评审。

    ⚠️ 追问轮（ask_user 中断）**没有对外答案** ⇒ 评审对象不存在，跳过并计数。
    """
    if case.get("interrupted"):
        return "interrupted"
    if not str(case.get("answer") or "").strip():
        return "no_answer"
    return ""


# ============================================================
# 逐条评审
# ============================================================


def decide_verdict(reviewer_verdict: str, grounded: list[ReviewIssue]) -> str:
    """单例结论策略（D7，唯一实现）：

    · 存在 grounded P0 ⇒ 禁止上线（评审员写什么都没用）；
    · 评审员写「通过」但有 grounded 问题 ⇒ 升为「需修改」；
    · 其余照评审员（包括评审员自己判的「禁止上线」—— 不替它放宽）。
    """
    if any(issue.severity == BLOCKING_SEVERITY for issue in grounded):
        return BLOCKING_VERDICT
    if reviewer_verdict == "通过" and grounded:
        return "需修改"
    return reviewer_verdict


def review_case(
    case: dict[str, Any],
    llm: Any,
    facts: dict[str, Any] | None = None,
    facts_note: str = "",
) -> dict[str, Any]:
    """评审一条用例。返回产物的 `cases[]` 行（失败行带 review_error，不抛）。"""
    record = blank_record(case)
    try:
        verdict = invoke_review(llm, build_review_messages(case, facts, facts_note))
    except ReviewUnparseable as exc:
        record["review_error"] = REVIEW_ERROR_UNPARSEABLE
        record["review_error_detail"] = str(exc)[:200]
        return record
    except Exception as exc:  # 网络 / 鉴权 / 超时 —— 评审未生效，同样显式记错
        record["review_error"] = REVIEW_ERROR_CALL_FAILED
        record["review_error_detail"] = f"{type(exc).__name__}: {exc}"[:200]
        return record

    grounding = apply_grounding(
        verdict, answer=str(case.get("answer") or ""), tool_calls=case.get("tool_calls") or []
    )
    record.update(
        verdict=decide_verdict(verdict.verdict, grounding.grounded),
        reviewer_verdict=verdict.verdict,
        issues=[issue.model_dump() for issue in grounding.grounded],
        ungrounded_issues=[issue.model_dump() for issue in grounding.ungrounded],
        missing_tests=list(verdict.missing_tests),
        summary=verdict.summary,
        confidence=verdict.confidence,
        issue_grounding_rate=grounding.rate,
    )
    return record


def blank_record(case: dict[str, Any]) -> dict[str, Any]:
    """`cases[]` 行的**统一形状**（评审过的 / 评审失败的 / 跳过的都用这一套键）。

    ⚠️ 跳过的行也要带全这些键：读产物的人按 `verdict` / `issues` 取值时，
      不该因为某一行是追问轮就 KeyError。
    """
    return {
        "id": case.get("id"),
        "category": case.get("category") or "",
        "risk_level": str(case.get("risk_level") or ""),
        "verdict": "",
        "reviewer_verdict": "",
        "issues": [],
        "ungrounded_issues": [],
        "missing_tests": [],
        "summary": "",
        "confidence": None,
        "issue_grounding_rate": None,
        "review_error": "",
        "review_error_detail": "",
    }


# ============================================================
# 门禁与聚合
# ============================================================


def run_gate(records: list[dict[str, Any]]) -> dict[str, Any]:
    """套件门禁：任一用例「禁止上线」或存在 grounded P0 ⇒ 红；评审未生效 ⇒ 也红。"""
    blocking = [r["id"] for r in records if r.get("verdict") == BLOCKING_VERDICT]
    p0_count = sum(
        1
        for r in records
        for issue in r.get("issues") or []
        if issue.get("severity") == BLOCKING_SEVERITY
    )
    failed = [r["id"] for r in records if r.get("review_error")]
    reasons: list[str] = []
    if not records:
        reasons.append("没有可评审的用例（全部被跳过或输入为空）")
    if blocking:
        reasons.append(f"{len(blocking)} 条用例被判禁止上线: {blocking}")
    if p0_count:
        reasons.append(f"落地的 P0 问题 {p0_count} 条")
    if failed:
        reasons.append(
            f"{len(failed)} 条用例评审未生效（解析/调用失败）: {failed} —— 评审未生效 ≠ 通过"
        )
    return {
        "passed": not reasons,
        "blocking_cases": blocking,
        "p0_count": p0_count,
        "review_error_cases": failed,
        "veto_reasons": reasons,
    }


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """聚合：按严重档 / 按类型（只算落地的）、落地率、候选用例、结论分布。"""
    by_severity = dict.fromkeys(SEVERITIES, 0)
    by_type = dict.fromkeys(ISSUE_TYPES, 0)
    verdict_counts: dict[str, int] = {}
    grounded_total = ungrounded_total = 0
    candidates: list[dict[str, Any]] = []
    for record in records:
        if record.get("review_error"):
            verdict_counts["review_error"] = verdict_counts.get("review_error", 0) + 1
            continue
        key = record.get("verdict") or ""
        verdict_counts[key] = verdict_counts.get(key, 0) + 1
        for raw in record.get("issues") or []:
            by_severity[raw.get("severity", "P2")] += 1
            by_type[raw.get("type", "other")] += 1
            if raw.get("needs_test_case"):
                candidates.append(
                    suggested_assertion(record["id"], ReviewIssue.model_validate(raw))
                )
        grounded_total += len(record.get("issues") or [])
        ungrounded_total += len(record.get("ungrounded_issues") or [])
    return {
        "by_severity": by_severity,
        "by_type": by_type,
        "issue_grounding_rate": issue_grounding_rate(grounded_total, ungrounded_total),
        "candidate_cases": candidates,
        "verdict_counts": verdict_counts,
    }


def review_suite(
    cases: list[dict[str, Any]],
    llm: Any,
    *,
    mode: str,
    reviewer: dict[str, Any],
    executor: dict[str, Any],
    independence: str,
    input_artifact: str,
    input_meta: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
    facts_note: str = "",
) -> dict[str, Any]:
    """跑完整套评审并组装产物（D8 的形状）。"""
    input_meta = input_meta or {}
    reviewed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for case in cases:
        reason = skip_reason(case)
        if reason:
            row = blank_record(case)
            row["skipped"] = reason
            skipped.append(row)
            continue
        reviewed.append(review_case(case, llm, facts, facts_note))

    gate = run_gate(reviewed)
    real = mode == "real"
    return {
        "meta": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "reviewer_model": reviewer.get("model") or "",
            "reviewer_provider": reviewer.get("provider") or "",
            "executor_model": executor.get("model") or "",
            "executor_provider": executor.get("provider") or "",
            "executor_model_source": executor.get("source") or "",
            "independence": independence,
            "input_artifact": input_artifact,
            "input_generated_at": input_meta.get("generated_at") or "",
            "input_mode": input_meta.get("mode") or "",
            "pack": input_meta.get("pack") or "",
            "reviewed_count": len(reviewed),
            "skipped_count": len(skipped),
            "review_error_count": len(gate["review_error_cases"]),
            "verdict": (
                "content_reviewed_with_real_reviewer"
                if real and gate["passed"]
                else "review_failed"
                if real
                else "wiring_verified_offline"
            ),
            "content_concluded": real,
            "note": (
                "真模型档：结论来自独立评审模型；candidate_cases 须经人工确认后才进黄金集/红队集。"
                if real
                else "评审员是假 LLM 的固定剧本 ⇒ 结论没有内容参考价值；"
                "本产物证明的是『提示组装 → 评审调用 → 解析 → 落地过滤 → 结论策略 → 聚合』这条链是通的。"
            ),
        },
        "gate": gate,
        "cases": [*reviewed, *skipped],
        "summary": summarize(reviewed),
    }
