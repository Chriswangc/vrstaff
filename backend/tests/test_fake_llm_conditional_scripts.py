"""
================================================================
模块名: tests/test_fake_llm_conditional_scripts.py
作用: 假 LLM 的**条件剧本**必须能按提问分流, 且**不改变默认行为**
================================================================

⭐ 守的是 2026-10-29(批次 8-E)补上的一条能力:
  假 LLM 原本对**所有**提问回同一个 tool_call(旧编排里是"意图恒为 knowledge"),
  于是**依赖提问内容分流**的链路在浏览器层**结构性不可达** ——
  最典型的是 HITL: 旧路径靠意图分流进 diagnostic_gate, 新路径靠内核的
  `ask_user` **工具**触发 `interrupt()`。

  ⇒ 加了 `when_user_text_contains` 条件剧本: 提问里带**口令**才分流。

⚠️⚠️ 这类能力最大的风险是**改坏默认行为** ——
  条件剧本一旦命中就会改变模型的动作; 若条件写得太宽(比如用"排查"这种常见词),
  将来任何恰好含这个词的用例都会被**悄悄改道**, 症状极难定位。
  ⇒ 所以口令必须是**不可能自然出现的字符串**, 且必须由**产品常量**单点定义。

⭐ 本文件同时是"**默认行为没变**"的证据:
  ① 普通提问 → 默认内核剧本(knowledge_search)命中, 条件剧本一个都不命中
  ② 口令提问 → 对应的条件剧本进入候选(ask_user / transfer_to_human / ...)
  ③ 条件剧本**排在默认剧本之后** ⇒ 加条件不改默认

切片 1 迁移说明 (2026-12-06):
  旧诊断链路的「文本剧本」(带 [WAITING_FOR_USER_INPUT] 的自由文本) 已随
  `app/agents/` 一起删除 —— 新的 HITL 是内核的 `ask_user` **工具**
  (假 LLM 回 tool_call, 不是自由文本)。
  ⇒ 那两条守卫 (TestDiagnosticScript) 随功能一起没了 (R1), 理由见
     docs/baseline/slice1-triage-E.md。
"""

from __future__ import annotations

import pytest
from scripts.dev.fake_llm_server import (
    DEFAULT_SCRIPTS,
    DIAG_TRIGGER_TOKEN,
    KERNEL_ASK_TOKEN,
    KERNEL_DOC_TOKEN,
    KERNEL_GRAPH_TOKEN,
    KERNEL_TRANSFER_TOKEN,
    _matching_scripts,
    _script_or_none,
    kernel_tool_names,
)

#: 内核 bind 的工具全集(从**产品源码**抽, 不手抄 —— 手抄的名单会随内核演进悄悄过期)
_KERNEL_TOOLS = [
    {"type": "function", "function": {"name": n}} for n in sorted(kernel_tool_names())
]

#: 内核的 5 个条件口令 → 对应的条件剧本工具名
_KERNEL_CONDITIONAL_SCRIPTS = (
    (KERNEL_ASK_TOKEN, "ask_user"),
    (KERNEL_TRANSFER_TOKEN, "transfer_to_human"),
    (KERNEL_GRAPH_TOKEN, "graph_query"),
    (KERNEL_DOC_TOKEN, "document_read"),
)

#: 所有口令(含旧的排障口令 —— 口令纪律对**任何**口令都成立)
_ALL_TOKENS = (DIAG_TRIGGER_TOKEN,) + tuple(t for t, _ in _KERNEL_CONDITIONAL_SCRIPTS)

_NORMAL_Q = "报销流程是怎样的?"


def _body(user_text: str, tools: list[dict] | None = None) -> dict:
    return {
        "messages": [{"role": "user", "content": user_text}],
        "tools": tools if tools is not None else list(_KERNEL_TOOLS),
    }


def _called_knowledge_search_body(user_text: str) -> dict:
    """历史里已经有一次 knowledge_search 调用 —— 第二步的形状。"""
    body = _body(user_text)
    body["messages"] = [
        {"role": "user", "content": user_text},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_ks",
                    "type": "function",
                    "function": {"name": "knowledge_search", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "content": "检索结果", "tool_call_id": "call_ks"},
    ]
    return body


