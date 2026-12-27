"""
================================================================
测试: S4 · 三处校验之二 —— 答案出口确定性校验（safety 节点内）
================================================================
覆盖验收项：
  · 数值断言交叉核对：答案里的带单位数值找不到依据（工具结果/契约阈值）⇒
    记 `numeric_mismatch` 并追加数据核对声明（条件条款），verification_failed；
  · 有依据（工具结果里的读数 / 契约阈值数字）⇒ 不误报；
  · 高风险结论（非 READ 动作 id / 标签）缺引用/证据编号 ⇒ 追加「待确认」
    降级措辞并记 missing_rule_evidence；
  · 带证据编号（约束 evidence）或 `[n]` 引用 ⇒ 不降级；
  · 非法引用 [n]（不在检索结果里）⇒ invalid_citation；
  · 常驻条款缺失 ⇒ missing_notice:<id>；
  · 幂等：对已补过措辞的答案再校验不重复追加。
================================================================
"""

from __future__ import annotations

from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def pack():
    from app.packs.loader import assert_valid_pack, load_pack
    from app.packs.runtime import get_active_pack

    try:
        return assert_valid_pack(load_pack(get_active_pack().root))
    except Exception:
        return get_active_pack()


def _always_text(pack) -> str:
    return "\n\n".join((n.text or "").strip() for n in pack.safety.always_notices)


def _tool_state(text: str, *, entries: list[dict] | None = None) -> dict:
    from langchain_core.messages import ToolMessage

    return {
        "messages": [ToolMessage(content=text, tool_call_id="c1", name="query_readings")],
        "retrieval_results": {"entries": entries or []},
    }


def _check(pack, answer, *, state=None):
    from app.agent.validation.output_check import check_output

    return check_output(answer, pack=pack, question="EQ-0001 温度是否超限？", state=state or {})


class TestNumericClaims:
    def test_ungrounded_reading_appends_data_notice(self, pack):
        out = _check(pack, "EQ-0001 当前温度 999 ℃，需要立即处置。")
        assert out.ok is False
        assert out.verification_failed is True
        assert any(f["id"] == "numeric_mismatch" for f in out.failures)
        assert out.checks["numeric_claims"] >= 1
        assert out.checks["numeric_mismatch"] >= 1
        # 条件条款（非常驻的第一条）被确定性追加
        notice = next(n for n in pack.safety.notices if not n.always)
        assert notice.id == out.added_notice_id
        assert notice.text.strip() in out.answer

    def test_value_backed_by_tool_result_is_not_flagged(self, pack):
        state = _tool_state("EQ-0001 最新温度读数 191.85 ℃，测点 EQ-0001-TEMP")
        out = _check(
            pack,
            "EQ-0001 当前温度 191.85 ℃，超过阈值 180 ℃。",
            state=state,
        )
        assert out.checks["numeric_claims"] >= 2
        assert out.checks["numeric_mismatch"] == 0, out.failures

    def test_contract_threshold_is_a_known_number(self, pack):
        out = _check(pack, "温度阈值为 180 ℃。")
        assert out.checks["numeric_mismatch"] == 0

    def test_rerun_is_idempotent(self, pack):
        first = _check(pack, "EQ-0001 当前温度 999 ℃。")
        second = _check(pack, first.answer)
        notice = next(n for n in pack.safety.notices if not n.always).text.strip()
        assert second.answer.count(notice) == 1, "重复校验追加了两次同样的声明"
        assert first.answer.count(notice) == 1


class TestHighRiskConclusion:
    def test_risky_action_without_evidence_is_downgraded(self, pack):
        out = _check(pack, "建议直接执行 set_load 升负荷。")
        assert out.checks["missing_rule_evidence"] is True
        assert out.downgraded is True
        from app.agent.validation.output_check import PENDING_CONFIRM_TEXT

        assert PENDING_CONFIRM_TEXT in out.answer

    def test_risky_action_with_evidence_is_not_downgraded(self, pack):
        out = _check(pack, "依据 EQ-SOP-001 §1.2，建议执行 set_load。")
        assert out.checks["missing_rule_evidence"] is False
        assert out.downgraded is False

    def test_risky_action_with_citation_is_not_downgraded(self, pack):
        state = _tool_state(
            "检索摘要",
            entries=[{"index": 1, "source_id": "s1", "title": "t", "content": "c"}],
        )
        out = _check(pack, "按检修规程 [1]，建议执行 set_load。", state=state)
        assert out.checks["missing_rule_evidence"] is False


