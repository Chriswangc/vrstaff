"""
================================================================
测试: diagnostic_tools.py — 8 个 LangChain @tool 定义
（先有测试 → 实现 → 红绿循环）
================================================================
"""

import os
import sys
import json
import pytest
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T2.1 search_code tool（自主执行）
# ============================================================

def test_search_code_tool_returns_json_string():
    """search_code tool 应返回 JSON 字符串（LangChain tool 规范）"""
    from app.agents.diagnostic_tools import search_code_tool
    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "X.java").write_text(
            "class ClaimCaseController {}\n", encoding="utf-8"
        )
        result = search_code_tool.invoke({"query": "ClaimCaseController", "repo_path": tmpdir})
    parsed = json.loads(result)
    assert isinstance(parsed, list)
    assert len(parsed) >= 1


def test_search_code_tool_handles_missing_repo_gracefully():
    """仓库路径不存在不应抛异常，应返回带错误信息的 JSON"""
    from app.agents.diagnostic_tools import search_code_tool
    result = search_code_tool.invoke({"query": "x", "repo_path": "/nonexistent/path"})
    parsed = json.loads(result)
    assert isinstance(parsed, list)
    assert len(parsed) == 0  # 空结果，不报错


# ============================================================
# T2.2 read_file tool（自主执行）
# ============================================================

def test_read_file_tool_returns_numbered_content():
    """read_file tool 应返回带行号的内容"""
    from app.agents.diagnostic_tools import read_file_tool
    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "X.java").write_text(
            "line1\nline2\nline3\n", encoding="utf-8"
        )
        result = read_file_tool.invoke({
            "file_path": "X.java",
            "start_line": 1,
            "end_line": 3,
            "repo_path": tmpdir,
        })
    assert "1" in result and "line1" in result
    assert "2" in result and "line2" in result
    assert "3" in result and "line3" in result


# ============================================================
# T2.3 search_kb tool（自主执行）
# ============================================================

def test_search_kb_tool_returns_string():
    """search_kb tool 应返回字符串（KB 检索结果）"""
    from app.agents.diagnostic_tools import search_kb_tool
    # patch 函数体内 import 的真实模块路径（延迟导入）
    with patch("app.retrieval.graph_rag.hybrid_retrieve") as mock_ret:
        mock_ret.return_value = {
            "merged": [
                {"content": "故障 ERR-5001: 重启服务解决"},
            ],
            "has_results": True,
        }
        result = search_kb_tool.invoke({"query": "重启服务"})
    assert "ERR-5001" in result
    assert "重启服务解决" in result


def test_search_kb_tool_handles_no_results():
    """KB 无结果时应返回明确提示而非空字符串"""
    from app.agents.diagnostic_tools import search_kb_tool
    with patch("app.retrieval.graph_rag.hybrid_retrieve") as mock_ret:
        mock_ret.return_value = {"merged": [], "has_results": False}
        result = search_kb_tool.invoke({"query": "完全不存在的故障"})
    assert "未找到" in result or "no result" in result.lower() or len(result) > 0


# ============================================================
# T2.4 query_db tool（人工执行）
# ============================================================

def test_query_db_tool_returns_instruction_text():
    """query_db tool 应返回指令文本（不直接执行 SQL）"""
    from app.agents.diagnostic_tools import query_db_tool
    result = query_db_tool.invoke({
        "sql": "SELECT id FROM t_claim_case WHERE case_no = 'X'",
        "expected": "返回 0 行或 1 行",
    })
    # 必须包含 SQL 本身 + 预期说明 + 等待用户指令
    assert "SELECT" in result
    assert "t_claim_case" in result
    assert "贴回" in result or "执行" in result
    # 必须包含 WAITING_FOR_USER_INPUT 标记（Agent 识别为给用户的指令）
    assert "[WAITING_FOR_USER_INPUT]" in result