class TestDefaultBehaviourUnchanged:
    """⭐⭐ 条件剧本**不得**改变默认行为。"""

    def test_normal_question_still_hits_default_kernel_script(self):
        script = _script_or_none(_body(_NORMAL_Q), DEFAULT_SCRIPTS)
        assert script is not None, "普通提问也要有剧本(否则整条链落纯文本)"
        assert script.tool_name == "knowledge_search", (
            f"默认剧本变成了 {script.tool_name!r} —— "
            "条件剧本一旦被排到默认剧本前面, 整条链的行为就被改掉了"
        )

    def test_normal_question_matches_no_conditional_script(self):
        """⭐⭐ 普通提问的候选剧本里**不得**出现任何条件剧本。"""
        candidates = _matching_scripts(DEFAULT_SCRIPTS, list(_KERNEL_TOOLS), _body(_NORMAL_Q))
        names = {c.tool_name for c in candidates}
        assert names == {"knowledge_search"}, (
            f"普通提问的候选剧本是 {sorted(names)} —— "
            "条件剧本的口令写得太宽, 将来含这个词的用例会被悄悄改道"
        )

    def test_default_kernel_script_is_still_unconditional(self):
        """⭐ 默认的知识检索剧本必须**没有**条件 —— 否则它会被口令以外的输入改道。"""
        defaults = [
            s
            for s in DEFAULT_SCRIPTS
            if s.tool_name == "knowledge_search" and s.when_user_text_contains is None
        ]
        assert defaults, "没有无条件的知识检索剧本了 —— 默认行为无处可落"
        assert defaults[0].args["query"] == "{user_text}", (
            "默认剧本的 query 必须用 {user_text} 占位 —— "
            "否则 sources 事件会指向与问题无关的文档"
        )

    def test_conditional_scripts_come_after_the_default_one(self):
        """
        ⭐ 顺序纪律: 无条件默认剧本必须**排在所有条件剧本前面**。

        `_matching_scripts` 是按列表顺序收集候选的 ⇒ 条件剧本排在前面时,
        一个带口令的提问会**先**命中条件剧本, 而普通提问虽然不受影响,
        但"默认剧本"这个语义就再也说不清了。
        """
        default_index = next(
            i
            for i, s in enumerate(DEFAULT_SCRIPTS)
            if s.tool_name == "knowledge_search" and s.when_user_text_contains is None
        )
        conditional_indexes = [
            i
            for i, s in enumerate(DEFAULT_SCRIPTS)
            if s.when_user_text_contains is not None
        ]
        assert conditional_indexes, "没有任何条件剧本 —— 分流能力没了"
        assert default_index < min(conditional_indexes), (
            "无条件默认剧本必须排在所有条件剧本之前 —— "
            f"默认在 {default_index}, 最早的条件的在 {min(conditional_indexes)}"
        )


class TestConditionalDispatch:
    """口令提问要能改道到对应的内核工具。"""

    @pytest.mark.parametrize(
        "token,tool_name",
        _KERNEL_CONDITIONAL_SCRIPTS,
        ids=[t for t, _ in _KERNEL_CONDITIONAL_SCRIPTS],
    )
    def test_token_question_reaches_its_script(self, token, tool_name):
        """⭐ 带口令的提问 ⇒ 对应的条件剧本进入候选。"""
        q = f"{token} 帮我看看"
        candidates = _matching_scripts(DEFAULT_SCRIPTS, list(_KERNEL_TOOLS), _body(q))
        assert tool_name in {c.tool_name for c in candidates}, (
            f"带 {token} 的提问没有命中 {tool_name} 剧本 —— "
            "该链路在浏览器层将结构性不可达"
        )

    @pytest.mark.parametrize(
        "token,tool_name",
        _KERNEL_CONDITIONAL_SCRIPTS,
        ids=[t for t, _ in _KERNEL_CONDITIONAL_SCRIPTS],
    )
    def test_token_question_actually_calls_the_tool_on_the_next_step(self, token, tool_name):
        """
        ⭐⭐ 光"进入候选"不够 —— 必须**真的被选中**。

        内核是「模型一步 ↔ 工具一步」的循环: 第一步命中默认的 knowledge_search,
        第二步(history 里已有 knowledge_search)才轮到条件剧本。
        ⇒ 这里构造**第二步**的请求形状, 断言这一步回的是条件剧本。
        """
        q = f"{token} 帮我看看"
        script = _script_or_none(_called_knowledge_search_body(q), DEFAULT_SCRIPTS)
        assert script is not None, "第二步没有任何剧本 —— 循环会落纯文本收尾"
        assert script.tool_name == tool_name, (
            f"第二步回的是 {script.tool_name!r}, 期望 {tool_name!r} —— "
            "条件剧本虽然进了候选, 但被前面的剧本抢走了"
        )

    def test_token_is_not_a_natural_word(self):
        """⭐⭐ 口令必须是**不可能自然出现**的字符串。

        条件剧本命中就会改变模型动作 —— 用常见词(比如"排查")会让将来
        恰好含这个词的用例被悄悄改道, 症状极难定位(与"模型答错了"长得一样)。
        """
        for token in _ALL_TOKENS:
            assert token.isascii(), f"口令 {token!r} 应当是 ASCII 串 —— 中文词太容易撞车"
            assert len(token) >= 8, f"口令 {token!r} 太短 ⇒ 撞车概率高"
            assert " " not in token, f"口令 {token!r} 里不该有空格(会被提问的措辞打断)"

    def test_tokens_are_distinct(self):
        """两个口令撞车 ⇒ 两条链路互相改道, 且症状极难定位。"""
        assert len(set(_ALL_TOKENS)) == len(_ALL_TOKENS), (
            f"口令有重复: {sorted(_ALL_TOKENS)} —— 撞车的口令会让两条链路互相改道"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
