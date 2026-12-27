"""
================================================================
测试: 质量闭环 M1-a —— 证据编号核对（`app/agent/validation/evidence_check.py`）
对应 SPEC: specs/agent-quality-loop-spec.md §4.1 M1-a
================================================================
守什么:
  · 合法集合**从包派生**（文件名前缀 = 文档编号），来源与导入器同一份；
  · 候选形态也**从合法编号派生**：只有「长得像本包编号」的 token 才被核，
    两段式资产号不被误当证据；
  · 三个正例（裸编号 / 带章节 / 带序数标签）通过；三类反例各自 `why` 可读；
  · 紧跟普通词不是证据的一部分（不核、不误报）；
  · 取不到合法集合 ⇒ `applicable=False` 且原因可见 —— 不是绿；
  · 文档被修订 ⇒ 缓存失效（不会拿着旧正文判新答案）。
================================================================
"""

from __future__ import annotations

import dataclasses
import re
import shutil
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


@pytest.fixture(scope="module")
def pack():
    from app.packs.loader import assert_valid_pack, load_pack
    from app.packs.runtime import get_active_pack

    try:
        return assert_valid_pack(load_pack(get_active_pack().root))
    except Exception:
        return get_active_pack()


@pytest.fixture(scope="module")
def docs(pack):
    from app.agent.validation.evidence_check import known_evidence

    out = known_evidence(pack)
    assert out, "当前包没有知识文档 ⇒ 这组测试没有判据可用（换包或补文档）"
    return out


def _any_code(docs: dict[str, str]) -> str:
    return sorted(docs)[0]


def _code_with_numbered_heading(docs: dict[str, str]) -> tuple[str, str]:
    """(编号, 一个真实存在的标题号) —— 章节正例要从文档里现取，不手抄。"""
    for code in sorted(docs):
        found = re.search(r"(?m)^#{2,}\s*(\d+(?:\.\d+)*)(?:\.|\s)", docs[code])
        if found:
            return code, found.group(1)
    raise AssertionError("包里没有任何带编号标题的文档 ⇒ 章节正例无从构造")


def _fabricated_like(code: str) -> str:
    """把一个真编号的数字串换成 999 ⇒ 形态一样、但不存在。"""
    return re.sub(r"\d+", "999", code, count=1)


class TestKnownEvidence:
    def test_codes_are_derived_from_pack_filenames(self, pack, docs):
        from app.packs import docindex

        files = docindex.pack_doc_files(pack)
        assert files, "包里没有可导入的知识文档"
        expected = {Path(p.name).stem.split("_", 1)[0] for p in files}
        assert set(docs) == expected
        assert all(text.strip() for text in docs.values()), "有文档读出来是空的"

    def test_cache_is_used_until_a_document_changes(self, pack, tmp_path):
        from app.agent.validation import evidence_check

        copy_root = tmp_path / pack.id
        shutil.copytree(Path(pack.root), copy_root)
        from app.packs.loader import assert_valid_pack, load_pack

        copied = assert_valid_pack(load_pack(copy_root))
        first = evidence_check.known_evidence(copied)
        assert evidence_check.known_evidence(copied) is first, "同一指纹应当命中缓存"

        from app.packs import docindex

        target = next(iter(sorted(docindex.pack_doc_files(copied))))
        target.write_bytes(target.read_bytes() + "\n修订：缓存应当失效。\n".encode())
        second = evidence_check.known_evidence(copied)
        assert second is not first
        code = Path(target.name).stem.split("_", 1)[0]
        assert "缓存应当失效" in second[code], "文档修订后仍拿着旧正文"

    def test_pack_without_knowledge_docs_yields_no_evidence(self, pack):
        from app.agent.validation.evidence_check import known_evidence
        from app.packs.models import KnowledgeSpec

        bare = dataclasses.replace(pack, knowledge=KnowledgeSpec(docs=""))
        assert known_evidence(bare) == {}


class TestCandidatePattern:
    def test_pattern_matches_the_shape_of_known_codes_only(self, docs):
        from app.agent.validation.evidence_check import evidence_pattern

        code = _any_code(docs)
        pattern = evidence_pattern(docs.keys())
        assert pattern is not None
        assert pattern.search(f"依据 {code} §1") is not None
        fake = _fabricated_like(code)
        assert pattern.search(f"依据 {fake} §1") is not None, "同形态的伪造编号必须被识别为候选"
        asset_like = code.split("-")[0] + "-0001"
        assert pattern.search(f"设备 {asset_like} 当前超温") is None, "两段式资产号不该被当成证据"

    def test_pattern_requires_boundaries(self, docs):
        from app.agent.validation.evidence_check import evidence_pattern

        code = _any_code(docs)
        pattern = evidence_pattern([code])
        assert pattern.search(code) is not None
        # 前面紧贴数字 ⇒ 不能从 token 中间咬掉一段当候选（"1EQ-CASE-006" 整体不是证据编号）
        assert pattern.search("1" + code) is None
        assert pattern.search(code + "A") is None, "后面紧贴字母的不是同一个编号"


