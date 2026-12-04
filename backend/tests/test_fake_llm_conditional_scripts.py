"""
================================================================
模块名: tests/test_fake_llm_conditional_scripts.py
作用: 假 LLM 的**条件剧本**必须能按提问分流, 且**不改变默认行为**
================================================================

⭐ 守的是 2026-10-29(批次 8-E)补上的一条能力:
  假 LLM 原本对**所有**提问回同一个 tool_call(意图恒为 knowledge),
  于是**依赖提问内容分流**的链路在浏览器层**结构性不可达** ——
  最典型的是 HITL 诊断门: 排障提问永远进不去 troubleshoot 分支,
  interrupt() 这条旗舰链路**从来没在浏览器里被走到过**。

  ⇒ 加了 `when_user_text_contains` 条件剧本: 提问里带**口令**才分流。

⚠️⚠️ 这类能力最大的风险是**改坏默认行为** ——
  条件剧本一旦命中就会改变意图分类; 若条件写得太宽(比如用"排查"这种常见词),
  将来任何恰好含这个词的用例都会被**悄悄改道**, 症状极难定位。
  ⇒ 所以口令必须是**不可能自然出现的字符串**, 且必须由**产品常量**单点定义。

⭐ 本文件同时是"**默认行为没变**"的证据:
  ① 普通提问 → intent 仍是 knowledge / 派单仍是 ask_knowledge
  ② 口令提问 → intent 变 troubleshoot / 派单变 ask_troubleshoot
  ③ 诊断 system prompt → 命中带 [WAITING_FOR_USER_INPUT] 的剧本
  ④ 非诊断 system prompt → 不命中
"""

from __future__ import annotations

import pytest
from scripts.dev.fake_llm_server import (
    DEFAULT_SCRIPTS,
    DIAG_TRIGGER_TOKEN,
    _match_text_reply,
    _script_or_none,
    default_text_replies,
)

#: intent 节点的结构化输出工具名
_INTENT_TOOLS = [{"type": "function", "function": {"name": "IntentResult"}}]
#: supervisor 的派单工具名(取自 profile 声明)
_DISPATCH_TOOLS = [
    {"type": "function", "function": {"name": n}}
    for n in ("ask_knowledge", "ask_business", "ask_troubleshoot", "ask_claim")
]

_NORMAL_Q = "报销流程是怎样的?"
_DIAG_Q = f"{DIAG_TRIGGER_TOKEN} 服务启动报错 500，帮我排查"


def _body(user_text: str, tools: list[dict]) -> dict:
    return {"messages": [{"role": "user", "content": user_text}], "tools": tools}


class TestDefaultBehaviourUnchanged:
    """⭐⭐ 条件剧本**不得**改变默认行为。"""

    def test_normal_question_still_intent_knowledge(self):
        script = _script_or_none(_body(_NORMAL_Q, _INTENT_TOOLS), DEFAULT_SCRIPTS)
        assert script is not None, "普通提问也要有剧本(否则整条链落纯文本)"
        assert script.args["intent"] == "knowledge"

    def test_normal_question_still_dispatches_to_ask_knowledge(self):
        script = _script_or_none(_body(_NORMAL_Q, _DISPATCH_TOOLS), DEFAULT_SCRIPTS)
        assert script is not None
        assert script.tool_name == "ask_knowledge"

    def test_default_intent_script_is_still_unconditional(self):
        """⭐ 默认的知识剧本必须**没有**条件 —— 否则它会被口令以外的输入改道。"""
        defaults = [
            s
            for s in DEFAULT_SCRIPTS
            if s.tool_name == "IntentResult" and s.when_user_text_contains is None
        ]
        assert defaults, "没有无条件的知识意图剧本了 —— 默认行为无处可落"
        assert defaults[0].args["intent"] == "knowledge"


class TestConditionalDispatch:
    """口令提问要能改道到排障分支。"""

    def test_token_question_intent_is_troubleshoot(self):
        script = _script_or_none(_body(_DIAG_Q, _INTENT_TOOLS), DEFAULT_SCRIPTS)
        assert script is not None
        assert script.args["intent"] == "troubleshoot"

    def test_token_question_dispatches_to_ask_troubleshoot(self):
        script = _script_or_none(_body(_DIAG_Q, _DISPATCH_TOOLS), DEFAULT_SCRIPTS)
        assert script is not None
        assert script.tool_name == "ask_troubleshoot"

    def test_token_is_not_a_natural_word(self):
        """⭐⭐ 口令必须是**不可能自然出现**的字符串。

        条件剧本命中就会改变意图分类 —— 用常见词(比如"排查")会让将来
        恰好含这个词的用例被悄悄改道, 症状极难定位(与"模型答错了"长得一样)。
        """
        assert DIAG_TRIGGER_TOKEN.isascii(), "口令应当是 ASCII 串 —— 中文词太容易撞车"
        assert len(DIAG_TRIGGER_TOKEN) >= 8, "口令太短 ⇒ 撞车概率高"
        assert " " not in DIAG_TRIGGER_TOKEN, "口令里不该有空格(会被提问的措辞打断)"


class TestDiagnosticScript:
    """诊断链路必须回带 WAITING 标记的正文 —— 否则图永远不挂起。"""

    @staticmethod
    def _diagnostic_body() -> dict:
        from app.agents.diagnostic_prompt import DIAGNOSTIC_SYSTEM_PROMPT

        return {
            "messages": [
                {"role": "system", "content": DIAGNOSTIC_SYSTEM_PROMPT},
                {"role": "user", "content": "报错"},
            ]
        }

    def test_diagnostic_prompt_hits_waiting_script(self):
        rule = _match_text_reply(self._diagnostic_body(), default_text_replies())
        assert rule is not None, "诊断提示词没有命中任何文本剧本 ⇒ 假 LLM 会回声 ⇒ 图不挂起"
        assert "[WAITING_FOR_USER_INPUT]" in rule.text, (
            "诊断剧本里没有 WAITING 标记 ⇒ DiagnosticAgent.waiting_for_user 恒 False ⇒ "
            "HITL 永远不触发"
        )

    def test_diagnostic_script_has_report_title(self):
        """⭐ 还要带报告标题 —— 否则 DiagnosticAgent 收不下报告(追问会是空的)。"""
        rule = _match_text_reply(self._diagnostic_body(), default_text_replies())
        assert rule is not None
        assert any(
            t in rule.text for t in ("## 故障定位报告", "## 故障定位方向", "## 需要补充信息")
        ), "诊断剧本缺少报告标题 ⇒ DiagnosticAgent 不把它当报告"

    def test_non_diagnostic_prompt_does_not_hit_waiting_script(self):
        """⭐ 非诊断提示词不该命中 —— 否则普通链路会莫名开始追问。"""
        body = {
            "messages": [
                {"role": "system", "content": "你是一个企业知识库助手。"},
                {"role": "user", "content": "报错"},
            ]
        }
        rule = _match_text_reply(body, default_text_replies())
        assert rule is None or "[WAITING_FOR_USER_INPUT]" not in rule.text


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
