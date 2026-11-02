"""
================================================================
模块名: tests/agents/test_diagnostic_tool_scope_binding.py
作用: 诊断/内置工具集必须能被 LangGraph 的 ToolNode 接受 + scope 绑定契约
================================================================

⭐⭐ 守的是 2026-10-29 浏览器级走查抓到的一个**真缺陷**(不是测试基建问题):

  排障提问确实路由进了 troubleshooting agent, 但后端日志里是:
      诊断启动失败: TypeError: functools.partial(<function _kb_search ...>,
                     permitted_doc_ids=[]) is not a module, class, method, or function.

  根因: `build_search_kb_tool` 用 `functools.partial` 当 StructuredTool 的 func,
  而 LangGraph 的 `ToolNode.__init__` → `_get_all_injected_args(tool)` →
  `get_type_hints(tool.func)` 要求 func 是**真函数**(它要读 func.__globals__
  才能解析标注) ⇒ TypeError ⇒ **诊断 Agent 的 ReAct 图永远建不起来**。

  ⭐⭐ 而这个异常被 `_diagnose_with_agent` 的 `except Exception` 吞成一段
    "诊断模式启动失败" 的文案 ⇒ `waiting_for_user` 恒 False ⇒
    **图永远不会挂起** ⇒ HITL 诊断追问这条旗舰链路**从来没真正工作过**,
    而且**不会让任何既有测试变红**(症状是"用户看到一段错误文案",
    看起来像"模型答不上来")。

  ⇒ 这就是本项目的"不报错"家族的又一名成员。

设计说明:
  1. 断言落在**效果**(工具集能被图接受 / scope 真的进了检索调用),
     不是"实现用的是闭包不是 partial"(那是写法)。
  2. ⚠️ 守卫必须**能红**: 改回 `functools.partial` ⇒ 第一条立刻红。
"""

from __future__ import annotations

import pytest
from app.agents.diagnostic_tools import build_diagnostic_tools, build_search_kb_tool
from app.agents.tools.registry import builtin_tools


class TestToolSetsAreAcceptedByLangGraph:
    """⭐ 曾经的崩点: ToolNode 建不起来 ⇒ 整个诊断链路进不去。"""

    def test_diagnostic_tools_are_accepted_by_tool_node(self):
        """诊断工具集必须能被 ToolNode 接受。

        ⚠️ 这一条就是缺陷的**原始崩点** —— `create_react_agent` 内部做的
        就是 `ToolNode([t for t in tools if not isinstance(t, dict)])`。
        """
        from langgraph.prebuilt.tool_node import ToolNode

        tools = build_diagnostic_tools([])
        node = ToolNode(tools)  # ⭐ 曾经抛 TypeError(functools.partial ...)
        assert node is not None

    def test_builtin_tools_are_accepted_by_tool_node(self):
        """⭐ 内置工具集同样要能进 ToolNode。

        这条现在**侥幸**没事(它走 bind_tools, 只读 args_schema),
        但它是**同一颗哑弹** —— 哪天这个工具集被送进 ReAct/ToolNode 就会重蹈覆辙。
        """
        from langgraph.prebuilt.tool_node import ToolNode

        node = ToolNode(builtin_tools())
        assert node is not None

    def test_no_tool_uses_a_bare_partial_as_func(self):
        """⭐ 没有任何工具把 `functools.partial` 直接当 func。

        这是上面两条的**根因断言**: `get_type_hints` 对 partial 一律抛 TypeError,
        而它只会在"这个工具集被送进 ToolNode"时才触发 —— 那时已经晚了。
        """
        import functools

        for tool in [*build_diagnostic_tools([]), *builtin_tools()]:
            func = getattr(tool, "func", None)
            assert not isinstance(func, functools.partial), (
                f"工具 {tool.name} 的 func 是 functools.partial —— "
                f"LangGraph 的 ToolNode 会对它调 get_type_hints(func) 并抛 TypeError"
            )


class TestScopeBinding:
    """scope(检索范围)是**权限边界**, 绑定契约不能被"顺手改"掉。"""

    @staticmethod
    def _capture_scope(monkeypatch) -> dict:
        """把 hybrid_retrieve 换成记录 scope 的假实现。"""
        seen: dict = {}

        def fake_hybrid_retrieve(query, linked_entities=None, top_k=5, permitted_doc_ids=None):
            seen["scope"] = permitted_doc_ids
            return {"merged": [{"source": "s", "content": "c"}]}

        monkeypatch.setattr("app.retrieval.graph_rag.hybrid_retrieve", fake_hybrid_retrieve)
        return seen

    def test_search_kb_tool_passes_scope_to_retrieval(self, monkeypatch):
        """scope 真的进了检索调用 —— 闭包不是白写的。"""
        seen = self._capture_scope(monkeypatch)
        tool = build_search_kb_tool(["doc-a"])
        tool.invoke({"query": "报销流程"})
        assert seen.get("scope") == ["doc-a"], (
            f"检索收到的 scope 是 {seen.get('scope')!r}, 期望 ['doc-a'] —— "
            f"范围没绑进去 = 检索不受权限约束"
        )

    def test_search_kb_tool_scope_is_a_snapshot(self, monkeypatch):
        """⚠️ scope 是**构造那一刻的快照**, 不是活引用。

        检索范围是权限边界: 调用方事后改了列表, 工具看到的范围也跟着变
        ⇒ 等于"范围可变"。之前的 `functools.partial` 抓的正是**引用**。
        """
        seen = self._capture_scope(monkeypatch)
        scope = ["doc-a"]
        tool = build_search_kb_tool(scope)
        scope.append("doc-b")  # 调用方事后改了

        tool.invoke({"query": "报销流程"})
        assert seen.get("scope") == ["doc-a"], (
            f"scope 跟着调用方的列表变了: {seen.get('scope')!r} —— "
            f"权限范围必须是构造那一刻的快照"
        )

    def test_empty_scope_is_not_treated_as_none(self, monkeypatch):
        """⚠️ `[]` 与 `None` 语义不同: `[]` = 对所有文档都无权, `None` = 不过滤。

        `[]` 被当成 `None` ⇒ 零权限用户拿到全量语料 ⇒ **权限旁路**。
        """
        seen = self._capture_scope(monkeypatch)
        tool = build_search_kb_tool([])
        tool.invoke({"query": "报销流程"})
        assert seen.get("scope") == [], (
            f"空 scope 被当成了 {seen.get('scope')!r} —— "
            f"'对所有文档都无权' 被降级成了 '不过滤'"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
