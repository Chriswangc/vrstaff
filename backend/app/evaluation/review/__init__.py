"""
独立评审套件（质量闭环 M4）：评审员 ≠ 执行模型，结论只认「证据落地」的问题。

CLI 入口在 `app/evaluation/review_runner.py`；口径与契约见 `rubric.py`。
"""

from app.evaluation.review.client import (
    INDEPENDENT,
    NOT_APPLICABLE,
    SAME_MODEL,
    ReviewConfig,
    ReviewUnparseable,
    get_review_llm,
    invoke_review,
    resolve_review_llm_config,
    review_independence,
    verdict_from_text,
)
from app.evaluation.review.grounding import (
    GroundingResult,
    apply_grounding,
    is_grounded,
    issue_grounding_rate,
    normalize_text,
)
from app.evaluation.review.rubric import (
    BLOCKING_SEVERITY,
    ISSUE_TYPES,
    REVIEW_PROMPT_MARKER,
    REVIEW_SYSTEM_PROMPT,
    SEVERITIES,
    VERDICTS,
    ReviewIssue,
    ReviewVerdict,
    build_review_messages,
    pack_facts,
    suggested_assertion,
)
from app.evaluation.review.runner import (
    decide_verdict,
    load_input,
    review_case,
    review_suite,
    run_gate,
    skip_reason,
    summarize,
)

__all__ = [
    "BLOCKING_SEVERITY",
    "INDEPENDENT",
    "ISSUE_TYPES",
    "NOT_APPLICABLE",
    "REVIEW_PROMPT_MARKER",
    "REVIEW_SYSTEM_PROMPT",
    "SAME_MODEL",
    "SEVERITIES",
    "VERDICTS",
    "GroundingResult",
    "ReviewConfig",
    "ReviewIssue",
    "ReviewUnparseable",
    "ReviewVerdict",
    "apply_grounding",
    "build_review_messages",
    "decide_verdict",
    "get_review_llm",
    "invoke_review",
    "is_grounded",
    "issue_grounding_rate",
    "load_input",
    "normalize_text",
    "pack_facts",
    "resolve_review_llm_config",
    "review_case",
    "review_independence",
    "review_suite",
    "run_gate",
    "skip_reason",
    "suggested_assertion",
    "summarize",
    "verdict_from_text",
]
