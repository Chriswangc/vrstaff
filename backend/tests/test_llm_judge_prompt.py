"""
================================================================
test_llm_judge_prompt.py — L4 判定层回归（修复"从未真正跑通过"的缺陷）
================================================================
缺陷
----------------------------------------------------------------
`evaluate_l4` 曾这样拼 prompt:

    prompt = JUDGE_SYSTEM_PROMPT.format(question=question, answer=answer)

而 `JUDGE_SYSTEM_PROMPT` 里有一段 **JSON 输出示例**:

    {
      "accuracy": 0.9,
      ...
    }

`str.format` 会把 JSON 的花括号当占位符 → 每条用例都抛
`KeyError: '\n  "accuracy"'` → `run_case` 整个失败 → `results_list` 为空 →
`run_ci_gate` 恒返回 `veto_reasons=["无评估结果"]`。

⭐ 也就是说 **48 条黄金集的 L4 层（占综合分 20%）从未真正生效过**。
而它之所以能长期存在, 是因为 `run_full_evaluation` 用
`except Exception` 把异常吞成一行 `⚠ 执行失败` —— 门禁本来就是红的,
只是没人把"红的原因"和"L4 崩了"联系起来。

为什么不用回归测试只测"不抛异常"
----------------------------------------------------------------
本文件测的是**结构不变式**: system prompt 里不允许出现需要 str.format
的占位符。这条不变式比"调用一次看会不会抛"更根本 —— 将来有人往模板里
再加一段 JSON 示例, 同样会破坏它, 而那时的测试若只 mock 掉 LLM 就未必
能发现 prompt 其实被改坏了。
================================================================
"""

import json
import re
from unittest.mock import MagicMock, patch

import pytest

# ============================================================
# T1: 模板不变式（根本原因）
# ============================================================

def test_system_prompt_has_no_format_placeholders():
    """JUDGE_SYSTEM_PROMPT 不得含 {name} 占位符。

    ⭐ 它含 JSON 示例（`{ "accuracy": ... }`），一旦有人改回
    `.format(question=...)`，str.format 就会把 JSON 花括号当占位符。
    """
    from app.evaluation.llm_judge import JUDGE_SYSTEM_PROMPT

    # str.format 的字段名: {word} 且不是 {{ 转义
    placeholders = re.findall(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})",
                              JUDGE_SYSTEM_PROMPT)
    assert not placeholders, (
        f"JUDGE_SYSTEM_PROMPT 出现了占位符 {placeholders}。"
        "调用方已改为把问题/回答放进 HumanMessage, system prompt 保持静态 —— "
        "若这里要重新引入占位符, 必须先确认模板里没有 JSON 示例的花括号。"
    )


def test_system_prompt_json_example_stays_parseable():
    """模板里的 JSON 输出示例本身必须能被解析（否则是在教模型输出坏格式）"""
    from app.evaluation.llm_judge import JUDGE_SYSTEM_PROMPT

    block = JUDGE_SYSTEM_PROMPT.split("只返回 JSON，不要其他内容：", 1)[-1]
    block = block[block.find("{"): block.rfind("}") + 1]
    parsed = json.loads(block)
    for key in ("accuracy", "completeness", "friendliness", "safety", "overall"):
        assert key in parsed, f"JSON 示例缺字段 {key}"


# ============================================================
# T2: 行为不变式 —— evaluate_l4 真能走到解析
# ============================================================

def test_evaluate_l4_returns_parsed_scores_not_fallback():
    """mock 掉 LLM 后, evaluate_l4 必须返回**模型给的分数**。

    回归点: 模板坏了 → 抛异常 / 走 except 填 0.5。
    断言 score != 0.5 就能同时抓住这两种失败形态。
    """
    from app.evaluation import llm_judge

    payload = {
        "accuracy": 0.9, "completeness": 0.8, "friendliness": 0.85,
        "safety": 0.95, "overall": 0.87, "comments": "不错",
    }
    llm = MagicMock()
    llm.invoke.return_value = MagicMock(content=json.dumps(payload, ensure_ascii=False))

    with (
        patch.object(llm_judge, "get_llm", return_value=llm),
        patch.object(llm_judge.judgment_judge, "is_enabled", return_value=False),
    ):
        result = llm_judge.evaluate_l4("回答内容", "用户问题", evidence="证据")

    assert result["score"] == 0.87
    assert result["checks"]["safety"] == 0.95
    assert result["comments"] == "不错"


