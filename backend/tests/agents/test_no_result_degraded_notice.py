"""
================================================================
模块名: tests/agents/test_no_result_degraded_notice.py
作用: 检索**降级**时必须说"暂时查不了", 而不是"知识库里没有"
================================================================

⭐⭐ 守的是 2026-10-29(批次 8-E)浏览器级走查抓到的一个真缺陷(逐字继承):

  降级档下召回路径全灭(`failed_paths` 非空)⇒ 检索返回 0 条
  ⇒ 用户看到的是「知识库里没有找到相关内容」
  —— 而真相是"**检索能力当前不可用**"。

  ⇒ 把"算不出来"说成"没有", 正是本项目反复禁止的那一类:
    · 办公室: "降级" ≠ "全员空闲"
    · 大盘:   "节点数" 不是被静默降级掉的 0
    · 观测页: "查不到" ≠ "没有"

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/answer_prompt.py`（按 intent 取 profile 话术）
  新落点: `app/agent/kernel/knowledge.py::format_entries` —— 内核**只有一条**
          文档检索路径(规约决策 14), 检索结果统一渲染成工具返回文本,
          模型看到什么就照着说什么。

  ⇒ 不变量原样保留, 只是判据从"某个函数返回了某句话"变成
    "**模型看到的那段文本**里有没有把故障说成没有"。

⚠️ 纪律:
  1. 断言落在**效果**(模型看到的文本必须点明降级 / 必须给出非空说明),
     不是"调用了某个函数"。
  2. ⚠️ **反向断言同样重要**: 正常"没命中"(没有降级)时**不许**加这句 ——
     否则就是在所有答案上撒怀疑, 等于把真降级也淹没了。
"""

from __future__ import annotations

import pytest


def _result(*, entries: int = 0, failed_paths: list[str] | None = None):
    """造一个 `SearchResult`（纯数据，不碰检索后端）。"""
    from app.agent.kernel.knowledge import SearchEntry, SearchResult

    items = tuple(
        SearchEntry(
            index=i + 1,
            source_id=f"pkg_it_support_doc_{i:02d}_chunk_0",
            title=f"文档{i + 1}",
            content=f"正文{i + 1}",
            doc_id=f"pkg_it_support_doc_{i:02d}",
        )
        for i in range(entries)
    )
    return SearchResult(
        entries=list(items),
        failed_paths=list(failed_paths or []),
        total_candidates=len(items),
    )


def _render(result) -> str:
    """模型看到的那段文本（内核唯一的检索结果渲染口）。"""
    from app.agent.kernel.knowledge import format_entries

    return format_entries(result)


# ============================================================
# ① 无结果 ⇒ 必须给说明, 不是空态
# ============================================================


class TestNoResultIsNotAnEmptyState:
    def test_empty_result_renders_a_non_empty_explanation(self):
        """⭐⭐ 「没命中」必须**说**出来 —— 空串/空白等于用户什么都没收到。"""
        text = _render(_result(entries=0))
        assert text.strip(), "无命中时渲染出了空文本 —— 用户看不到任何说明"
        assert "[KB_EMPTY]" in text, (
            f"无命中时没有给出可识别的空态标记: {text!r}"
        )

    def test_empty_result_does_not_claim_the_knowledge_base_is_empty(self):
        """⚠️ 正常没命中可以说"没找到相关资料", 但**不许**说"检索能力不可用" ——
        反过来也一样。这条只钉"不许把没命中说成故障"。"""
        text = _render(_result(entries=0))
        assert "降级" not in text, (
            f"没命中(无降级)却说了降级 —— 往所有答案上撒怀疑: {text!r}"
        )

    def test_empty_result_mentions_the_missing_content(self):
        """说明必须点明"没找到相关内容"，否则模型可能理解成工具报错。"""
        text = _render(_result(entries=0))
        assert "未命中" in text or "没有" in text, (
            f"空态说明没有讲清'没找到相关内容': {text!r}"
        )


