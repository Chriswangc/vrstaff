"""
================================================================
测试: code_search.py — ripgrep 封装 + Python fallback
（先有测试 → 实现 → 红绿循环）
================================================================
"""

import os
import sys
import pytest
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.utils.code_search import (
    is_ripgrep_available,
    search_code,
    read_file_lines,
    _infer_match_type,
)


# ============================================================
# T1.1 is_ripgrep_available
# ============================================================

def test_is_ripgrep_available_returns_bool():
    """ripgrep 可用性检测应返回 bool（不抛异常）"""
    result = is_ripgrep_available()
    assert isinstance(result, bool)


# ============================================================
# T1.2 search_code 基础行为
# ============================================================

def test_search_code_raises_when_repo_not_exists():
    """仓库路径不存在应抛 FileNotFoundError（清晰错误而非空结果）"""
    with pytest.raises(FileNotFoundError, match="代码仓库路径不存在"):
        search_code("anything", repo_path="/nonexistent/path/12345")


def test_search_code_returns_list_with_required_keys():
    """搜索返回的每条记录必须包含 file_path/line_number/snippet/match_type"""
    with tempfile.TemporaryDirectory() as tmpdir:
        # 造一个测试文件
        test_file = Path(tmpdir) / "Test.java"
        test_file.write_text(
            "public class Test {\n"
            "    public void ClaimCaseController() {}\n"  # line 2
            "}\n",
            encoding="utf-8",
        )

        results = search_code("ClaimCaseController", repo_path=tmpdir)
        assert isinstance(results, list)
        assert len(results) >= 1
        first = results[0]
        assert "file_path" in first
        assert "line_number" in first
        assert "snippet" in first
        assert "match_type" in first


def test_search_code_respects_max_results():
    """max_results 限制返回条数"""
    with tempfile.TemporaryDirectory() as tmpdir:
        for i in range(20):
            (Path(tmpdir) / f"F{i}.java").write_text(
                f"class Foo{i} {{}}\n", encoding="utf-8"
            )
        results = search_code("Foo", repo_path=tmpdir, max_results=5)
        assert len(results) <= 5


def test_search_code_repo_scope_filter():
    """repo_scope 过滤应该只匹配包含 scope 名称的目录"""
    with tempfile.TemporaryDirectory() as tmpdir:
        Path(tmpdir, "projectA").mkdir()
        Path(tmpdir, "projectA", "X.java").write_text(
            "class Target {}\n", encoding="utf-8"
        )
        Path(tmpdir, "projectB").mkdir()
        Path(tmpdir, "projectB", "X.java").write_text(
            "class Target {}\n", encoding="utf-8"
        )
        results = search_code("Target", repo_path=tmpdir, repo_scope="projectA")
        assert all("projectA" in r["file_path"] for r in results)
        assert not any("projectB" in r["file_path"] for r in results)


def test_search_code_returns_empty_when_no_match():
    """无匹配时返回空列表而非抛异常"""
    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "A.java").write_text("class A {}\n", encoding="utf-8")
        results = search_code("NonExistentSymbol12345", repo_path=tmpdir)
        assert results == []


# ============================================================
# T1.3 search_code 跳过忽略目录
# ============================================================

def test_search_code_skips_node_modules():
    """node_modules 等目录应被跳过（rg --no-ignore + Python fallback 都应跳过）"""
    with tempfile.TemporaryDirectory() as tmpdir:
        Path(tmpdir, "node_modules").mkdir()
        Path(tmpdir, "node_modules", "X.js").write_text(
            "function Target() {}\n", encoding="utf-8"
        )
        Path(tmpdir, "src").mkdir()
        Path(tmpdir, "src", "X.js").write_text(
            "function Target() {}\n", encoding="utf-8"
        )
        results = search_code("Target", repo_path=tmpdir)
        assert all("node_modules" not in r["file_path"] for r in results)
        assert any("src" in r["file_path"] for r in results)


# ============================================================
# T1.4 _infer_match_type
# ============================================================

def test_infer_match_type_class():
    """含 class 关键字应识别为 class"""
    assert _infer_match_type("public class ClaimCaseController {") == "class"
    assert _infer_match_type("public interface MyService {") == "class"


def test_infer_match_type_method():
    """含方法签名应识别为 method"""
    assert _infer_match_type("public void submitCase() {") == "method"


def test_infer_match_type_annotation():
    """@ 开头应识别为 annotation"""
    assert _infer_match_type("@Override") == "annotation"


def test_infer_match_type_fallback():
    """其他情况降级为 text"""
    assert _infer_match_type("普通文本行") == "text"


# ============================================================
# T1.5 read_file_lines
# ============================================================

def test_read_file_lines_returns_numbered_lines():
    """读取结果应带行号"""
    with tempfile.TemporaryDirectory() as tmpdir:
        f = Path(tmpdir) / "X.java"
        f.write_text("line1\nline2\nline3\n", encoding="utf-8")
        result = read_file_lines("X.java", 1, 3, repo_path=tmpdir)
        lines = result.split("\n")
        assert len(lines) == 3
        assert "1" in lines[0] and "line1" in lines[0]
        assert "2" in lines[1] and "line2" in lines[1]
        assert "3" in lines[2] and "line3" in lines[2]


def test_read_file_lines_clamps_to_file_size():
    """end_line 超过文件行数应被 clamp 而非报错"""
    with tempfile.TemporaryDirectory() as tmpdir:
        f = Path(tmpdir) / "X.java"
        f.write_text("a\nb\n", encoding="utf-8")
        result = read_file_lines("X.java", 1, 100, repo_path=tmpdir)
        lines = result.split("\n")
        assert len(lines) == 2  # clamp 到 2 行


def test_read_file_lines_raises_when_file_missing():
    """文件不存在应抛 FileNotFoundError"""
    with tempfile.TemporaryDirectory() as tmpdir:
        with pytest.raises(FileNotFoundError):
            read_file_lines("Nonexistent.java", 1, 10, repo_path=tmpdir)


# ============================================================
# T1.6 search_code file_types 过滤
# ============================================================

def test_search_code_file_types_filter():
    """file_types 参数应过滤指定文件类型"""
    with tempfile.TemporaryDirectory() as tmpdir:
        Path(tmpdir, "A.java").write_text("class Target {}\n", encoding="utf-8")
        Path(tmpdir, "B.py").write_text("class Target: pass\n", encoding="utf-8")
        results = search_code(
            "Target",
            repo_path=tmpdir,
            file_types=[".java"],
        )
        assert all(r["file_path"].endswith(".java") for r in results)
