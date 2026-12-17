"""
守卫: 黄金集跑的是**内核**，答案取自 `messages[-1]`。

================================================================
守的是什么
================================================================
    2026-12-05 切片 1.8-c：评估层从"跑旧的 20 节点多 agent 图"
    迁到"跑内核（`app/agent/kernel/**`）"。两处最容易出错的接缝：

    1. **取答案的位置变了**：内核没有 `agent_outputs["final"]`，
       最终答案在**消息流的最后一条**（合规层用**同一个 id** 原地替换
       最后一条消息 ⇒ 答案仍然是 `messages[-1]`）。
       ⚠️ 取 `messages[0]` 拿到的是**用户那句提问** ——
          那是"什么都答不上来"的完美伪装：
          "问题里就含 must_include 的关键词"时，全部检查都会假绿。

    2. **检索上下文的形状变了**：内核的 `retrieval_results` 是
       `{"entries": [...]}`，**没有** `context_text` 字段（那是旧图的形状）
       ⇒ 上下文必须从 `entries` 还原，否则 L3/L4 会拿着空证据打分。

================================================================
自证红
================================================================
    `backend/scripts/dev/probe_evaluation_kernel_red.py` 把
    `runner.extract_final_answer` 的 `messages[-1]` 改成 `messages[0]`
    ⇒ 本文件里 `TestExtractFinalAnswer` 必须变红。
"""

from __future__ import annotations

from app.evaluation.runner import extract_context, extract_final_answer
from langchain_core.messages import AIMessage, HumanMessage


class TestExtractFinalAnswer:
    def test_takes_the_last_message(self):
        state = {
            "messages": [
                HumanMessage(content="支付网关有哪些核心功能？"),
                AIMessage(content="第一版草稿"),
                AIMessage(content="支付网关支持支付路由、对账与限流。"),
            ]
        }
        assert extract_final_answer(state) == "支付网关支持支付路由、对账与限流。"

    def test_does_not_take_the_first_message(self):
        """⭐ 取 `messages[0]` = 拿到用户提问 ⇒ 评估会拿问题去判答案质量。"""
        state = {
            "messages": [
                HumanMessage(content="支付网关有哪些核心功能？"),
                AIMessage(content="支付网关支持支付路由、对账与限流。"),
            ]
        }
        answer = extract_final_answer(state)
        assert answer != "支付网关有哪些核心功能？"
        assert "支持支付路由" in answer

    def test_compliance_rewrite_in_place(self):
        """合规层用**同一个 id** 原地替换最后一条消息 ⇒ 答案仍是最后一条。"""
        state = {
            "messages": [
                HumanMessage(content="q"),
                AIMessage(content="原始答案", id="m1"),
                AIMessage(content="原始答案\n\n以上信息仅供参考。", id="m1"),
            ]
        }
        assert extract_final_answer(state).endswith("以上信息仅供参考。")

    def test_empty_state(self):
        assert extract_final_answer({}) == ""
        assert extract_final_answer({"messages": []}) == ""

    def test_non_string_content_is_stringified(self):
        state = {"messages": [AIMessage(content=["块1", "块2"])]}
        assert isinstance(extract_final_answer(state), str)


class TestExtractContext:
    def test_rebuilds_context_from_entries(self):
        """内核的 retrieval_results 没有 context_text ⇒ 必须从 entries 还原。"""
        state = {
            "retrieval_results": {
                "entries": [
                    {"index": 1, "title": "支付网关", "content": "默认限流 1000 QPS。"},
                    {"index": 2, "title": "配置中心", "content": "支持动态推送。"},
                ],
                "failed_paths": [],
                "total_candidates": 2,
            }
        }
        ctx = extract_context(state)
        assert "[1] (支付网关)" in ctx
        assert "默认限流 1000 QPS" in ctx
        assert "[2] (配置中心)" in ctx

    def test_prefers_context_text_when_present(self):
        state = {"retrieval_results": {"context_text": "已有上下文"}}
        assert extract_context(state) == "已有上下文"

    def test_empty_retrieval(self):
        assert extract_context({}) == ""
        assert extract_context({"retrieval_results": {}}) == ""
