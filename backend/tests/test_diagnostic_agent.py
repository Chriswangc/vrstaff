"""agents/diagnostic.py 单元测试 (langgraph 1.x ReAct seam)"""
import sys
import pytest
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessage, ToolMessage

# Module-level fake agent — visible to all tests
_FAKE_AGENT = MagicMock()


def _make_tools(include_conclude=True, include_give_up=True, include_search_kb=True):
    def make(name, ret):
        t = MagicMock()
        t.name = name
        t.invoke.return_value = ret
        return t
    tools = []
    if include_search_kb:
        tools.append(make("search_kb_tool", "KB 命中"))
    if include_conclude:
        tools.append(make("conclude_tool", "## 故障定位报告\n置信度: high"))
    if include_give_up:
        tools.append(make("give_up_tool", "放弃"))
    return tools


def _graph_result(output, n_tool=0):
    """构造 langgraph agent.invoke 的返回: {messages: [ToolMessage*n, AIMessage(output)]}"""
    msgs = [ToolMessage(content="工具结果", tool_call_id=f"call_{i}") for i in range(n_tool)]
    msgs.append(AIMessage(content=output))
    return {"messages": msgs}


@pytest.fixture(autouse=True)
def _reset_modules(monkeypatch):
    """Each test: mock LLM/create_react_agent/DIAGNOSTIC_TOOLS, reset _FAKE_AGENT."""
    _FAKE_AGENT.reset_mock()
    _FAKE_AGENT.invoke.side_effect = None
    import app.agents.diagnostic as diag_mod
    monkeypatch.setattr(diag_mod, "get_llm", lambda **kw: MagicMock())
    monkeypatch.setattr(diag_mod, "create_react_agent", lambda **kw: _FAKE_AGENT)
    # 工具集现在由 build_diagnostic_tools(permitted_doc_ids) 在构造期生成(见 ADR-0001),
    # 模块级 DIAGNOSTIC_TOOLS 只是"工具名清单", 不再是执行路径, 所以这里改 patch 工厂。
    monkeypatch.setattr(diag_mod, "build_diagnostic_tools", lambda *a, **k: _make_tools())
    monkeypatch.setattr(diag_mod.DiagnosticAgent, "_get_agent", lambda self: _FAKE_AGENT)
    return


def test_init_default():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    assert a.max_rounds == 8
    assert a.rounds_used == 0
    assert a.waiting_for_user is False


def test_init_custom_max_rounds():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent(max_rounds=3)
    assert a.max_rounds == 3


def test_search_kb_first_hit():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    result = a._search_kb_first("内存泄露")
    assert result == "KB 命中"


def test_search_kb_first_no_tool():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: []):
        a = DiagnosticAgent()
        result = a._search_kb_first("anything")
    assert result == ""


def test_run_kb_hit_short_circuits():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    out = a.run("内存泄露")
    assert "KB 命中" in out


def test_run_kb_empty_falls_through_to_loop():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: _make_tools(include_search_kb=False)):
        _FAKE_AGENT.invoke.return_value = _graph_result("## 故障定位报告", n_tool=2)
        a = DiagnosticAgent()
        out = a.run("磁盘满了")
    assert "故障定位报告" in out
    assert a.rounds_used == 2
    assert a.report == "## 故障定位报告"


def test_run_loop_sets_waiting_marker():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: _make_tools(include_search_kb=False)):
        _FAKE_AGENT.invoke.return_value = _graph_result("请提供日志 [WAITING_FOR_USER_INPUT]")
        a = DiagnosticAgent()
        a.run("测试")
    assert a.waiting_for_user is True


def test_run_loop_sets_waiting_marker_from_tool_output():
    """工具原文含 WAITING 标记也应暂停(LLM 复述标记或直接转发都算)"""
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: _make_tools(include_search_kb=False)):
        _FAKE_AGENT.invoke.return_value = _graph_result(
            "请在数据库执行上述查询", n_tool=1
        )
        # 工具消息原文带标记
        tool_msg = ToolMessage(
            content="[WAITING_FOR_USER_INPUT] 请执行 SQL: SELECT 1", tool_call_id="call_0"
        )
        _FAKE_AGENT.invoke.return_value = {
            "messages": [tool_msg, AIMessage(content="请在数据库执行上述查询")]
        }
        a = DiagnosticAgent()
        a.run("测试")
    assert a.waiting_for_user is True