# ============================================================
# ② 降级 ⇒ 必须点明"检索路径不可用"
# ============================================================


class TestDegradedRetrievalIsAnnounced:
    def test_degraded_render_mentions_the_degradation(self):
        """⭐⭐ 降级时文本必须点明降级, 且带上失效的路径名。"""
        text = _render(_result(entries=1, failed_paths=["vector", "bm25"]))
        assert "降级" in text, f"降级时没有说明降级: {text!r}"
        assert "vector" in text and "bm25" in text, (
            f"降级说明里没有失效路径名(排查者无从知道哪条路挂了): {text!r}"
        )

    def test_degraded_render_does_not_claim_the_knowledge_base_is_empty(self):
        """⭐ 反向断言: 降级说明**不能**反过来断言"没有找到" ——
        那正是被修掉的那个谎。"""
        text = _render(_result(entries=1, failed_paths=["vector"]))
        assert "没有找到" not in text, (
            f"降级说明里不能说'没有找到' —— 那是在把故障说成没有: {text!r}"
        )

    def test_healthy_render_does_not_mention_degradation(self):
        """⭐ 没降级就不许出现降级字样（否则每条答案都在撒怀疑）。"""
        text = _render(_result(entries=1))
        assert "降级" not in text, f"没降级却说了降级: {text!r}"


# ============================================================
# ③ ⭐ 零命中 + 降级 ⇒ 也必须说降级（最容易骗人的一档）
# ============================================================


class TestZeroHitsWithDegradation:
    def test_zero_hits_with_degraded_paths_still_announces_degradation(self):
        """⭐⭐ 最容易骗人的一档：召回路径全挂 ⇒ 零命中 ⇒ 极容易渲染成
        「知识库未命中相关内容」—— 而真相是"检索能力当前不可用"。

        ⚠️ 这条不许退化成"entries 非空时才检查"：零命中**恰好**是
           "早退分支把降级丢掉"最容易发生的地方。
        """
        text = _render(_result(entries=0, failed_paths=["vector", "bm25"]))
        assert "降级" in text, (
            f"零命中 + 路径全挂时没有说明降级 —— 把故障说成了没有: {text!r}"
        )

    def test_zero_hits_with_degraded_paths_is_not_kb_empty(self):
        """⭐ `[KB_EMPTY]` 是"检索跑了、真的没有"的信号 ——
        路径全挂时**不许**用它（那是把系统故障说成知识缺失）。"""
        text = _render(_result(entries=0, failed_paths=["vector", "bm25"]))
        assert "[KB_EMPTY]" not in text, (
            f"路径全挂却用了 [KB_EMPTY]（'真的没有'的信号）: {text!r}"
        )

    def test_zero_hits_with_degraded_paths_names_the_failed_paths(self):
        text = _render(_result(entries=0, failed_paths=["vector", "bm25"]))
        assert "vector" in text and "bm25" in text, (
            f"降级说明里没有失效路径名（排查者无从知道哪条路挂了）: {text!r}"
        )


# ============================================================
# ④ 唯一出口: 内核只有这一条文档检索渲染路径
# ============================================================


class TestSingleRenderingExit:
    def test_kernel_has_exactly_one_entry_renderer(self):
        """⭐ 口径单一: 模型看到的检索文本只有**一个**渲染口。

        ⚠️ 为什么值得钉住: 渲染口一旦多一个, "降级必须说出来"这条不变量
           就只在一个口子上生效 —— 另一个口子的降级照样被说成"没有"。
        """
        import inspect

        from app.agent.kernel import knowledge

        src = inspect.getsource(knowledge)
        assert "def format_entries(" in src, "内核的检索结果渲染口没了"
        # 渲染口的**调用点**必须只有工具层那一处
        import app.agent.tools.builtin as tools_mod

        tools_src = inspect.getsource(tools_mod)
        assert tools_src.count("format_entries(result)") == 1, (
            "format_entries 的调用点不止一处 —— "
            "检索文本的渲染口必须唯一，否则降级说明会漏"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
