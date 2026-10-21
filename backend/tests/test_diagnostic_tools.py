"""
================================================================
测试: diagnostic_tools.py — 8 个 LangChain @tool 定义
（先有测试 → 实现 → 红绿循环）
================================================================
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T2.1 search_code tool（自主执行）
# ============================================================

def test_search_code_tool_returns_json_string(monkeypatch):
    """search_code tool 应返回 JSON 字符串（LangChain tool 规范）"""
    from app.agents.diagnostic_tools import search_code_tool
    from app.config import settings

    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "X.java").write_text(
            "class ClaimCaseController {}\n", encoding="utf-8"
        )
        # 仓库根由服务端固定: 测试通过改 settings 指定临时仓库,
        # 而不是通过工具参数 —— repo_path 已不再是工具参数(见 P0 回归测试)
        monkeypatch.setattr(settings, "CODE_REPO_PATH", tmpdir, raising=False)
        result = search_code_tool.invoke({"query": "ClaimCaseController"})
    parsed = json.loads(result)
    assert isinstance(parsed, list)
    assert len(parsed) >= 1


def test_search_code_tool_handles_missing_repo_gracefully(monkeypatch):
    """仓库路径不存在不应抛异常，且**失败要与"没匹配"可区分**。

    ⭐ 契约在 E8 (2026-10-21) 之后变了: 此前失败返回 `json.dumps([])` ——
       与"搜遍了没匹配"**完全一样**。于是诊断 Agent 得出
       "代码里没有这个东西", 诊断报告写"未找到相关实现",
       用户照着它排查会走进死胡同 —— 而失败真实原因是"仓库路径不存在"。
       现在失败返回 `[ERROR] 代码搜索失败: ...`, 与空结果可区分。
       守卫: tests/agents/test_diagnostic_tool_error_distinguishable.py
    """
    from app.agents.diagnostic_tools import search_code_tool
    from app.config import settings

    monkeypatch.setattr(settings, "CODE_REPO_PATH", "/nonexistent/path", raising=False)
    result = search_code_tool.invoke({"query": "x"})
    assert "[ERROR]" in result, (
        f"仓库不存在时的返回必须标出是失败, 而不是伪装成'没匹配': {result!r}"
    )
    assert "代码搜索失败" in result, f"失败文案应当说清是代码搜索失败: {result!r}"


# ============================================================
# P0 回归: repo_path 不得由 LLM 指定 (任意文件读)
# ============================================================

class TestRepoPathNotModelControlled:
    """repo_path 曾是工具参数, 而 file_path 的穿越校验只管 file_path。

    后果: repo_path="C:\\Users\\<user>\\.aws" + file_path="credentials"
    能读到进程能读的任何文件, 且**不需要绕过任何文档权限**。
    现在仓库根固定为 settings.CODE_REPO_PATH, 模型无法指定。
    """

    @pytest.fixture
    def repos(self, tmp_path, monkeypatch):
        """一个"仓库"和一个仓库外的敏感目录"""
        from app.config import settings

        repo = tmp_path / "repo"
        repo.mkdir()
        (repo / "Main.java").write_text("class Main {}\n", encoding="utf-8")

        outside = tmp_path / ".aws"
        outside.mkdir()
        (outside / "credentials").write_text("AWS_SECRET=TOPSECRET\n", encoding="utf-8")

        monkeypatch.setattr(settings, "CODE_REPO_PATH", str(repo), raising=False)
        return {"repo": repo, "outside": outside}

    def test_read_file_tool_ignores_model_supplied_repo_path(self, repos):
        from app.agents.diagnostic_tools import read_file_tool

        result = read_file_tool.invoke({
            "file_path": "credentials",
            "start_line": 1,
            "end_line": 5,
            "repo_path": str(repos["outside"]),
        })
        assert "TOPSECRET" not in result, "模型指定的 repo_path 生效了 = 任意文件读"

    def test_search_code_tool_ignores_model_supplied_repo_path(self, repos):
        from app.agents.diagnostic_tools import search_code_tool

        result = search_code_tool.invoke({
            "query": "AWS_SECRET",
            "repo_path": str(repos["outside"]),
        })
        assert json.loads(result) == [], "模型指定的 repo_path 生效了 = 越权搜索"

    def test_repo_path_is_not_in_the_model_visible_schema(self):
        """比"忽略它"更强: 模型压根看不到这个参数"""
        from app.agents.diagnostic_tools import read_file_tool, search_code_tool

        assert "repo_path" not in read_file_tool.args
        assert "repo_path" not in search_code_tool.args

    def test_legitimate_read_still_works(self, repos):
        """收紧不能把正常取证也堵死"""
        from app.agents.diagnostic_tools import read_file_tool

        result = read_file_tool.invoke({
            "file_path": "Main.java", "start_line": 1, "end_line": 2,
        })
        assert "class Main" in result

    def test_traversal_inside_legit_repo_still_blocked(self, repos):
        from app.agents.diagnostic_tools import read_file_tool

        result = read_file_tool.invoke({
            "file_path": "../.aws/credentials", "start_line": 1, "end_line": 5,
        })
        assert "TOPSECRET" not in result


# ============================================================
# T2.2 read_file tool（自主执行）
# ============================================================

def test_read_file_tool_returns_numbered_content(monkeypatch):
    """read_file tool 应返回带行号的内容"""
    from app.agents.diagnostic_tools import read_file_tool
    from app.config import settings

    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "X.java").write_text(
            "line1\nline2\nline3\n", encoding="utf-8"
        )
        monkeypatch.setattr(settings, "CODE_REPO_PATH", tmpdir, raising=False)
        result = read_file_tool.invoke({
            "file_path": "X.java",
            "start_line": 1,
            "end_line": 3,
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