def test_query_db_tool_blocks_writes():
    """query_db tool 必须阻断非 SELECT 语句（架构层安全）"""
    from app.agents.diagnostic_tools import query_db_tool
    for forbidden in ["DROP", "DELETE", "UPDATE", "INSERT", "TRUNCATE", "ALTER"]:
        result = query_db_tool.invoke({
            "sql": f"{forbidden} FROM t_claim_case",
            "expected": "test",
        })
        # 应被阻断，返回错误信息
        assert forbidden in result and ("禁止" in result or "blocked" in result.lower() or "not allowed" in result.lower())


# ============================================================
# T2.5 search_log tool（人工执行）
# ============================================================

def test_search_log_tool_returns_instruction_text():
    """search_log tool 应返回日志搜索指令"""
    from app.agents.diagnostic_tools import search_log_tool
    result = search_log_tool.invoke({
        "keywords": "OutOfMemoryError",
        "time_window": "2026-09-01 00:00~23:59",
    })
    assert "OutOfMemoryError" in result
    assert "2026-09-01" in result
    assert "[WAITING_FOR_USER_INPUT]" in result
    # 必须包含"如果日志不可用"的降级指引（文本中含"过期保留期"）
    # 必须包含"如果日志不可用"的降级指引
    assert "保留期" in result or "不可用" in result


# ============================================================
# T2.6 conclude tool
# ============================================================

def test_conclude_tool_returns_markdown_report():
    """conclude tool 应返回结构化 Markdown 报告"""
    from app.agents.diagnostic_tools import conclude_tool
    result = conclude_tool.invoke({
        "evidence_chain": "1. [代码] ClaimCaseController.java:2972\n2. [DB] nextval() 返回 0",
        "root_cause": "提交报案时绕过了序列存在性校验",
        "confidence": "high",
        "unverified": "日志已过保留期",
    })
    assert "## 故障定位报告" in result
    assert "ClaimCaseController.java:2972" in result
    assert "提交报案时绕过了序列存在性校验" in result
    assert "high" in result.lower()
    assert "日志已过保留期" in result
    # L4 报告必须含修复建议章节
    assert "修复建议" in result


def test_conclude_tool_accepts_low_confidence():
    """conclude tool 必须支持 low confidence（不强制要求 L4 证据链）"""
    from app.agents.diagnostic_tools import conclude_tool
    result = conclude_tool.invoke({
        "evidence_chain": "1. [代码] UserService.java:45 类似实现",
        "root_cause": "可能原因：缓存过期逻辑",
        "confidence": "low",
        "unverified": "无 traceId 无法关联日志",
    })
    assert "low" in result.lower()
    assert "可能原因" in result
    assert "未取证项" in result or "无 traceId" in result


# ============================================================
# T2.7 ask_user tool
# ============================================================

def test_ask_user_tool_returns_question():
    """ask_user tool 应返回追问文本（不直接获取答案）"""
    from app.agents.diagnostic_tools import ask_user_tool
    result = ask_user_tool.invoke({
        "question": "请提供案件号",
    })
    assert "请提供案件号" in result
    assert "[WAITING_FOR_USER_INPUT]" in result


# ============================================================
# T2.8 give_up tool
# ============================================================

def test_give_up_tool_requires_reason():
    """give_up tool 必须强制 reason 参数（防幻觉：Agent 不得静默放弃）"""
    from app.agents.diagnostic_tools import give_up_tool
    result = give_up_tool.invoke({"reason": "日志已过期 + 无用户可查询的入口"})
    assert "日志已过期" in result
    assert "[DIAGNOSTIC_ENDED]" in result


def test_give_up_tool_handles_empty_reason():
    """give_up tool 应警告空 reason（强制 Agent 说明）"""
    from app.agents.diagnostic_tools import give_up_tool
    result = give_up_tool.invoke({"reason": ""})
    assert "必须" in result or "警告" in result or "WARNING" in result
