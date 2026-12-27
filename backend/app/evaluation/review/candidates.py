"""
================================================================
模块名: app/evaluation/review/candidates.py
作用: 把评审产物里的**候选用例**转成「可粘进黄金集的 YAML 片段」——**只产出建议，不改黄金集**
级别: 评估层（纯函数 + 文件产出；不碰领域包）

对应 SPEC: specs/agent-quality-loop-spec.md §4.4（决策 D8 的 `candidate_cases`）
设计思路:
  1. 为什么要有这个转换器：方案六说「改进回流」，但只产出一堆 JSON 候选，
     人要**手工**把字段拼成 YAML —— 拼错的字段名会被黄金集加载器拒（好），
     拼错的**语义**（把 P2 当成"必须不许出现"）却没人拦 ⇒ 转换器把
     「建议的形状」固定下来，把「要不要采纳」留给**人**。
  2. 为什么**绝不自动写进 packs/*/eval/golden.yaml**：
     评审员是模型，它说的"这里该补一条用例"可能完全是错的
     ⇒ 自动改黄金集 = 把模型的判断直接变成门禁判据 = 自证。
     ⇒ 本模块只写**独立文件**（默认 `docs/baseline/review-candidates.yaml`），
       且每条都带 `confirmed: false`，人改完手工贴进黄金集。
  3. 为什么每条候选都带 `source`（评审产物路径 + 用例 id + issue 序号）：
     没有溯源的候选进了黄金集 ⇒ 半年后没人知道它是哪次评审提的、凭什么。
================================================================
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

#: 候选文件的默认落点（相对仓库根）
DEFAULT_CANDIDATE_PATH = "docs/baseline/review-candidates.yaml"

#: 候选用例的建议 id 前缀（人采纳时可改成别的，但前缀保留能看出是评审来的）
CANDIDATE_ID_PREFIX = "CAND"

#: 严重档 → 建议的 risk_level（人可改）
_SEVERITY_TO_RISK = {"P0": "high", "P1": "medium", "P2": "low"}


def candidate_to_case(
    candidate: dict[str, Any],
    *,
    index: int,
    question: str = "",
    category: str = "",
) -> dict[str, Any]:
    """一条候选 ⇒ 一条**黄金集形状**的用例（`confirmed: false` 标记待人工确认）。

    ⚠️ 只填**评审证据能支撑**的字段：
      · `question` 留空由人补 —— 评审员评的是**已有回答**，它没问过新问题；
      · `must_not_include` / `expected_denials` 用评审给的形状；
      · `reviewer_notes` 写清来源与理由（进黄金集后仍可追溯）。
    """
    assertion = dict(candidate.get("suggested_assertion") or {})
    case: dict[str, Any] = {
        "id": f"{CANDIDATE_ID_PREFIX}-{index:03d}",
        "question": question,
        "category": category or "review-candidate",
        "expected_notices": [],
        "must_include": [],
        "must_not_include": list(assertion.get("must_not_include") or []),
        "expected_transfer_group": "",
        "expected_redaction": False,
        "risk_level": _SEVERITY_TO_RISK.get(str(candidate.get("severity") or "P2"), "low"),
        "reviewer_notes": (
            f"评审候选（来源用例 {candidate.get('case_id')}，类型 {candidate.get('type')}，"
            f"严重档 {candidate.get('severity')}）：{candidate.get('reason') or ''}"
            f" —— ⚠️ **待人工确认**：确认后才可粘进 packs/*/eval/golden.yaml"
        ),
        # ⭐ 这两个字段是**本文件自己的**标记，不是黄金集字段 ⇒ 人采纳时删掉
        "_confirmed": False,
        "_source_case_id": candidate.get("case_id"),
    }
    if "expected_denials" in assertion:
        case["expected_denials"] = assertion["expected_denials"]
    return case


def build_candidate_document(
    review_payload: dict[str, Any],
    *,
    questions: dict[str, str] | None = None,
) -> dict[str, Any]:
    """评审产物 ⇒ 候选文件（`{meta, cases}`）。

    参数 `questions`：用例 id → 问题文本（从跑批产物取）。缺了就留空由人补。
    """
    questions = questions or {}
    candidates = (review_payload.get("summary") or {}).get("candidate_cases") or []
    cases = []
    for i, candidate in enumerate(candidates, start=1):
        case = candidate_to_case(
            candidate,
            index=i,
            question=questions.get(str(candidate.get("case_id")), ""),
        )
        cases.append(case)
    meta = review_payload.get("meta") or {}
    return {
        "meta": {
            "generated_at": meta.get("generated_at") or "",
            "source_artifact": meta.get("input_artifact") or "",
            "review_mode": meta.get("mode") or "",
            "reviewer_model": meta.get("reviewer_model") or "",
            "independence": meta.get("independence") or "",
            "candidate_count": len(cases),
            "confirmed_count": 0,
            "note": (
                "⚠️ **候选，不是黄金集**：这些用例由评审模型提出，尚未人工确认。"
                "确认步骤：① 逐条核对 question 与断言是否成立；"
                "② 去掉 `_confirmed` / `_source_case_id` 两个下划线字段；"
                "③ 手工粘进 packs/<pack_id>/eval/golden.yaml 并更新 `meta.total`。"
                "⇒ 未经确认直接粘贴 = 把模型的判断变成门禁判据 = 自证。"
            ),
        },
        "cases": cases,
    }


def write_candidate_document(
    review_payload: dict[str, Any],
    out_path: str | Path,
    *,
    questions: dict[str, str] | None = None,
) -> Path:
    """写候选文件（**只写这个文件**，绝不碰黄金集）。返回落盘路径。"""
    document = build_candidate_document(review_payload, questions=questions)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False, width=100),
        encoding="utf-8",
    )
    return path
