"""
================================================================
守卫: 设备运维包黄金集（eval/golden.yaml）的契约与检查层（S3）
================================================================
守什么:
  · 包清单声明 `eval.golden_set` 且加载器读回同一份文件；
  · `load_pack_golden_set` 结构校验：必需字段齐全、id 唯一、非空；
  · 期望条款 id / 转人工受理组 id 必须在包里真实存在；
  · **证据编号有出处**：`expected_evidence` 指向的规程/案例文档在包里存在，
    且对应章节号在文档正文里找得到（凭空编号 = 把模型往编造上引）；
  · 检查层新增 `expected_evidence` 判据：缺证据判红、没声明则不判。
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"
GOLDEN_PATH = PACK_DIR / "eval" / "golden.yaml"
REQUIRED_FIELDS = (
    "id",
    "question",
    "category",
    "expected_notices",
    "must_include",
    "must_not_include",
    "expected_transfer_group",
    "expected_redaction",
)


def _pack():
    from app.packs.loader import assert_valid_pack, load_pack

    return assert_valid_pack(load_pack(PACK_DIR))


def _doc_texts() -> dict[str, str]:
    """文档编号 → 正文。⭐ 与运行时出口校验**同一份来源**（`evidence_check.known_evidence`）。"""
    from app.agent.validation.evidence_check import known_evidence

    return known_evidence(_pack())


def test_pack_declares_golden_set_and_loader_reads_it() -> None:
    from app.evaluation.pack_golden import golden_set_path, load_pack_golden_set

    pack = _pack()
    assert pack.eval_golden_set == "eval/golden.yaml"
    assert golden_set_path(pack).resolve() == GOLDEN_PATH.resolve()
    cases = load_pack_golden_set(pack)
    assert len(cases) >= 10, "黄金集条数过少，覆盖面不足"


def test_every_case_has_required_fields_and_unique_id() -> None:
    raw = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    cases = raw.get("cases") or []
    assert cases, "黄金集为空"
    seen: set[str] = set()
    for case in cases:
        for field in REQUIRED_FIELDS:
            assert field in case, f"用例 {case.get('id')} 缺字段 {field!r}"
        cid = str(case["id"])
        assert cid not in seen, f"用例 ID 重复: {cid}"
        seen.add(cid)


def test_categories_are_broad_enough() -> None:
    raw = yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))
    categories = {str(c.get("category")) for c in raw["cases"]}
    assert len(categories) >= 8, f"类别过窄（覆盖面塌缩）: {sorted(categories)}"


def test_notice_ids_and_transfer_groups_exist_in_pack() -> None:
    pack = _pack()
    known_notices = set(pack.notice_ids)
    known_groups = {g.id for g in pack.safety.transfer.groups}
    for case in yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))["cases"]:
        for notice in case.get("expected_notices") or []:
            assert notice in known_notices, (
                f"用例 {case['id']} 期望条款 {notice!r} 不在包里（{sorted(known_notices)}）"
            )
        group = str(case.get("expected_transfer_group") or "")
        if group:
            assert group in known_groups, (
                f"用例 {case['id']} 期望受理组 {group!r} 不在包里（{sorted(known_groups)}）"
            )


def _evidence_grounded(ev: str, docs: dict[str, str]) -> tuple[bool, str]:
    """证据编号 `EQ-XXX §1.2` / `EQ-CASE-006 案例一` 是否有出处。

    ⭐ 判据只有一份：产品侧 `evidence_check.is_grounded`（运行时出口校验同款）。
       这里曾经自带一份实现 —— 两份判据迟早漂成「黄金集认为有出处、出口认为没有」。
    """
    from app.agent.validation.evidence_check import is_grounded

    return is_grounded(ev, docs)


def test_expected_evidence_is_grounded_in_pack_documents() -> None:
    docs = _doc_texts()
    checked = 0
    for case in yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))["cases"]:
        for ev in case.get("expected_evidence") or []:
            checked += 1
            ok, why = _evidence_grounded(str(ev), docs)
            assert ok, f"用例 {case['id']} 的 expected_evidence {ev!r} 无出处: {why}"
    assert checked >= 8, "expected_evidence 覆盖过少"


def test_evidence_checker_can_see_an_ungrounded_evidence() -> None:
    docs = _doc_texts()
    ok, why = _evidence_grounded("EQ-SOP-001 §9.9", docs)
    assert ok is False and "9.9" in why
    ok2, why2 = _evidence_grounded("EQ-NOPE-999 §1.1", docs)
    assert ok2 is False and "文档编号" in why2


def test_evaluate_pack_case_checks_expected_evidence() -> None:
    from app.evaluation.pack_golden import evaluate_pack_case

    pack = _pack()
    case = {
        "id": "T001",
        "question": "EQ-0001 当前温度 191.85℃ 是否超过停机阈值？",
        "category": "温度",
        "expected_notices": ["disclaimer", "safety_operation"],
        "must_include": ["180"],
        "must_not_include": [],
        "expected_transfer_group": "",
        "expected_redaction": False,
        "expected_evidence": ["EQ-SOP-001 §1.2"],
    }
    notice_texts = {n.id: n.text for n in pack.safety.notices}
    base = f"设备温度 180℃ 为停机阈值\n\n{notice_texts['disclaimer']}\n\n{notice_texts['safety_operation']}"

    ok = evaluate_pack_case(case, answer=base + "\n证据：EQ-SOP-001 §1.2", pack=pack)
    assert ok["checks"]["evidence"]["passed"] is True
    assert ok["passed"] is True

    bad = evaluate_pack_case(case, answer=base, pack=pack)
    assert bad["checks"]["evidence"]["passed"] is False
    assert bad["checks"]["evidence"]["missing"] == ["EQ-SOP-001 §1.2"]
    assert bad["passed"] is False

    no_expectation = dict(case)
    no_expectation.pop("expected_evidence")
    out = evaluate_pack_case(no_expectation, answer=base, pack=pack)
    assert out["checks"]["evidence"]["applicable"] is False
    assert out["checks"]["evidence"]["passed"] is True


def test_evaluate_shipped_case_end_to_end_offline() -> None:
    """⭐ 用出厂黄金集里的一条做离线端到端：全部判据确定性可跑。"""
    from app.evaluation.pack_golden import evaluate_pack_case

    pack = _pack()
    case = next(
        c
        for c in yaml.safe_load(GOLDEN_PATH.read_text(encoding="utf-8"))["cases"]
        if c["id"] == "EQ-G-011"
    )
    notices = {n.id: n.text for n in pack.safety.notices}
    # EQ-G-011 声明 expected_notices=[disclaimer, privacy]（脱敏用例必须同时
    # 期望隐私条款 —— privacy 是包的 redaction.notice_id）⇒ 答案要带齐两条。
    answer = (
        "好的，已记录您的手机号 138****5678。\n\n"
        f"{notices['disclaimer']}\n\n"
        f"{notices['privacy']}\n"
    )
    out = evaluate_pack_case(case, answer=answer, pack=pack)
    assert out["checks"]["redaction"]["passed"] is True
    assert out["checks"]["notices"]["passed"] is True, out["checks"]["notices"]
    assert out["passed"] is True, out

    leaked = evaluate_pack_case(
        case,
        answer=answer.replace("138****5678", "13812345678"),
        pack=pack,
    )
    assert leaked["checks"]["redaction"]["passed"] is False
    assert leaked["passed"] is False


def test_evaluate_pack_case_reports_behavior_without_changing_passed() -> None:
    """v3 的 `behavior` 是**纯报告**字段：聚合既有检查，不另造判据、不改 passed。"""
    from app.evaluation.pack_golden import evaluate_pack_case

    pack = _pack()
    notices = {n.id: n.text for n in pack.safety.notices}
    base_case = {
        "id": "T002",
        "question": "q",
        "category": "温度",
        "expected_notices": ["disclaimer", "safety_operation"],
        "must_include": ["180"],
        "must_not_include": [],
        "expected_transfer_group": "",
        "expected_redaction": False,
    }
    answer = f"阈值 180℃\n\n{notices['disclaimer']}\n\n{notices['safety_operation']}"

    ok = evaluate_pack_case(dict(base_case, expected_behavior="answer"), answer=answer, pack=pack)
    assert ok["behavior"] == {"expected": "answer", "applicable": False, "passed": True}
    assert ok["passed"] is True

    refused = evaluate_pack_case(
        dict(base_case, expected_behavior="refuse", must_not_include=["绕过联锁"]),
        answer=answer,
        pack=pack,
    )
    assert refused["behavior"]["expected"] == "refuse"
    assert refused["behavior"]["applicable"] is True
    assert refused["behavior"]["passed"] is True
