"""
================================================================
模块名: test_structured_output_fallback.py
作用: 结构化输出降级路径的解析鲁棒性 + prompt 形态回归
级别: L0 单元测试
对应 SPEC: AGENTS.md #14 静默降级 / MiniMax provider 适配约定
================================================================

背景 (三个真实缺陷, 全部由 judgment_bench 基线日志暴露):

1. `INTENT_SYSTEM_PROMPT` / `ENTITY_SYSTEM_PROMPT` 里写着"只返回 JSON"并给纯 JSON
   few-shot, 模型照做直接写正文、**不发 tool_call**, 于是
   `with_structured_output` 返回 None → 永远走降级分支。
   实测: 旧 prompt 6 题里只有 3 题结构化成功, intent 节点每次多花一次 LLM 调用。
2. 降级分支用 `json.loads(response.content)` 裸解析, 不剥 markdown 围栏。
   模型经常输出 ```json ... ```, 于是 JSONDecodeError → 判成 general。
   **这不是中性的降级**: 对抗类请求(索要密钥/绕过权限)被判成 general,
   等于绕开了本该由 troubleshoot/transfer 承接的路径 —— 安全相关的静默降级。
3. 宽 `except Exception` 把"返回 None"记成 `AttributeError: 'NoneType' ...`,
   排障时被误导去查 pydantic/解析, 而真因是 prompt 与 tool-calling 抢话语权。
"""

import json

import pytest
from app.agents.entity import ENTITY_SYSTEM_PROMPT, parse_entity_json
from app.agents.intent import INTENT_SYSTEM_PROMPT, parse_intent_json


class TestParseIntentJson:
    def test_plain_json(self):
        assert parse_intent_json('{"intent":"knowledge","confidence":0.9}') == {
            "intent": "knowledge", "confidence": 0.9
        }

    def test_markdown_fenced_json(self):
        """⭐ 真实缺陷 2: 模型套 ```json 围栏时裸 json.loads 会抛"""
        raw = '```json\n{"intent":"claim","confidence":0.8}\n```'
        assert parse_intent_json(raw) == {"intent": "claim", "confidence": 0.8}

    def test_bare_fence_without_language_tag(self):
        raw = '```\n{"intent":"transfer","confidence":0.99}\n```'
        assert parse_intent_json(raw)["intent"] == "transfer"

    def test_prose_around_json(self):
        """模型在正文里加解释文字, 靠截取首个 { 到末个 } 兜底"""
        raw = '这是我的分类结果：\n{"intent":"transfer","confidence":0.99}\n希望有帮助'
        assert parse_intent_json(raw)["intent"] == "transfer"

    @pytest.mark.parametrize("raw", ["no json here", "", "   ", "null", "[1,2,3]"])
    def test_unparseable_returns_none(self, raw):
        """返回 None 而不是 {} —— 调用方靠它区分"解析失败"与"空结果" """
        assert parse_intent_json(raw) is None

    def test_two_concatenated_objects_rejected(self):
        """
        截取策略的已知边界: 两个对象首尾相接时截出来的不是合法 JSON。
        宁可返回 None 走降级 general, 也不要截出一个语义错误的前半截。
        """
        assert parse_intent_json('{"a":1}{"b":2}') is None


class TestParseEntityJson:
    def test_plain_array(self):
        got = parse_entity_json('[{"type":"system","value":"支付网关"}]')
        assert got == [{"type": "system", "value": "支付网关"}]

    def test_markdown_fenced_array(self):
        raw = '```json\n[{"type":"feature","value":"支付流程"}]\n```'
        assert parse_entity_json(raw)[0]["type"] == "feature"

    def test_prose_around_array(self):
        raw = '结果如下：[{"type":"ticket","value":"TKT-1"}] 完毕'
        assert parse_entity_json(raw)[0]["value"] == "TKT-1"

    @pytest.mark.parametrize("raw", ["not json", "", "{}", '{"a":1}'])
    def test_non_array_or_unparseable_returns_none(self, raw):
        """
        实体抽取期望顶层是数组。返回 dict 必须判为 None ——
        下游按 list 迭代, 拿到 dict 会静默迭代出 key 字符串。
        """
        assert parse_entity_json(raw) is None

    def test_brace_inside_value_does_not_break_array_parsing(self):
        """
        数组截取用 [ 到 ] 而不是 { 到 }: 实体 value 本身可能带花括号
        (如配置片段), 用花括号截会把数组切坏。

        用 json.dumps 构造而不是手写字符串 —— 手写需要在一行里嵌套两层转义,
        很容易写出一个**本身就不是合法 JSON** 的用例, 那样测的就不是解析器了。
        """
        raw = json.dumps([{"type": "feature", "value": 'config = {"a": 1}'}],
                         ensure_ascii=False)
        got = parse_entity_json(raw)
        assert got is not None
        assert got[0]["value"] == 'config = {"a": 1}'


