"""
================================================================
模块名: tests/agents/test_diagnostic_tool_error_distinguishable.py
作用: 内核工具的「失败」必须与「没找到」**可区分**
================================================================
⚠ 切片 1 改写说明（2026-12-06）:
    本文件原守的是**诊断工具集**（`app/agents/diagnostic_tools.py`）的失败约定。
    诊断链随旧编排删除 ⇒ 守的落点迁到 **app/agent/tools/builtin.py**（内核内置工具）
    与 **app/agent/kernel/knowledge.py**（检索结果渲染）。

    ⚠ 守的不变量**一条都没弱化**，只是换了承重墙:
      旧病: 工具失败返回 `[]` ⇒ 与「确实没有」完全一样 ⇒ 模型据此得出
            「代码里没有这个东西」⇒ 报告写「未找到相关实现」
            ⇒ 用户照着它排查会走进死胡同（**基于一个假否定**下结论）。
      新病: 同一条病在内核里换了个形状 —— 检索路径全挂被报成「知识库未命中」。

守的不变量:
    F1  knowledge_search 失败 ⇒ 返回 `[检索错误] ...` 文本，**不抛**给模型。
    F2  knowledge_search 没命中 ⇒ `[KB_EMPTY] ...`，且**不含**「错误」。
    F3  document_read 失败 ⇒ `[读取错误] ...`；无内容 ⇒ `[DOC_EMPTY] ...`。
    F4  ⭐ 召回路挂掉 ⇒ 结果里带 `[降级] 检索路径不可用: ...` ——
        「部分路挂了」不得与「全部没命中」同形。
    F5  ⭐ 同一套失败约定: 所有工具的失败输出以 `[` 开头（一条可学的规则）。

变异锚点: scripts/dev/probe_kernel_tool_failure_markers_red.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


# ============================================================
# 夹具: 最小包 + 工具上下文
# ============================================================


def _pack():
    from app.packs.models import Pack

    return Pack(id="demo_pack", name="示例包", persona="你是一个演示用的助手。")


def _ctx(**overrides):
    from app.agent.tools.builtin import ToolContext

    base = {
        "pack": _pack(),
        "permitted_doc_ids": None,
        "graph_enabled": True,
        "ask_user_enabled": True,
    }
    base.update(overrides)
    return ToolContext(**base)


def _tool(name: str, ctx=None, **kwargs):
    """按名字取一个内置工具。"""
    from app.agent.tools.builtin import build_builtin_tools

    ctx = ctx or _ctx()
    by_name = {t.name: t for t in build_builtin_tools(ctx)}
    assert name in by_name, f"没有名为 {name} 的内置工具: {sorted(by_name)}"
    return by_name[name]


# ============================================================
# F1: 检索失败 ⇒ 明确标记，且不抛
# ============================================================


class TestKnowledgeSearchFailureIsDistinguishable:
    def test_failure_returns_error_text_and_does_not_raise(self, monkeypatch):
        """⭐ 失败必须返回 `[检索错误]` 文本，不能抛给模型，也不能空着。"""
        from app.agent.kernel import knowledge

        def _boom(*args, **kwargs):
            raise RuntimeError("向量库炸了")

        monkeypatch.setattr(knowledge, "search_documents", _boom)
        out = _tool("knowledge_search").invoke({"query": "报销流程"})

        assert isinstance(out, str), "工具失败必须返回文本（抛出去会让整轮对话炸掉）"
        assert out.startswith("[检索错误]"), f"失败没有 [检索错误] 前缀: {out!r}"

    def test_failure_message_carries_type_and_reason(self, monkeypatch):
        """错误信息要能指认原因（否则模型只能干瞪眼）。"""
        from app.agent.kernel import knowledge

        def _boom(*args, **kwargs):
            raise RuntimeError("向量库炸了")

        monkeypatch.setattr(knowledge, "search_documents", _boom)
        out = _tool("knowledge_search").invoke({"query": "报销流程"})

        assert "RuntimeError" in out, f"错误信息丢了异常类型: {out!r}"
        assert "向量库炸了" in out, f"错误信息丢了原因: {out!r}"

    def test_failure_is_not_reported_as_empty_hit(self, monkeypatch):
        """⭐ 失败与「没找到」必须**同形可辨**：失败时不得出现 `[KB_EMPTY]`。"""
        from app.agent.kernel import knowledge

        def _boom(*args, **kwargs):
            raise RuntimeError("向量库炸了")

        monkeypatch.setattr(knowledge, "search_documents", _boom)
        out = _tool("knowledge_search").invoke({"query": "报销流程"})

        assert "[KB_EMPTY]" not in out, (
            f"失败被报成了「没命中」: {out!r} —— 模型会得出一个**假否定**"
        )


# ============================================================
# F2: 没命中 ⇒ 明确说没命中，且不是错误
# ============================================================


class TestKnowledgeSearchEmptyIsNotAnError:
    def test_no_hit_says_kb_empty(self, monkeypatch):
        from app.agent.kernel import knowledge
        from app.agent.kernel.knowledge import SearchResult

        monkeypatch.setattr(
            knowledge, "search_documents", lambda *a, **k: SearchResult(entries=[])
        )
        out = _tool("knowledge_search").invoke({"query": "完全不存在的问题"})

        assert "[KB_EMPTY]" in out, f"空结果的提示丢了: {out!r}"

    def test_no_hit_is_not_reported_as_error(self, monkeypatch):
        """⭐ 无匹配**不是**降级 —— 它是正常结果。"""
        from app.agent.kernel import knowledge
        from app.agent.kernel.knowledge import SearchResult

        monkeypatch.setattr(
            knowledge, "search_documents", lambda *a, **k: SearchResult(entries=[])
        )
        out = _tool("knowledge_search").invoke({"query": "完全不存在的问题"})

        assert "[检索错误]" not in out, f"没命中被报成了失败: {out!r}"


# ============================================================
# F3: 读深的两条出口
# ============================================================


class TestDocumentReadOutcomes:
    def test_failure_returns_read_error(self, monkeypatch):
        from app.agent.kernel import knowledge

        def _boom(*args, **kwargs):
            raise RuntimeError("存储炸了")

        monkeypatch.setattr(knowledge, "read_document_chunks", _boom)
        out = _tool("document_read").invoke({"doc_id": "doc-a"})

        assert out.startswith("[读取错误]"), f"失败没有 [读取错误] 前缀: {out!r}"

    def test_empty_returns_doc_empty(self, monkeypatch):
        from app.agent.kernel import knowledge

        monkeypatch.setattr(
            knowledge, "read_document_chunks", lambda *a, **k: []
        )
        out = _tool("document_read").invoke({"doc_id": "doc-a"})

        assert out.startswith("[DOC_EMPTY]"), f"空内容没有 [DOC_EMPTY] 前缀: {out!r}"
        assert "[读取错误]" not in out, f"空内容被报成了失败: {out!r}"


# ============================================================
# F4: 降级必须可见（「部分路挂了」≠「全部没命中」）
# ============================================================


class TestDegradedPathIsVisible:
    def test_failed_path_is_reported_in_the_result_text(self):
        """⭐ 有一条召回路挂掉 ⇒ 结果文本里必须点名是哪条路。"""
        from app.agent.kernel.knowledge import SearchEntry, SearchResult, format_entries

        result = SearchResult(
            entries=[
                SearchEntry(index=1, source_id="doc-a_chunk_0", title="标题", content="正文")
            ],
            failed_paths=["vector"],
        )
        text = format_entries(result)

        assert "[降级]" in text, f"降级没有出现在结果文本里: {text!r}"
        assert "vector" in text, f"降级没有点名是哪条路挂了: {text!r}"

    def test_all_paths_failed_must_not_look_like_a_clean_miss(self):
        """⭐⭐ 检索**全挂**时不得报成「知识库未命中」。

        ✅ 切片 1.8-c 已修（2026-12-06）：`app/agent/kernel/knowledge.py::format_entries`
        的空条目分支现在**区分两种空**：
          · 检索跑了、真的没有 ⇒ `[KB_EMPTY] 知识库未命中相关内容`（真否定）
          · 检索路径挂了 ⇒ `[降级] 检索路径不可用: …`（**不出现** `[KB_EMPTY]`）
        ⇒ 这条从「已登记的产品缺口（strict xfail）」变成**活的守卫**。

        ⚠️ 为什么这条值钱：假否定会诱使模型编一个「知识库里没有」的答案，
        而真相是「系统挂了」—— 用户拿到的是**看起来很正常的错误答案**。
        """
        from app.agent.kernel.knowledge import SearchResult, format_entries

        result = SearchResult(entries=[], failed_paths=["vector", "bm25"])
        text = format_entries(result)

        assert "[降级]" in text, (
            f"检索全挂被报成了「没命中」: {text!r} —— "
            "模型会得出一个**假否定**（说知识库里没有，其实系统挂了）"
        )
        assert "[KB_EMPTY]" not in text, f"全挂时仍说成「没命中」: {text!r}"


# ============================================================
# F5: 同一套失败约定（一条可学的规则）
# ============================================================


class TestToolErrorConventionIsConsistent:
    """⭐ 同一个内核里的工具必须用**同一套**失败约定。

    各用各的前缀 ⇒ 模型学不到稳定规则 ⇒ 「看到方括号开头就是失败」
    这条可学的规则一旦破例，漏判只是时间问题。
    """

    def _failed_outputs(self, monkeypatch) -> list[tuple[str, str]]:
        from app.agent.kernel import graph_tool, knowledge

        def _boom(*args, **kwargs):
            raise RuntimeError("炸了")

        monkeypatch.setattr(knowledge, "search_documents", _boom)
        monkeypatch.setattr(knowledge, "read_document_chunks", _boom)
        monkeypatch.setattr(graph_tool, "run_graph_query", _boom)

        ctx = _ctx(transfer_count=2, max_transfers=2)
        outs = [
            ("knowledge_search", _tool("knowledge_search", ctx).invoke({"query": "x"})),
            ("document_read", _tool("document_read", ctx).invoke({"doc_id": "doc-a"})),
            ("graph_query", _tool("graph_query", ctx).invoke({"question": "x"})),
            # 转接次数用尽 ⇒ 工具自己拒绝，也必须用同一套前缀
            ("transfer_to_human", _tool("transfer_to_human", ctx).invoke({})),
        ]
        return outs

    def test_all_tools_use_bracketed_error_prefix(self, monkeypatch):
        """所有工具的失败输出都以 `[` 开头（可用一条规则判失败）。"""
        for name, out in self._failed_outputs(monkeypatch):
            assert out.startswith("["), f"{name} 的失败输出没有前缀: {out!r}"
            assert "错误" in out or "ERROR" in out, (
                f"{name} 的失败输出没表明是错误: {out!r}"
            )

    def test_ask_user_is_excluded_because_it_interrupts(self):
        """⚠ `ask_user` 不在这条约定里 —— 它靠 `interrupt()` 挂起图，
        单独 invoke 会抛 GraphInterrupt（不是「失败」）。

        写在这里是为了避免下一个人以为漏守了它。
        """
        from app.agent.tools.builtin import build_builtin_tools

        names = [t.name for t in build_builtin_tools(_ctx())]
        assert "ask_user" in names
