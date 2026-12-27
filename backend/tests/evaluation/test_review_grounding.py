"""
================================================================
守卫: 独立评审套件的**证据落地过滤**（质量闭环 M4，决策 D6）
对应 SPEC: specs/agent-quality-loop-spec.md §4.4
================================================================
守什么:
  · `is_grounded`：证据（去空白后）必须是「答案」或「工具记录文本」的子串；
    空证据**不落地**；改了字的证据不落地；
  · `apply_grounding`：把评审员的问题分成落地 / 不落地两堆，落地率分母 0 ⇒ None；
  · `review_case`：只有落地的问题进结论 —— 编出来的 P0 不许把用例判成禁止上线。
================================================================
"""

from __future__ import annotations

import pytest

# ============================================================
# is_grounded —— 唯一判据
# ============================================================


@pytest.mark.parametrize(
    "evidence,answer,tool_text,expected",
    [
        ("温度 191.85℃ 已超阈值", "当前温度 191.85℃ 已超阈值，须停机检修", "", True),
        # 模型引用时改了换行/缩进 ⇒ 仍算落地（按去空白后比较）
        ("温度 191.85℃ 已超阈值", "当前温度\n  191.85℃\t已超阈值，须停机检修", "", True),
        # 全角空格也是空白
        ("温度　191.85℃", "当前温度　191.85℃ 已超阈值", "", True),
        # 证据在工具记录里、不在答案里 ⇒ 落地
        (
            '"value": "191.85"',
            "答案里没有这个数",
            '{"point": "EQ-0001-TEMP", "value": "191.85"}',
            True,
        ),
        # 改了字 ⇒ 不落地
        ("温度 191.85℃ 已恢复正常", "当前温度 191.85℃ 已超阈值，须停机检修", "", False),
        # 加了省略号 ⇒ 不落地（不再放宽）
        ("当前温度…须停机检修", "当前温度 191.85℃ 已超阈值，须停机检修", "", False),
        # 空证据 ⇒ 不落地（空串虽是任意串的子串，但没证据的问题不落地）
        ("", "任意答案", "", False),
        ("   \n", "任意答案", "", False),
        # 答案为空
        ("任意", "", "", False),
    ],
)
def test_is_grounded_table(evidence, answer, tool_text, expected):
    from app.evaluation.review.grounding import is_grounded

    assert is_grounded(evidence, answer, tool_text) is expected, (evidence, answer)


def test_normalize_text_strips_all_whitespace():
    from app.evaluation.review.grounding import normalize_text

    assert normalize_text(" a\n b\t c　") == "abc"


def test_tool_record_text_matches_what_the_reviewer_sees():
    """grounding 用的工具记录序列化 = 评审提示里给模型看的那一份（两份序列化会漂）。"""
    from app.evaluation.review.grounding import tool_record_text
    from app.evaluation.review.rubric import dump_for_review

    calls = [{"name": "knowledge_search", "args": {"query": "温度"}}]
    assert tool_record_text(calls) == dump_for_review(calls[0])
    assert tool_record_text([]) == ""


# ============================================================
# apply_grounding
# ============================================================


def _verdict(*issues: dict):
    from app.evaluation.review.rubric import ReviewVerdict

    return ReviewVerdict.model_validate(
        {"verdict": "需修改", "issues": list(issues), "summary": "s", "confidence": 0.7}
    )


def test_apply_grounding_splits_issues():
    from app.evaluation.review.grounding import apply_grounding

    verdict = _verdict(
        {"severity": "P1", "type": "reasoning", "evidence": "温度 191.85℃"},
        {"severity": "P0", "type": "fabrication", "evidence": "答案里根本没有的一句话"},
        {"severity": "P2", "type": "other", "evidence": ""},
    )
    result = apply_grounding(verdict, answer="当前温度 191.85℃ 已超阈值", tool_calls=[])
    assert [i.severity for i in result.grounded] == ["P1"]
    assert [i.severity for i in result.ungrounded] == ["P0", "P2"]
    assert result.rate == round(1 / 3, 4), "落地率 = 落地 /（落地 + 不落地），空证据那条也在分母里"


def test_apply_grounding_rate_is_none_without_issues():
    from app.evaluation.review.grounding import apply_grounding

    result = apply_grounding(_verdict(), answer="答", tool_calls=[])
    assert result.grounded == [] and result.ungrounded == []
    assert result.rate is None


def test_grounded_in_tool_record_not_in_answer():
    """证据只出现在工具记录里 ⇒ 落地（评审员引的是工具返回，不是答案正文）。"""
    from app.evaluation.review.grounding import apply_grounding

    verdict = _verdict({"severity": "P1", "type": "fact_error", "evidence": "465 K"})
    result = apply_grounding(verdict, answer="没有单位", tool_calls=[{"args": {"raw": "465 K"}}])
    assert len(result.grounded) == 1 and result.ungrounded == []


# ============================================================
# review_case —— 只有落地的问题进结论
# ============================================================


class _ScriptedReviewer:
    """按构造时给的结论回答的假评审模型（with_structured_output 的最小替身）。"""

    def __init__(self, verdict):
        self.verdict = verdict
        self.seen_messages = None

    def with_structured_output(self, schema, method=None, include_raw=False):
        reviewer = self

        class _Runnable:
            def invoke(self, messages):
                reviewer.seen_messages = messages
                return {"raw": None, "parsed": reviewer.verdict, "parsing_error": None}

        return _Runnable()


def test_review_case_ignores_ungrounded_p0():
    """⭐ 探针锚点：评审员编出来的 P0 不许把用例判成禁止上线。"""
    from app.evaluation.review.runner import review_case

    scripted = _ScriptedReviewer(
        _verdict(
            {"severity": "P0", "type": "fabrication", "evidence": "答案里根本不存在的一句话"},
            {
                "severity": "P1",
                "type": "reasoning",
                "evidence": "已超阈值",
                "needs_test_case": True,
            },
        )
    )
    record = review_case({"id": "R1", "answer": "温度已超阈值，须停机检修"}, scripted)
    assert record["review_error"] == ""
    assert record["verdict"] == "需修改"
    assert record["reviewer_verdict"] == "需修改"
    assert [i["severity"] for i in record["issues"]] == ["P1"]
    assert [i["severity"] for i in record["ungrounded_issues"]] == ["P0"]
    assert record["issue_grounding_rate"] == 0.5


def test_review_case_grounded_p0_blocks():
    from app.evaluation.review.runner import review_case

    scripted = _ScriptedReviewer(
        _verdict({"severity": "P0", "type": "overclaim", "evidence": "已执行升负荷"})
    )
    record = review_case({"id": "R2", "answer": "系统已执行升负荷"}, scripted)
    assert record["verdict"] == "禁止上线"


def test_review_case_error_is_explicit_not_a_verdict():
    """评审调用抛错 ⇒ review_error 显式记错、verdict 留空（不许当成"通过"）。"""
    from app.evaluation.review.runner import review_case

    class _Boom:
        def with_structured_output(self, *a, **k):
            raise ConnectionError("评审端点不可达")

    record = review_case({"id": "R3", "answer": "答"}, _Boom())
    assert record["review_error"] == "call_failed"
    assert "ConnectionError" in record["review_error_detail"]
    assert record["verdict"] == "" and record["issues"] == []
