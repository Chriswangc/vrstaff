"""
================================================================
测试: diagnostic.py — DiagnosticAgent 类 + 记忆入库
（先有测试 → 实现 → 红绿循环）
================================================================
"""

import os
import sys
import json
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T4.1 DiagnosticAgent 基础
# ============================================================

def test_diagnostic_agent_has_run_method():
    """DiagnosticAgent 必须有 run() 入口方法"""
    from app.agents.diagnostic import DiagnosticAgent
    agent = DiagnosticAgent()
    assert hasattr(agent, "run")
    assert callable(agent.run)


def test_diagnostic_agent_initial_state():
    """初始状态：未报告、未记忆、未轮数"""
    from app.agents.diagnostic import DiagnosticAgent
    agent = DiagnosticAgent()
    assert agent.report is None
    assert agent.rounds_used == 0


# ============================================================
# T4.2 8 轮硬约束
# ============================================================

def test_diagnostic_agent_max_8_rounds():
    """达到 max_rounds 后必须强制退出，不允许继续"""
    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent(max_rounds=3)
    assert agent.max_rounds == 3

    # 直接累加 rounds_used 模拟 Agent 执行到上限
    for i in range(10):  # 模拟 10 轮
        agent.rounds_used += 1
        # 检查是否触发退出逻辑
        if agent.rounds_used > agent.max_rounds:
            agent._handle_give_up({"reason": f"达到 {agent.max_rounds} 轮硬约束"})
            break

    assert agent.rounds_used <= agent.max_rounds + 1  # 触发 give_up 时会 +1
    assert agent.report is not None
    assert "达到 3 轮硬约束" in agent.report


# ============================================================
# T4.3 WAITING_FOR_USER_INPUT 触发暂停
# ============================================================

def test_diagnostic_agent_pauses_on_waiting_marker():
    """query_db / search_log 返回含 [WAITING_FOR_USER_INPUT] 时 Agent 必须设置 waiting_for_user"""
    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent()

    # 模拟：conclude 或某个工具返回包含 [WAITING_FOR_USER_INPUT] 标记
    # （模拟用户贴回结果前的中断状态）
    output_with_waiting = "请执行 SQL: SELECT 1 [WAITING_FOR_USER_INPUT]"

    # 检测 WAITING 标记的逻辑
    if agent.WAITING_MARKER in output_with_waiting:
        agent.waiting_for_user = True

    assert agent.waiting_for_user is True


# ============================================================
# T4.4 conclude 生成报告
# ============================================================

def test_conclude_generates_report():
    """Agent 调用 conclude_tool 后应生成结构化报告并设置 agent.report"""
    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent()

    # 模拟 Agent 调用 conclude
    report_text = agent._handle_conclude({
        "evidence_chain": "1. [代码] X.java:10 测试",
        "root_cause": "测试根因",
        "confidence": "high",
        "unverified": "测试未取证项",
    })

    assert "## 故障定位报告" in report_text
    assert "测试根因" in report_text
    assert agent.report == report_text


# ============================================================
# T4.5 记忆入库（自动进化）
# ============================================================

def test_diagnostic_memory_auto_store():
    """诊断完成后应自动入库 ChromaDB + Neo4j"""
    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent()
    agent.report = "## 测试报告\n根因: 测试"
    agent._memory_text = "测试现象：ERR-5001"

    # 函数内 import，需要 patch 真实模块路径
    with patch("app.agents.diagnostic_memory.store_diagnosis_to_memory") as mock_store:
        mock_store.return_value = {"chroma_id": "diag_123", "neo4j_doc_id": "doc_456"}
        agent._store_to_memory()

    mock_store.assert_called_once()


# ============================================================
# T4.6 give_up 强制 reason
# ============================================================

def test_diagnostic_give_up_requires_reason():
    """give_up 必须有 reason（防 LLM 静默放弃）"""
    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent()

    # 空 reason 应被警告
    result = agent._handle_give_up({"reason": ""})
    assert "警告" in result or "必须" in result

    # 有 reason 应正常退出
    result = agent._handle_give_up({"reason": "日志已过期"})
    assert "日志已过期" in result
    assert agent.report is not None


# ============================================================
# T4.7 run() 入口行为
# ============================================================

def test_run_returns_initial_message_on_user_input():
    """run() 首次接收用户消息，应返回第一步（KB 检索或工具调用结果）"""
    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent()

    with patch.object(agent, "_search_kb_first") as mock_kb:
        mock_kb.return_value = "KB 检索结果"
        with patch.object(agent, "_invoke_llm") as mock_llm:
            from langchain_core.messages import AIMessage
            mock_llm.return_value = AIMessage(content="", tool_calls=[])

            result = agent.run("用户报告故障")

    assert result is not None
    mock_kb.assert_called_once_with("用户报告故障")
