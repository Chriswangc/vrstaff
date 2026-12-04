"""E8 守卫: 工具的"失败"必须与"没找到"**可区分**。

背景 (方案 E8):
    search_code_tool 此前在异常时返回 `json.dumps([])` ——
    与"确实没有匹配"返回的**完全一样**。

    后果比"工具报错"本身严重: Agent 读到 [] 就得出结论
    "代码里没有这个东西", 于是诊断报告写"未找到相关实现"。
    而真相是"搜索工具炸了"(仓库没配 / 路径不对 / 权限不足)。
    诊断报告于是**基于一个假否定**得出根因, 用户照着它排查会走进死胡同。

    处置: 与本文件其余工具的既有约定对齐 ——
      · read_file_tool → "[ERROR] 读取失败: ..."
      · _kb_search     → "[KB_ERROR] 检索失败: ..."
      · search_code_tool → "[ERROR] 代码搜索失败: ..."

⭐ 守卫同时钉住"无匹配仍然是 []" —— 那是对的, 真的没有就是没有,
   把它改成错误态反而会教 Agent 忽略错误前缀。
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest


def _invoke(**kwargs):
    """调用被 @tool 装饰的 search_code_tool"""
    from app.agents.diagnostic_tools import search_code_tool

    args = {"query": "PaymentGateway"}
    args.update(kwargs)
    return search_code_tool.invoke(args)


class TestSearchCodeFailureIsDistinguishable:
    def test_failure_returns_error_text_not_empty_list(self):
        """⭐ 失败必须返回 [ERROR] 文本, 不能返回 []"""
        with patch("app.agents.diagnostic_tools._search_code") as mock_search:
            mock_search.side_effect = RuntimeError("仓库路径不存在")
            out = _invoke()

        assert out != "[]", "失败仍返回空 list —— 与'无匹配'不可区分"
        assert out.startswith("[ERROR]"), f"失败没有 [ERROR] 前缀: {out!r}"

    def test_failure_message_carries_type_and_reason(self):
        """错误信息要能指认原因 (否则 Agent 只能干瞪眼)"""
        with patch("app.agents.diagnostic_tools._search_code") as mock_search:
            mock_search.side_effect = RuntimeError("仓库路径不存在")
            out = _invoke()

        assert "RuntimeError" in out, f"错误信息丢了异常类型: {out!r}"
        assert "仓库路径不存在" in out, f"错误信息丢了原因: {out!r}"

    def test_failure_is_not_valid_json_array(self):
        """失败输出不该能被当成结果数组解析 —— 否则下游 JSON.parse 会误判"""
        with patch("app.agents.diagnostic_tools._search_code") as mock_search:
            mock_search.side_effect = RuntimeError("炸了")
            out = _invoke()

        with pytest.raises(json.JSONDecodeError):
            json.loads(out)

    def test_does_not_raise(self):
        """工具失败不抛异常 —— 抛出去会让整个 ReAct 循环中断"""
        with patch("app.agents.diagnostic_tools._search_code") as mock_search:
            mock_search.side_effect = RuntimeError("炸了")
            out = _invoke()

        assert isinstance(out, str)


class TestSearchCodeSuccessUnchanged:
    def test_no_match_is_still_empty_json_list(self):
        """⭐ 无匹配仍然是 [] —— 真的没有就是没有"""
        with patch("app.agents.diagnostic_tools._search_code") as mock_search:
            mock_search.return_value = []
            out = _invoke()

        assert out == "[]"

    def test_matches_are_returned_as_json(self):
        rows = [{"file_path": "a.py", "line_number": 12, "snippet": "x", "match_type": "def"}]
        with patch("app.agents.diagnostic_tools._search_code") as mock_search:
            mock_search.return_value = rows
            out = _invoke()

        assert json.loads(out) == rows

    def test_no_match_is_not_an_error(self):
        """无匹配**不是**降级 —— 它是正常结果"""
        with patch("app.agents.diagnostic_tools._search_code") as mock_search:
            mock_search.return_value = []
            out = _invoke()

        assert not out.startswith("[ERROR]")


class TestToolErrorConventionIsConsistent:
    """⭐ 同一个模块里的工具必须用**同一套**失败约定

    三个工具各用各的前缀会让 Agent 学不到稳定的规则 ——
    "看到方括号开头就是失败"这条可学的规则一旦破例, 就会漏判。
    """

    def test_all_tools_use_bracketed_error_prefix(self):
        """所有工具的失败输出都以 '[' 开头 (可用一条规则判失败)"""
        from app.agents import diagnostic_tools as dt

        with patch.object(dt, "_search_code", side_effect=RuntimeError("炸了")), \
             patch.object(dt, "_read_file_lines", side_effect=RuntimeError("炸了")), \
             patch("app.retrieval.graph_rag.hybrid_retrieve",
                   side_effect=RuntimeError("炸了")):
            search_out = dt.search_code_tool.invoke({"query": "x"})
            read_out = dt.read_file_tool.invoke(
                {"file_path": "a.py", "start_line": 1, "end_line": 2}
            )
            kb_out = dt.build_diagnostic_tools(permitted_doc_ids=None)[0].invoke(
                {"query": "x"}
            )

        for name, out in (
            ("search_code_tool", search_out),
            ("read_file_tool", read_out),
            ("search_kb_tool", kb_out),
        ):
            assert out.startswith("["), f"{name} 的失败输出没有前缀: {out!r}"
            assert "ERROR" in out.upper(), f"{name} 的失败输出没表明是错误: {out!r}"

    def test_read_file_tool_error_prefix_unchanged(self):
        """回归: read_file_tool 的既有前缀不要被这次改动带偏"""
        from app.agents import diagnostic_tools as dt

        with patch.object(dt, "_read_file_lines", side_effect=RuntimeError("炸了")):
            out = dt.read_file_tool.invoke(
                {"file_path": "a.py", "start_line": 1, "end_line": 2}
            )
        assert out.startswith("[ERROR]")