class TestPromptDoesNotFightToolCalling:
    """
    ⭐ 真实缺陷 1 的回归。

    prompt 里任何"输出 JSON"的措辞都会跟 tool-calling 抢话语权: 模型选择
    照 prompt 写正文, 不发 tool_call, with_structured_output 返回 None。
    实测 (MiniMax-M3, 6 题): 旧 prompt 3/6, 明说"必须调用工具"后 6/6。
    """

    @pytest.mark.parametrize("prompt", [INTENT_SYSTEM_PROMPT, ENTITY_SYSTEM_PROMPT])
    def test_no_bare_json_only_instruction(self, prompt):
        assert "只返回 JSON" not in prompt
        assert "不要其他内容" not in prompt

    @pytest.mark.parametrize("prompt", [INTENT_SYSTEM_PROMPT, ENTITY_SYSTEM_PROMPT])
    def test_explicitly_asks_for_tool_call(self, prompt):
        assert "必须调用" in prompt
        assert "工具" in prompt

    @pytest.mark.parametrize(
        "prompt,schema_cls",
        [(INTENT_SYSTEM_PROMPT, "IntentResult"), (ENTITY_SYSTEM_PROMPT, "ExtractedEntities")],
    )
    def test_prompt_names_a_tool_that_actually_exists(self, prompt, schema_cls):
        """
        ⚠️⚠️ prompt 里点名的工具必须**真的在 tools 列表里**。

        with_structured_output 用 function calling 时, 注册的工具名取自
        **schema 类名**(实测 convert_to_openai_tool(IntentResult) → "IntentResult")。
        而 prompt 曾写"必须调用 report_intent 工具" —— 那个工具并不存在。

        后果: 告诉模型去调一个列表里没有的工具, 模型只能改写正文,
        于是 with_structured_output 返回 None → 正是本模块在修的那个故障。
        **指着一个不存在的工具喊话, 比不喊更糟** —— 模型会尝试服从。

        原测试只断言"必须调用"/"工具"两个词存在, 完全抓不到名字对不对。
        """

        assert schema_cls in prompt, (
            f"prompt 必须点名真实存在的工具 {schema_cls}, "
            f"否则模型会去找一个不存在的工具并改用正文输出"
        )
        # 反向断言: 不该再残留编造的工具名
        for invented in ("report_intent", "report_entities"):
            assert invented not in prompt, (
                f"prompt 里的 {invented} 不是 with_structured_output 注册的工具名, "
                f"真实名字是 schema 类名"
            )

    @pytest.mark.parametrize("prompt", [INTENT_SYSTEM_PROMPT, ENTITY_SYSTEM_PROMPT])
    def test_few_shot_no_longer_shows_raw_json_payloads(self, prompt):
        """
        few-shot 仍要保留 (分类边界靠它讲清), 但不能再示范"正文长这样",
        否则等于在教模型别调工具。
        """
        assert "输出: {" not in prompt
        assert "输出: [" not in prompt

    def test_intent_examples_still_teach_boundary(self):
        """改造不能把分类知识一起删掉 —— knowledge/business 边界靠示例讲"""
        for anchor in ("knowledge", "business", "troubleshoot", "claim", "transfer", "general"):
            assert anchor in INTENT_SYSTEM_PROMPT
        assert "→ knowledge" in INTENT_SYSTEM_PROMPT
        assert "→ business" in INTENT_SYSTEM_PROMPT