class TestCheckEvidence:
    def test_known_code_section_and_label_all_pass(self, docs):
        from app.agent.validation.evidence_check import check_evidence

        code, sec = _code_with_numbered_heading(docs)
        result = check_evidence(f"依据 {code}、{code} §{sec}", docs)
        assert result.applicable is True
        assert result.failed is False, result.checked
        assert [h["ok"] for h in result.checked] == [True, True]
        assert result.checked[1]["section"] == sec

        label = next(
            (
                found.group(0)
                for c in sorted(docs)
                if (found := re.search(r"案例[一二三四五六七八九十]+", docs[c]))
            ),
            None,
        )
        if label is not None:
            owner = next(c for c in sorted(docs) if label in docs[c])
            with_label = check_evidence(f"参考 {owner} {label}。", docs)
            assert with_label.failed is False, with_label.checked
            assert with_label.checked[0]["label"] == label

    def test_golden_expected_evidence_is_grounded(self, pack, docs):
        """⭐ 出厂黄金集里声明的每一条证据都要过运行时同一份判据。"""
        import yaml
        from app.agent.validation.evidence_check import check_evidence

        golden = yaml.safe_load(
            (Path(pack.root) / pack.eval_golden_set).read_text(encoding="utf-8")
        )
        expected = [ev for c in golden["cases"] for ev in (c.get("expected_evidence") or [])]
        assert expected, "黄金集没有声明任何 expected_evidence"
        for ev in expected:
            result = check_evidence(str(ev), docs)
            assert result.applicable and result.checked, f"{ev!r} 未被识别为候选"
            assert result.failed is False, f"{ev!r} 被运行时判据判成无出处: {result.checked}"

    def test_unknown_code_is_flagged_with_readable_why(self, docs):
        from app.agent.validation.evidence_check import check_evidence

        fake = _fabricated_like(_any_code(docs))
        result = check_evidence(f"按 {fake} §1 执行。", docs)
        assert result.failed is True
        assert result.unknown_codes == [f"{fake} §1"]
        hit = result.checked[0]
        assert hit["kind"] == "unknown_code"
        assert "文档编号" in hit["why"]

    def test_unknown_section_is_flagged(self, docs):
        from app.agent.validation.evidence_check import check_evidence

        code = _any_code(docs)
        result = check_evidence(f"依据 {code} §99.99 处置。", docs)
        assert result.failed is True
        assert result.unknown_codes == []
        assert result.unknown_sections == [f"{code} §99.99"]
        assert "99.99" in result.checked[0]["why"]

    def test_unknown_ordinal_label_is_flagged(self, docs):
        from app.agent.validation.evidence_check import check_evidence

        code = _any_code(docs)
        label = next(f"案例{x}" for x in "九十八七六五四三二一" if f"案例{x}" not in docs[code])
        result = check_evidence(f"参考 {code} {label}。", docs)
        assert result.failed is True
        assert result.unknown_sections == [f"{code} {label}"]
        assert label in result.checked[0]["why"]

    def test_ordinary_trailing_word_is_not_part_of_the_evidence(self, docs):
        from app.agent.validation.evidence_check import check_evidence

        code = _any_code(docs)
        result = check_evidence(f"依据 {code} 的要求执行。", docs)
        assert result.failed is False, result.checked
        assert result.checked[0]["label"] == ""

    def test_not_applicable_without_known_evidence(self):
        from app.agent.validation import evidence_check

        result = evidence_check.check_evidence("依据 EQ-SOP-001 §1.2", {})
        assert result.applicable is False
        assert result.reason == evidence_check.REASON_NO_KNOWN
        assert result.failed is False, "不适用不是失败 —— 但也绝不能被读成通过"

    def test_duplicates_are_reported_once(self, docs):
        from app.agent.validation.evidence_check import check_evidence

        fake = _fabricated_like(_any_code(docs))
        result = check_evidence(f"{fake} 与 {fake}", docs)
        assert len(result.checked) == 2
        assert result.unknown_codes == [fake]

    def test_is_grounded_thin_wrapper(self, docs):
        from app.agent.validation.evidence_check import is_grounded

        code = _any_code(docs)
        assert is_grounded(code, docs) == (True, "")
        ok, why = is_grounded(f"{code} §9.9", docs)
        assert ok is False and "9.9" in why
        ok2, why2 = is_grounded("ZZ-NOPE-999 §1.1", docs)
        assert ok2 is False and "文档编号" in why2
