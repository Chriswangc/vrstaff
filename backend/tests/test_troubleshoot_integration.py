"""
================================================================
测试: troubleshoot.py 集成 DiagnosticAgent
（验证 KB 未命中时正确进入诊断模式）
================================================================
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T5.1 troubleshoot.py 已导入 DiagnosticAgent（不延迟导入失败）
# ============================================================

def test_troubleshoot_imports_diagnostic_agent():
    """troubleshoot.py 必须能引用 DiagnosticAgent（通过模块内 import）"""
    # 触发 troubleshoot.py 模块加载（确保 _diagnose_with_agent 方法存在）
    from app.agents import troubleshoot
    # 方法存在 + 方法 docstring 或源码含 DiagnosticAgent 引用
    src = open(troubleshoot.__file__, encoding="utf-8").read()
    assert "DiagnosticAgent" in src, "troubleshoot.py 缺少 DiagnosticAgent 引用"
    assert hasattr(troubleshoot.TroubleshootingAgent, "_diagnose_with_agent"), \
        "缺少 _diagnose_with_agent 方法"


# ============================================================
# T5.2 KB 未命中时进入诊断模式
# ============================================================

def test_troubleshoot_uses_diagnostic_when_kb_misses():
    """KB 检索 high_risk 时调用 DiagnosticAgent.run() 而非返回空"""
    from app.agents.troubleshoot import TroubleshootingAgent
    from langchain_core.messages import HumanMessage

    agent = TroubleshootingAgent()

    # mock GroundedReAct 检索返回无结果
    with patch("app.agents.troubleshoot.grounded_retrieve") as mock_retrieve:
        mock_retrieve.return_value = {
            "merged": [], "has_results": False, "is_high_risk": True,
            "context_text": "未找到相关上下文",
            "vector_results": [], "bm25_results": [], "graph_results": [],
            "reranked": False,
        }
        with patch.object(agent, "_diagnose_with_agent") as mock_diag:
            mock_diag.return_value = ("## 诊断报告\n根因: 测试", False)

            result = agent({"messages": [HumanMessage(content="故障")], "intent": "troubleshoot"})

    mock_diag.assert_called_once()
    assert "诊断报告" in result["agent_outputs"]["troubleshoot"]


def test_troubleshoot_returns_kb_answer_when_kb_hits():
    """KB 有结果时直接返回 KB 检索结果，不进入诊断"""
    from app.agents.troubleshoot import TroubleshootingAgent
    from langchain_core.messages import HumanMessage

    agent = TroubleshootingAgent()

    with patch("app.agents.troubleshoot.grounded_retrieve") as mock_retrieve:
        mock_retrieve.return_value = {
            "merged": [{"content": "KB 命中: 重启服务"}],
            "has_results": True, "is_high_risk": False,
            "context_text": "KB 命中: 重启服务",
            "vector_results": [{"content": "KB 命中: 重启服务"}],
            "bm25_results": [], "graph_results": [], "reranked": False,
        }
        # KB 命中 → 直接生成回答（调用 LLM），不进入诊断
        with patch("app.agents.troubleshoot.get_llm") as mock_llm:
            from langchain_core.messages import AIMessage
            mock_llm.return_value.invoke.return_value = AIMessage(content="根据 KB：重启服务")
            with patch.object(agent, "_diagnose_with_agent") as mock_diag:
                result = agent({"messages": [HumanMessage(content="故障")], "intent": "troubleshoot"})

        mock_diag.assert_not_called()
        assert "重启服务" in result["agent_outputs"]["troubleshoot"]


# ============================================================
# T5.3 _diagnose_with_agent 调用 DiagnosticAgent.run
# ============================================================

def test_diagnose_with_agent_passes_user_message():
    """_diagnose_with_agent 必须提取用户消息传给 DiagnosticAgent"""
    from app.agents.troubleshoot import TroubleshootingAgent
    from langchain_core.messages import HumanMessage

    agent = TroubleshootingAgent()

    # patch diagnostic 模块里的 DiagnosticAgent（lazy import 路径）
    with patch("app.agents.diagnostic.DiagnosticAgent") as mock_class:
        mock_instance = MagicMock()
        mock_instance.run.return_value = "## 报告"
        mock_instance.waiting_for_user = False
        mock_class.return_value = mock_instance

        state = {"messages": [HumanMessage(content="ERR-5001 故障")]}
        report, waiting = agent._diagnose_with_agent(state)

    # 验证传入了用户消息（而不是空字符串）
    call_args = mock_instance.run.call_args
    assert "ERR-5001" in call_args[0][0]
    assert report == "## 报告"
    assert waiting is False


# ============================================================
# T5.4 错误处理：诊断 Agent 异常不崩溃
# ============================================================

def test_diagnose_with_agent_handles_exceptions():
    """DiagnosticAgent.run() 异常时应返回错误消息而非崩溃"""
    from app.agents.troubleshoot import TroubleshootingAgent
    from langchain_core.messages import HumanMessage

    agent = TroubleshootingAgent()

    with patch("app.agents.diagnostic.DiagnosticAgent") as mock_class:
        mock_instance = MagicMock()
        mock_instance.run.side_effect = RuntimeError("LLM 服务挂了")
        mock_class.return_value = mock_instance

        state = {"messages": [HumanMessage(content="故障")]}
        report, waiting = agent._diagnose_with_agent(state)

    # 应返回错误消息而不是抛异常
    assert "故障排查出错" in report or "诊断" in report
    assert waiting is False
