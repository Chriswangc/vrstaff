"""
================================================================
模块名: tests/agents/test_no_result_degraded_notice.py
作用: 检索**降级**时必须说"暂时查不了", 而不是"知识库里没有"
================================================================

⭐⭐ 守的是 2026-10-29(批次 8-E)浏览器级走查抓到的一个真缺陷:

  降级档下五路召回全灭(`failed_paths` 非空)⇒ 检索返回 0 条
  ⇒ agent 走 no_result_text ⇒ 用户看到的是
      「抱歉, 我目前的知识库中没有找到相关系统文档。」
  —— 而真相是"**检索能力当前不可用**"。

  ⇒ 把"算不出来"说成"没有", 正是本项目反复禁止的那一类:
    · 办公室: "降级" ≠ "全员空闲"
    · 大盘:   "节点数" 不是被静默降级掉的 0
    · 观测页: "查不到" ≠ "没有"
    · 本项目自己的注释也写着: "降级必须可观测, 否则用户拿到降级答案
      却以为那是正常答案"(graph_rag.py::failed_paths)

  ⇒ 而信号**早就有了**(`hybrid_retrieve` 返回 `failed_paths`),
    只是**对话层没人消费**它。

⚠️ 纪律:
  1. 断言落在**效果**(降级时正文必须说出"降级/未完整检索")——
     不是"调用了某个函数"。
  2. ⚠️ **反向断言同样重要**: 正常"没命中"(没有降级)时**不许**加这句 ——
     否则就是在所有答案上撒怀疑, 等于把真降级也淹没了。
"""

from __future__ import annotations

import pytest
from app.agents.answer_prompt import (
    no_result_answer,
    no_result_text,
    retrieval_degraded_notice,
)


class TestDegradedNotice:
    def test_notice_is_empty_without_degradation(self):
        """⚠️ 没降级 ⇒ 空串 (调用方据此不追加任何东西)。"""
        assert retrieval_degraded_notice(None) == ""
        assert retrieval_degraded_notice([]) == ""

    def test_notice_mentions_degradation(self):
        notice = retrieval_degraded_notice(["vector", "bm25"])
        assert notice, "降级时必须给出一句说明"
        assert "降级" in notice, f"说明里没有点明降级: {notice!r}"
        assert "未" in notice and "完整检索" in notice, (
            f"说明没有讲清'知识库没被完整检索': {notice!r}"
        )

    def test_notice_does_not_claim_knowledge_is_empty(self):
        """⭐ 降级说明**不能**反过来断言"知识库里没有" ——
        那正是被修掉的那个谎。"""
        notice = retrieval_degraded_notice(["vector"])
        assert "没有找到" not in notice, (
            f"降级说明里不能说'没有找到' —— 那是在把故障说成没有: {notice!r}"
        )


class TestNoResultAnswer:
    def test_degraded_retrieval_adds_the_notice(self):
        """⭐⭐ 降级时: profile 话术 **+** 降级说明。"""
        text = no_result_answer("knowledge", ["vector", "bm25"])
        assert text.startswith(no_result_text("knowledge")), (
            "降级时不能丢掉 profile 话术本体"
        )
        assert "降级" in text, f"降级时正文没有说明降级: {text!r}"

    def test_clean_no_hit_keeps_the_plain_text(self):
        """⚠️⭐ 正常"没命中"(没降级)时正文**必须**与原来逐字一致 ——
        绝不能在所有答案上撒怀疑。"""
        text = no_result_answer("knowledge", [])
        assert text == no_result_text("knowledge")
        assert "降级" not in text

    def test_missing_failed_paths_key_means_no_notice(self):
        """failed_paths 缺失(老数据/老路径)⇒ 按"没有降级"处理, 不崩。"""
        text = no_result_answer("knowledge", None)
        assert text == no_result_text("knowledge")


class TestAgentsConsumeTheNotice:
    """⭐ 三个检索型 agent 必须都走这个出口 —— 漏一个就又变成"没有"。"""

    @pytest.mark.parametrize("intent_id", ["knowledge", "business", "claim"])
    def test_each_retrieval_intent_has_a_no_result_answer(self, intent_id):
        assert no_result_answer(intent_id, ["vector"]), intent_id

    def test_answer_prompt_module_exposes_one_entry_point(self):
        """⭐ 唯一出口: `no_result_answer` 必须是 agent 们用的那个。"""
        import inspect

        from app.agents import answer_prompt

        src = inspect.getsource(answer_prompt)
        assert "def no_result_answer(" in src
        # ⭐ 不许再有 agent 直接用 no_result_text 当最终答案 ——
        #   那条路没有降级说明。(safety 的兜底另算, 它拿不到检索信息。)
        for agent in ("knowledge", "business", "claim"):
            agent_src = inspect.getsource(
                __import__(f"app.agents.{agent}", fromlist=["x"])
            )
            assert 'no_result_text("' not in agent_src, (
                f"{agent}.py 直接用了 no_result_text ⇒ 检索降级时不会说'暂时查不了'"
            )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