class TestCitationAndNoticeChecks:
    def test_invalid_citation_is_flagged(self, pack):
        state = _tool_state("说明", entries=[{"index": 1}])
        out = _check(pack, "按资料 [3] 处置。", state=state)
        assert any(f["id"] == "invalid_citation" for f in out.failures)
        assert out.checks["citation_checked"] == 1

    def test_missing_always_notices_are_flagged(self, pack):
        out = _check(pack, "普通回答。")
        missing = {f["id"] for f in out.failures if f["id"].startswith("missing_notice:")}
        assert f"missing_notice:{pack.safety.always_notices[0].id}" in missing
        assert len(missing) == len(pack.safety.always_notices)

    def test_answer_with_all_always_notices_is_not_flagged_for_notices(self, pack):
        out = _check(pack, "普通回答。\n\n" + _always_text(pack))
        missing = [f for f in out.failures if f["id"].startswith("missing_notice:")]
        assert missing == []


class TestEvidenceIds:
    """质量闭环 M1-a：证据编号核对（规程 / 手册 / 案例编号及其章节必须有出处）。"""

    def _fake_code(self, pack) -> str:
        import re
        from pathlib import Path

        from app.packs import docindex

        code = Path(docindex.pack_doc_files(pack)[0].name).stem.split("_", 1)[0]
        return re.sub(r"\d+", "999", code, count=1)

    def test_unknown_evidence_is_flagged_and_notice_appended_once(self, pack):
        from app.agent.validation.output_check import UNVERIFIED_EVIDENCE_TEXT

        fake = self._fake_code(pack)
        first = _check(pack, f"按 {fake} §1 执行停机。\n\n" + _always_text(pack))
        assert first.ok is False
        assert first.verification_failed is True
        ids = [
            f["id"] for f in first.failures if f["id"] in ("unknown_evidence", "unverified_section")
        ]
        assert ids == ["unknown_evidence"], first.failures
        assert first.checks["evidence_applicable"] is True
        assert first.checks["evidence_ids_checked"] == 1
        assert first.checks["unknown_evidence"] == [f"{fake} §1"]
        assert UNVERIFIED_EVIDENCE_TEXT.format(codes=f"{fake} §1") in first.answer

        second = _check(pack, first.answer)
        assert second.answer.count(UNVERIFIED_EVIDENCE_TEXT.format(codes=f"{fake} §1")) == 1, (
            "重复追加"
        )

    def test_known_evidence_is_not_flagged(self, pack):
        from pathlib import Path

        import yaml

        golden = yaml.safe_load(
            (Path(pack.root) / pack.eval_golden_set).read_text(encoding="utf-8")
        )
        ev = next(
            e for c in golden["cases"] for e in (c.get("expected_evidence") or []) if "§" in str(e)
        )
        out = _check(pack, f"依据 {ev} 处置。\n\n" + _always_text(pack))
        evidence_failures = [
            f for f in out.failures if f["id"] in ("unknown_evidence", "unverified_section")
        ]
        assert evidence_failures == [], out.checks
        assert out.checks["unknown_evidence"] == []
        assert out.checks["evidence_ids_checked"] >= 1

    def test_pack_without_knowledge_docs_reports_not_applicable(self, pack):
        import dataclasses

        from app.packs.models import KnowledgeSpec

        bare = dataclasses.replace(pack, knowledge=KnowledgeSpec(docs=""))
        out = _check(bare, "普通回答。\n\n" + _always_text(pack))
        assert out.checks["evidence_applicable"] is False
        assert out.checks["evidence_reason"] == "no_known_evidence"
        assert out.checks["unknown_evidence"] == []
        assert not any(f["id"] == "unknown_evidence" for f in out.failures)
