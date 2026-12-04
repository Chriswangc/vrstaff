"""
================================================================
测试: utils/code_search.py 安全加固 — 防止路径遍历 (P0-06)
================================================================
对应审查报告 Cody §C-06:
  - backend/app/utils/code_search.py:252-256 read_file_lines 中
    full_path = Path(repo_path) / file_path 无路径校验
  - LLM 经诊断 Agent 工具调用可读 ../etc/passwd 等系统敏感文件
目标:
  1. file_path 含 ../ 必须拒绝
  2. file_path 是绝对路径必须拒绝
  3. file_path 跳出 repo_path 必须拒绝
  4. file_path 含 Windows 风格 ..\\ 必须拒绝
  5. 合法相对路径正常工作
================================================================
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def tmp_repo(tmp_path):
    """创建临时仓库结构用于测试"""
    repo = tmp_path / "fake_repo"
    repo.mkdir()
    # 创建测试文件
    (repo / "main.py").write_text("print('hello')\nprint('world')\n", encoding="utf-8")
    sub = repo / "src"
    sub.mkdir()
    (sub / "utils.py").write_text("# utils\n", encoding="utf-8")
    return str(repo)


# ============================================================
# T1: 路径遍历 — 各种恶意路径必须拒绝
# ============================================================

class TestPathTraversalRejection:
    """read_file_lines 必须拒绝跳出仓库的路径"""

    def test_rejects_parent_traversal(self, tmp_repo):
        """../ 跳出仓库必须拒绝"""
        from app.utils.code_search import read_file_lines
        with pytest.raises(ValueError, match="(?i)outside|traversal|escape|invalid|repo"):
            read_file_lines("../../etc/passwd", 1, 5, repo_path=tmp_repo)

    def test_rejects_absolute_path(self, tmp_repo):
        """/etc/passwd 等绝对路径必须拒绝"""
        from app.utils.code_search import read_file_lines
        with pytest.raises(ValueError, match="(?i)outside|traversal|absolute|invalid|repo"):
            read_file_lines("/etc/passwd", 1, 5, repo_path=tmp_repo)

    def test_rejects_windows_absolute_path(self, tmp_repo):
        """C:\\Windows\\... 等 Windows 绝对路径必须拒绝"""
        from app.utils.code_search import read_file_lines
        with pytest.raises(ValueError, match="(?i)outside|traversal|absolute|invalid|repo"):
            read_file_lines("C:\\Windows\\System32\\config\\SAM", 1, 5, repo_path=tmp_repo)

    def test_rejects_deep_traversal(self, tmp_repo):
        """深路径跳回仓库外必须拒绝 (subdir/../../etc)"""
        from app.utils.code_search import read_file_lines
        with pytest.raises(ValueError, match="(?i)outside|traversal|invalid|repo"):
            read_file_lines("subdir/../../../etc/passwd", 1, 5, repo_path=tmp_repo)

    def test_rejects_traversal_via_symlink_target(self, tmp_repo, tmp_path):
        """仓库内文件是 symlink 指向仓库外, 必须拒绝"""
        # 在 tmp_repo 外创建敏感文件
        outside_file = tmp_path / "secret.txt"
        outside_file.write_text("SECRET_DATA", encoding="utf-8")
        # 在 tmp_repo 内创建指向外部的 symlink
        symlink_path = Path(tmp_repo) / "sneaky_link"
        try:
            symlink_path.symlink_to(outside_file)
        except (OSError, NotImplementedError):
            pytest.skip("文件系统不支持 symlink")

        from app.utils.code_search import read_file_lines
        with pytest.raises(ValueError, match="(?i)outside|traversal|invalid|repo|symlink"):
            read_file_lines("sneaky_link", 1, 5, repo_path=tmp_repo)


# ============================================================
# T2: 合法路径正常工作
# ============================================================

class TestLegitimatePaths:
    """read_file_lines 对合法路径正常工作"""

    def test_reads_root_file(self, tmp_repo):
        from app.utils.code_search import read_file_lines
        content = read_file_lines("main.py", 1, 10, repo_path=tmp_repo)
        assert "hello" in content
        assert "world" in content
        # 行号前缀
        assert "   1" in content or "1" in content  # 行号格式

    def test_reads_nested_file(self, tmp_repo):
        from app.utils.code_search import read_file_lines
        content = read_file_lines("src/utils.py", 1, 10, repo_path=tmp_repo)
        assert "utils" in content

    def test_reads_partial_line_range(self, tmp_repo):
        """只读指定行范围"""
        from app.utils.code_search import read_file_lines
        content = read_file_lines("main.py", 2, 2, repo_path=tmp_repo)
        # main.py 第 2 行是 print('world')
        assert "world" in content
        assert "hello" not in content  # 不应包含第 1 行


# ============================================================
# T3: 防回归 — 修复后默认行为不可被绕过
# ============================================================

def test_read_file_lines_does_not_resolve_outside_paths(tmp_repo, tmp_path):
    """即使 file_path 是合法相对路径但通过 symlink 跳出, read_file_lines 必须拒绝"""
    outside_dir = tmp_path / "outside_repo"
    outside_dir.mkdir()
    (outside_dir / "secret.py").write_text("SECRET", encoding="utf-8")
    # 在 tmp_repo 内创建子目录 + symlink
    nested = Path(tmp_repo) / "subdir"
    nested.mkdir()
    sym = nested / "link_out"
    try:
        sym.symlink_to(outside_dir)
    except (OSError, NotImplementedError):
        pytest.skip("文件系统不支持 symlink")

    from app.utils.code_search import read_file_lines
    # 'subdir/link_out/secret.py' 实际指向仓库外
    with pytest.raises(ValueError):
        read_file_lines("subdir/link_out/secret.py", 1, 5, repo_path=tmp_repo)