def test_run_loop_handles_exception():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: _make_tools(include_search_kb=False)):
        _FAKE_AGENT.invoke.side_effect = RuntimeError("LLM 401")
        a = DiagnosticAgent()
        out = a.run("测试")
    assert "诊断出错" in out
    assert "RuntimeError" in out


def test_run_loop_needs_more_info_does_not_store(monkeypatch):
    from app.agents.diagnostic import DiagnosticAgent
    store_called = []
    monkeypatch.setattr("app.agents.diagnostic.DiagnosticAgent._store_to_memory", lambda self: store_called.append("called"))
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: _make_tools(include_search_kb=False)):
        _FAKE_AGENT.invoke.return_value = _graph_result("## 需要补充信息\n请提供日志")
        a = DiagnosticAgent()
        a.run("测试")
    assert store_called == []


def test_handle_conclude_stores_and_returns_report(monkeypatch):
    from app.agents.diagnostic import DiagnosticAgent
    monkeypatch.setattr("app.agents.diagnostic.DiagnosticAgent._store_to_memory", lambda self: None)
    a = DiagnosticAgent()
    a.report = None
    out = a._handle_conclude({"root_cause": "OOM"})
    assert "故障定位报告" in out
    assert a.report is not None


def test_handle_conclude_no_tool_returns_error():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: []):
        a = DiagnosticAgent()
        out = a._handle_conclude({})
    assert out == "[ERROR] conclude_tool 未注册"


def test_handle_give_up_returns_reason():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    out = a._handle_give_up({"reason": "无信息"})
    assert out == "放弃"
    assert a.report == "放弃"


def test_handle_give_up_no_tool_returns_error():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: []):
        a = DiagnosticAgent()
        out = a._handle_give_up({})
    assert out == "[ERROR] give_up_tool 未注册"


def test_extract_confidence_high():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    a.report = "结论：内存泄露。置信度: high"
    assert a._extract_confidence() == "high"


def test_extract_confidence_medium():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    a.report = "L3 中置信度: medium"
    assert a._extract_confidence() == "medium"


def test_extract_confidence_low():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    a.report = "L2"
    assert a._extract_confidence() == "low"


def test_extract_confidence_unknown():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    a.report = "随便写的报告"
    assert a._extract_confidence() == "unknown"


def test_extract_confidence_no_report():
    from app.agents.diagnostic import DiagnosticAgent
    a = DiagnosticAgent()
    a.report = None
    assert a._extract_confidence() == "unknown"


def test_store_to_memory_swallows_exception(monkeypatch):
    from app.agents.diagnostic import DiagnosticAgent
    fake_mod = MagicMock()
    fake_mod.store_diagnosis_to_memory.side_effect = RuntimeError("DB down")
    monkeypatch.setitem(sys.modules, "app.agents.diagnostic_memory", fake_mod)
    a = DiagnosticAgent()
    a.report = "report"
    a._store_to_memory()
    assert fake_mod.store_diagnosis_to_memory.called


def test_step_increments_rounds():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: _make_tools(include_search_kb=False)):
        # 单步 = 一次工具调用 + 一次模型回复
        _FAKE_AGENT.invoke.return_value = _graph_result("继续", n_tool=1)
        a = DiagnosticAgent()
        a._step()
    assert a.rounds_used == 1


def test_step_exceeds_max_calls_give_up():
    from app.agents.diagnostic import DiagnosticAgent
    with patch("app.agents.diagnostic.build_diagnostic_tools", lambda *a, **k: _make_tools()):
        a = DiagnosticAgent(max_rounds=2)
        a.rounds_used = 5
        a._step()
    # give_up_tool was invoked -> report set
    assert a.report is not None
    assert "放弃" in a.report
