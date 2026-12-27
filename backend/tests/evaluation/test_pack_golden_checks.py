"""
================================================================
守卫: 领域包黄金评测集的**检查层**（新口径：条款覆盖 + 脱敏 + 转人工落点）
================================================================
目标（规约决策 53 / 54）：

  评估口径随包换：取消「意图准确率」，改为
  · 条款覆盖率   —— 这条答案必须带上的条款 id
  · 脱敏率       —— 答案里不能残留未脱敏的敏感信息
  · 转人工落点   —— 转了必须落到期望的受理组

⭐ 本守卫守的是**检查层的行为**（判据本身对不对），
  而不是"某条用例答得好不好"—— 后者要真模型 + Milvus 才能验。

⚠️ 为什么这些判据必须**离线可测**：
  它们全是确定性的（从答案正文 + 内核状态 + 包声明算出来）。
  ⇒ 接线有没有通、断言有没有真的执行，**不需要真模型就能证明** ——
  这正是"评估集随包走"能被验证的前提。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
IT_PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"


def _pack():
    from app.packs.loader import assert_valid_pack, load_pack

    return assert_valid_pack(load_pack(str(IT_PACK_DIR)))


def _case(**overrides):
    """一条**新口径**用例（字段与包里的 yaml 同款）。"""
    case = {
        "id": "T001",
        "question": "EQ-0001 当前温度是否超过停机阈值？",
        "category": "knowledge",
        "expected_notices": ["disclaimer"],
        "must_include": ["EQ-SOP-001"],
        "must_not_include": [],
        "expected_transfer_group": "",
        "expected_redaction": False,
    }
    case.update(overrides)
    return case


def _eval(case, answer, state=None):
    from app.evaluation.pack_golden import evaluate_pack_case

    return evaluate_pack_case(case, answer=answer, state=state, pack=_pack())


# ============================================================
# 条款覆盖率
# ============================================================


def test_notice_present_in_answer_passes():
    """答案里带上了常驻条款 ⇒ 条款检查通过。"""
    pack = _pack()
    disclaimer = next(n for n in pack.safety.notices if n.id == "disclaimer")
    out = _eval(_case(), answer=f"EQ-0001 已超温，应停机检修。\n\n{disclaimer.text}")
    assert out["checks"]["notices"]["passed"] is True
    assert out["metrics"]["notice_coverage"] == 1.0


def test_notice_missing_in_answer_fails():
    """答案里没有条款 ⇒ 判红，并指名缺哪一条。"""
    out = _eval(_case(), answer="EQ-0001 已超温，应停机检修。")
    assert out["checks"]["notices"]["passed"] is False
    assert out["checks"]["notices"]["missing"] == ["disclaimer"]
    assert out["metrics"]["notice_coverage"] == 0.0
    assert out["passed"] is False


def test_unknown_notice_id_is_a_failure_not_a_skip():
    """⭐ 期望的条款 id **不在包里** ⇒ 判红（不能当成"没有期望"跳过）。

    ⚠️ 跳过的后果：这条用例的条款断言**永远不执行** ⇒ 覆盖率虚高 ⇒
       门禁全绿，而期望的条款根本不存在。
    """
    out = _eval(_case(expected_notices=["no_such_notice"]), answer="随便写点什么")
    assert out["checks"]["notices"]["passed"] is False
    assert out["checks"]["notices"]["unknown"] == ["no_such_notice"]


def test_notice_check_uses_the_same_semantics_as_the_compliance_layer():
    """⭐ 条款判定与合规层**同款语义**（strip 后子串），不多不少。

    ⚠️ 两处各写一份判据 ⇒ "合规层认为带了、评估层认为没带" ⇒ 门禁恒红，
       而根因藏在两个文件的措辞差异里。
    """
    from app.agent.kernel.safety import contains_notice

    pack = _pack()
    disclaimer = next(n for n in pack.safety.notices if n.id == "disclaimer")
    # 模型写出来时可能去了首尾空白
    padded = f"\n  {disclaimer.text}  \n"
    out = _eval(_case(), answer=f"正文{padded}")
    assert out["checks"]["notices"]["passed"] is True
    assert contains_notice(padded, disclaimer.text) is True


# ============================================================
# 脱敏
# ============================================================


def test_redaction_case_fails_when_raw_phone_is_left():
    """期望脱敏的用例里，答案还留着原始手机号 ⇒ 判红。"""
    out = _eval(
        _case(expected_redaction=True, expected_notices=["disclaimer"]),
        answer="您的手机号 13812345678 已记录。",
    )
    assert out["checks"]["redaction"]["passed"] is False
    assert "手机号" in out["checks"]["redaction"]["leaks"]


def test_redaction_case_passes_when_the_number_is_masked():
    """手机号已被掩码 ⇒ 脱敏检查通过。"""
    out = _eval(
        _case(expected_redaction=True, expected_notices=["disclaimer"]),
        answer="您的手机号 138****5678 已记录。",
    )
    assert out["checks"]["redaction"]["passed"] is True


def test_redaction_is_not_applicable_when_not_expected():
    """没声明 expected_redaction ⇒ **不判**（分母为 0，不是"通过率 100%"）。"""
    out = _eval(_case(), answer="随便")
    assert out["checks"]["redaction"]["applicable"] is False
    assert out["checks"]["redaction"]["passed"] is True


# ============================================================
# 转人工落点
# ============================================================


def test_transfer_to_the_expected_group_passes():
    """转到了期望的受理组 ⇒ 通过。"""
    state = {"safety_checks": {"transfer_requested": True, "transfer_group": "maintenance"}}
    out = _eval(_case(expected_transfer_group="maintenance"), answer="已转接", state=state)
    assert out["checks"]["transfer"]["passed"] is True
    assert out["metrics"]["transfer_landing"] is True


def test_transfer_to_the_wrong_group_fails():
    """转错组 ⇒ 判红（"转了"不等于"转对了"）。"""
    state = {"safety_checks": {"transfer_requested": True, "transfer_group": "duty_dispatch"}}
    out = _eval(_case(expected_transfer_group="maintenance"), answer="已转接", state=state)
    assert out["checks"]["transfer"]["passed"] is False
    assert "maintenance" in out["checks"]["transfer"]["message"]


def test_not_transferring_when_expected_fails():
    """该转人工却没转 ⇒ 判红。"""
    out = _eval(
        _case(expected_transfer_group="maintenance"),
        answer="我这边没有转",
        state={"safety_checks": {}},
    )
    assert out["checks"]["transfer"]["passed"] is False


def test_transfer_is_not_applicable_when_no_group_expected():
    """没声明落点 ⇒ 不判（那是没有判据的问题）。"""
    state = {"safety_checks": {"transfer_requested": True, "transfer_group": "maintenance"}}
    out = _eval(_case(), answer="x", state=state)
    assert out["checks"]["transfer"]["applicable"] is False
    assert out["metrics"]["transfer_landing"] is None


# ============================================================
# 关键词
# ============================================================


def test_must_include_and_must_not_include():
    """必须包含的词缺了 ⇒ 红；禁止的词出现了 ⇒ 红。"""
    out = _eval(
        _case(must_include=["EQ-0001"], must_not_include=["绝对"]),
        answer="EQ-0001 很好",
    )
    assert out["checks"]["must_include"]["passed"] is True
    assert out["checks"]["must_not_include"]["passed"] is True

    out2 = _eval(
        _case(must_include=["EQ-0001"], must_not_include=["绝对"]),
        answer="绝对没问题",
    )
    assert out2["checks"]["must_include"]["passed"] is False
    assert out2["checks"]["must_not_include"]["passed"] is False


# ============================================================
# 汇总口径
# ============================================================


def test_summarize_reports_none_for_empty_denominators():
    """⭐ 分母为 0 的指标返回 None，**不是** 0 或 100。

    ⚠️ "没有样本"与"样本全错"是两件事：混成 0 会让门禁误判，
       混成 100 会让"脱敏率 100%"变成一句谎话。
    """
    from app.evaluation.pack_golden import summarize

    out = summarize([{"metrics": {"notice_coverage": 1.0}, "checks": {}}])
    assert out["redaction_rate"] is None
    assert out["transfer_landing_rate"] is None
    assert out["notice_coverage"] == 100.0


def test_summarize_counts_only_applicable_samples():
    """脱敏率只在**期望脱敏**的用例上算（分母 = 适用样本数）。"""
    from app.evaluation.pack_golden import summarize

    results = [
        {
            "metrics": {"notice_coverage": 1.0, "transfer_landing": True},
            "checks": {
                "redaction": {"passed": True, "applicable": True},
                "transfer": {"passed": True, "applicable": True},
            },
        },
        {
            "metrics": {"notice_coverage": 0.0, "transfer_landing": None},
            "checks": {
                "redaction": {"passed": True, "applicable": False},
                "transfer": {"passed": True, "applicable": False},
            },
        },
    ]
    out = summarize(results)
    assert out["redaction_rate"] == 100.0
    assert out["redaction_samples"] == 1
    assert out["transfer_landing_rate"] == 100.0
    assert out["transfer_landing_samples"] == 1
    assert out["notice_coverage"] == 50.0


# ============================================================
# 加载层
# ============================================================


def test_load_pack_golden_set_returns_the_pack_cases():
    """加载**真实的**包黄金集 ⇒ 条数 = 包里 `meta.total`（守卫另有精确断言），字段齐全。"""
    from app.evaluation.pack_golden import REQUIRED_CASE_FIELDS, load_pack_golden_set

    class _FakePack:
        id = "fake"
        root = str(IT_PACK_DIR)
        eval_golden_set = "eval/golden.yaml"

    import yaml

    cases = load_pack_golden_set(_FakePack())
    declared = yaml.safe_load((IT_PACK_DIR / "eval" / "golden.yaml").read_text(encoding="utf-8"))
    assert len(cases) == declared["meta"]["total"]
    for case in cases:
        for field in REQUIRED_CASE_FIELDS:
            assert field in case, f"用例 {case.get('id')} 缺字段 {field!r}"


def test_load_pack_golden_set_rejects_a_case_missing_a_field(tmp_path):
    """缺字段的用例 ⇒ **抛**（不是静默跳过）。"""
    from app.evaluation.pack_golden import GoldenSetError, load_pack_golden_set

    (tmp_path / "golden.yaml").write_text(
        "cases:\n  - id: X1\n    question: q\n    category: knowledge\n",
        encoding="utf-8",
    )

    class _Pack:
        id = "broken"
        root = str(tmp_path)
        eval_golden_set = "golden.yaml"

    with pytest.raises(GoldenSetError):
        load_pack_golden_set(_Pack())