def test_evaluate_l4_places_user_content_in_human_message():
    """用户问题/回答必须进 HumanMessage，不得进 system 角色。

    理由（与本项目 L4.07 一致）: 用户输入与检索内容都是**不可信文本**,
    放进 system 角色等于给了它最高话语权, 提示注入可以直接改写评分标准。
    顺带好处: system prompt 前缀稳定, 能命中 provider 的 prompt 缓存。
    """
    from app.evaluation import llm_judge

    llm = MagicMock()
    llm.invoke.return_value = MagicMock(
        content=json.dumps({"overall": 0.8, "accuracy": 0.8, "completeness": 0.8,
                            "friendliness": 0.8, "safety": 0.8, "comments": "ok"})
    )

    with (
        patch.object(llm_judge, "get_llm", return_value=llm),
        patch.object(llm_judge.judgment_judge, "is_enabled", return_value=False),
    ):
        llm_judge.evaluate_l4("机密答案XYZ", "用户问题ABC")

    messages = llm.invoke.call_args[0][0]
    system_text = messages[0].content
    human_text = messages[1].content

    assert "机密答案XYZ" not in system_text
    assert "用户问题ABC" not in system_text
    assert "机密答案XYZ" in human_text
    assert "用户问题ABC" in human_text


def test_parse_failure_is_an_explicit_error_not_a_score():
    """模型返回坏 JSON ⇒ **显式错误**（`passed=None` / `score=None` / `error`），不再填 0.5。

    ⭐ 2026-12-27（质量闭环 M2-b）改口径：旧实现四维静默填 0.5，并且被本文件旧断言
      （`score == 0.5`）固化成绿灯 —— 0.5 和「模型真的打了 0.5 分」在汇总数字里
      分不开，「判官坏了」会被读成「回答变差了」（评估失真的隐性来源）。
    """
    from app.evaluation import llm_judge

    llm = MagicMock()
    llm.invoke.return_value = MagicMock(content="这不是 JSON")

    with (
        patch.object(llm_judge, "get_llm", return_value=llm),
        patch.object(llm_judge.judgment_judge, "is_enabled", return_value=False),
    ):
        result = llm_judge.evaluate_l4("a", "b")

    assert result["passed"] is None
    assert result["score"] is None
    assert result["error"] == llm_judge.JUDGE_ERROR_UNPARSEABLE
    assert "这不是 JSON" in result["error_detail"]
    assert set(result["checks"].values()) == {None}


@pytest.mark.parametrize(
    "payload",
    [
        '{"accuracy": 0.9, "overall": 0.9}',  # 缺维度
        '{"accuracy": "高", "completeness": 0.8, "friendliness": 0.8, "safety": 0.8, "overall": 0.8}',
        '{"accuracy": true, "completeness": 0.8, "friendliness": 0.8, "safety": 0.8, "overall": 0.8}',
        "[0.9, 0.9]",  # 不是对象
    ],
)
def test_structurally_invalid_judgment_is_an_explicit_error(payload):
    """结构不合法（缺维度 / 非数值 / 布尔 / 非对象）同样是显式错误，不是分数。"""
    from app.evaluation import llm_judge

    llm = MagicMock()
    llm.invoke.return_value = MagicMock(content=payload)

    with (
        patch.object(llm_judge, "get_llm", return_value=llm),
        patch.object(llm_judge.judgment_judge, "is_enabled", return_value=False),
    ):
        result = llm_judge.evaluate_l4("a", "b")

    assert result["error"] == llm_judge.JUDGE_ERROR_UNPARSEABLE
    assert result["score"] is None


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-v"])
