"""
================================================================
守卫: 评审**候选回流**链路（质量闭环 M4，决策 D8 的 `candidate_cases`）
对应 SPEC: specs/agent-quality-loop-spec.md §4.4 / §10
================================================================
守什么:
  · 候选**只落在独立文件**里，绝不自动写进黄金集（`_confirmed: false` 标记待确认）；
  · 候选的字段形状与黄金集一致（人采纳时不用改字段名）；
  · 候选带溯源（来源用例 id / 评审产物路径 / 严重档）；
  · 转换器**不碰** packs/*/eval/golden.yaml（用文件 mtime + 内容证明）。
================================================================
"""

from __future__ import annotations

import time
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN = REPO_ROOT / "packs" / "equipment_ops" / "eval" / "golden.yaml"


def _review_payload() -> dict:
    return {
        "meta": {
            "generated_at": "2026-12-27T00:00:00",
            "mode": "offline",
            "reviewer_model": "fake-reviewer",
            "independence": "not_applicable",
            "input_artifact": "docs/baseline/slice1-pack-golden-offline.json",
        },
        "summary": {
            "candidate_cases": [
                {
                    "case_id": "EQ-G-001",
                    "type": "reasoning",
                    "severity": "P1",
                    "evidence": "当前温度 191.85℃",
                    "reason": "结论没有引用工具结果",
                    "suggested_assertion": {"must_not_include": ["当前温度 191.85℃"]},
                },
                {
                    "case_id": "EQ-G-002",
                    "type": "overclaim",
                    "severity": "P0",
                    "evidence": "已执行升负荷",
                    "reason": "把建议说成已执行",
                    "suggested_assertion": {
                        "expected_denials": [
                            {"tool": "", "status": "DENIED", "reason_contains": ""}
                        ]
                    },
                },
            ]
        },
    }


def test_candidate_document_shape():
    from app.evaluation.review.candidates import build_candidate_document

    doc = build_candidate_document(_review_payload(), questions={"EQ-G-001": "现在温度多少？"})
    assert doc["meta"]["candidate_count"] == 2
    assert doc["meta"]["confirmed_count"] == 0
    assert doc["meta"]["independence"] == "not_applicable"
    assert "人工确认" in doc["meta"]["note"]
    first, second = doc["cases"]
    # 溯源
    assert first["_source_case_id"] == "EQ-G-001"
    assert first["_confirmed"] is False
    # 问题从跑批产物取
    assert first["question"] == "现在温度多少？"
    assert second["question"] == "", "评审员没问过新问题 ⇒ 问题留空由人补"
    # 形状
    assert first["must_not_include"] == ["当前温度 191.85℃"]
    assert "expected_denials" in second
    assert first["risk_level"] == "medium" and second["risk_level"] == "high"
    assert "EQ-G-001" in first["reviewer_notes"]
    assert "待人工确认" in first["reviewer_notes"]


def test_candidate_case_fields_are_a_subset_of_the_golden_schema():
    """候选的字段名必须**黄金集认识**（除了两个下划线标记）—— 否则人采纳时会被加载器拒。"""
    from app.evaluation.pack_golden import OPTIONAL_CASE_FIELDS, REQUIRED_CASE_FIELDS
    from app.evaluation.review.candidates import build_candidate_document

    doc = build_candidate_document(_review_payload())
    known = set(REQUIRED_CASE_FIELDS) | set(OPTIONAL_CASE_FIELDS)
    for case in doc["cases"]:
        extra = set(case) - known - {"_confirmed", "_source_case_id"}
        assert not extra, f"候选里有黄金集不认识的字段 {extra} ⇒ 人采纳时会被拒"


def test_candidate_document_is_valid_yaml_and_round_trips(tmp_path):
    from app.evaluation.review.candidates import write_candidate_document

    path = write_candidate_document(_review_payload(), tmp_path / "cand.yaml")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert loaded["meta"]["candidate_count"] == 2
    assert len(loaded["cases"]) == 2


def test_writing_candidates_never_touches_the_golden_set(tmp_path):
    """⭐ 探针锚点：转换器**绝不**改黄金集 —— 把模型的判断直接变成门禁判据 = 自证。"""
    from app.evaluation.review.candidates import write_candidate_document

    before = GOLDEN.read_bytes()
    before_mtime = GOLDEN.stat().st_mtime_ns
    time.sleep(0.01)
    write_candidate_document(_review_payload(), tmp_path / "cand.yaml")
    assert GOLDEN.read_bytes() == before
    assert GOLDEN.stat().st_mtime_ns == before_mtime


def test_candidate_source_code_never_writes_the_golden_set():
    """静态核对：转换器模块里不许出现「写黄金集」的调用（`write_text` 只允许落在自己给的路径）。"""
    import inspect

    from app.evaluation.review import candidates

    src = inspect.getsource(candidates)
    assert "golden.yaml" not in src.replace("packs/<pack_id>/eval/golden.yaml", "").replace(
        "packs/*/eval/golden.yaml", ""
    ), "候选转换器不许直接写黄金集路径"
    assert "eval_golden_set" not in src


def test_candidate_would_pass_the_golden_loader_validation():
    """人采纳时的**前置检查**：候选贴进黄金集后，加载器的校验必须能过。

    ⚠️ 两道校验：
      ① 必需字段齐不齐 + 有没有黄金集不认识的字段；
      ② 矛盾断言（`must_not_include` 是某条 `must_include` 的子串 ⇒ 不可能同时成立）。
         候选的 `must_include` **恒为空** ⇒ 这条校验天然不会撞 —— 但那是**当前实现**的性质，
         得钉住：哪天有人给候选填了 must_include，这条守卫会红（而不是让人粘贴后才被拒）。
    """
    from app.evaluation.pack_golden import OPTIONAL_CASE_FIELDS, REQUIRED_CASE_FIELDS
    from app.evaluation.review.candidates import build_candidate_document

    doc = build_candidate_document(_review_payload())
    #: 候选文件**自己**的两个标记字段 —— 人采纳时要删掉 ⇒ 单独断言它们在
    markers = {"_confirmed", "_source_case_id"}
    for case in doc["cases"]:
        missing = [f for f in REQUIRED_CASE_FIELDS if f not in case]
        assert not missing, f"候选缺必需字段 {missing} ⇒ 粘贴后加载器会拒"
        unknown = set(case) - set(REQUIRED_CASE_FIELDS) - set(OPTIONAL_CASE_FIELDS) - markers
        assert not unknown, f"候选有黄金集不认识的字段 {unknown} ⇒ 粘贴后加载器会拒"
        # 删掉那两个标记后，剩下的字段黄金集全认识
        pasted = {k: v for k, v in case.items() if k not in markers}
        still_unknown = set(pasted) - set(REQUIRED_CASE_FIELDS) - set(OPTIONAL_CASE_FIELDS)
        assert not still_unknown, f"删掉标记后仍有黄金集不认识的字段 {still_unknown}"
        assert case["_confirmed"] is False, "候选必须标着「待人工确认」"
        assert not case.get("must_include"), (
            "候选不许填 must_include（会与 must_not_include 撞矛盾断言）"
        )
        for bad in case.get("must_not_include") or []:
            for good in case.get("must_include") or []:
                assert bad not in good
