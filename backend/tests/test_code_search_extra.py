"""app/utils/code_search.py 额外覆盖 — _infer_match_type, read_file_lines, search_code 入口"""
import json
from unittest.mock import MagicMock, patch


def test_infer_match_type_class_python():
    from app.utils.code_search import _infer_match_type
    assert _infer_match_type("class UserService:") == "class"


def test_infer_match_type_class_java():
    from app.utils.code_search import _infer_match_type
    assert _infer_match_type("public class FooController {") == "class"


def test_infer_match_type_interface():
    from app.utils.code_search import _infer_match_type
    assert _infer_match_type("interface UserRepo {") == "class"


def test_infer_match_type_method_python():
    from app.utils.code_search import _infer_match_type
    assert _infer_match_type("def search():") == "method"


def test_infer_match_type_method_js():
    from app.utils.code_search import _infer_match_type
    assert _infer_match_type("function search() {") == "method"


def test_infer_match_type_method_bare_parens():
    from app.utils.code_search import _infer_match_type
    # contains both ( and ) triggers method
    assert _infer_match_type("foo() bar") == "method"


def test_infer_match_type_annotation():
    from app.utils.code_search import _infer_match_type
    assert _infer_match_type("@Override") == "annotation"


def test_infer_match_type_controller_keyword():
    from app.utils.code_search import _infer_match_type
    # No parens, but contains Controller → class
    assert _infer_match_type("UserController declaration") == "class"
    assert _infer_match_type("OrderService impl") == "class"
    assert _infer_match_type("UserMapper for db") == "class"


def test_infer_match_type_text_fallback():
    from app.utils.code_search import _infer_match_type
    assert _infer_match_type("plain text line") == "text"


def test_is_ripgrep_available_yes():
    from app.utils import code_search
    with patch.object(code_search.shutil, "which", return_value="/usr/bin/rg"):
        assert code_search.is_ripgrep_available() is True


def test_is_ripgrep_available_no():
    from app.utils import code_search
    with patch.object(code_search.shutil, "which", return_value=None):
        assert code_search.is_ripgrep_available() is False


def test_read_file_lines_success(tmp_path):
    from app.utils.code_search import read_file_lines
    f = tmp_path / "code.py"
    f.write_text("line1\nline2\nline3\nline4\n", encoding="utf-8")
    out = read_file_lines("code.py", 2, 3, repo_path=str(tmp_path))
    assert "2  line2" in out
    assert "3  line3" in out
    assert "line1" not in out


def test_read_file_lines_clamps_end(tmp_path):
    from app.utils.code_search import read_file_lines
    f = tmp_path / "tiny.py"
    f.write_text("a\nb\n", encoding="utf-8")
    out = read_file_lines("tiny.py", 1, 999, repo_path=str(tmp_path))
    assert "1  a" in out
    assert "2  b" in out
    # Should not crash on out-of-range end_line
    assert "999" not in out


def test_read_file_lines_missing_file(tmp_path):
    import pytest
    from app.utils.code_search import read_file_lines
    with pytest.raises(FileNotFoundError):
        read_file_lines("nonexistent.py", 1, 10, repo_path=str(tmp_path))


def test_search_code_missing_repo():
    import pytest
    from app.utils.code_search import search_code
    with pytest.raises(FileNotFoundError):
        search_code("foo", repo_path="/nonexistent/path/here")


def test_search_code_uses_ripgrep(tmp_path):
    """When ripgrep is available, subprocess is called."""
    from app.utils import code_search
    fake_root = tmp_path
    fake_root.mkdir(exist_ok=True)
    rg_json = json.dumps({"type": "match", "data": {
        "path": {"text": "src/x.java"}, "line_number": 10,
        "lines": {"text": "class Foo"}, "submatches": []
    }})
    fake_result = MagicMock(returncode=0, stdout=rg_json + "\n", stderr="")
    with patch.object(code_search, "is_ripgrep_available", return_value=True), \
         patch.object(code_search.subprocess, "run", return_value=fake_result):
        out = code_search.search_code("Foo", repo_path=str(fake_root), file_types=[".java"])
    assert len(out) >= 1
    assert out[0]["file_path"] == "src/x.java"
    assert out[0]["line_number"] == 10


def test_search_code_ripgrep_timeout():
    """subprocess.TimeoutExpired → returns []."""
    import subprocess

    from app.utils import code_search
    with patch.object(code_search, "is_ripgrep_available", return_value=True), \
         patch.object(code_search.subprocess, "run",
                      side_effect=subprocess.TimeoutExpired("rg", 30)):
        out = code_search.search_code("x", repo_path=str(code_search.Path(".")))
    assert out == []


def test_search_code_ripgrep_no_match():
    """ripgrep returns no matches → empty result list."""
    from app.utils import code_search
    fake_result = MagicMock(returncode=1, stdout="", stderr="")
    with patch.object(code_search, "is_ripgrep_available", return_value=True), \
         patch.object(code_search.subprocess, "run", return_value=fake_result):
        out = code_search.search_code("nonexistent_xyz", repo_path=str(code_search.Path(".")))
    assert out == []


def test_search_code_python_fallback(tmp_path):
    """When ripgrep unavailable, uses Python string scan."""
    from app.utils import code_search
    (tmp_path / "a.py").write_text("hello world\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("no match here\n", encoding="utf-8")
    with patch.object(code_search, "is_ripgrep_available", return_value=False):
        out = code_search.search_code("hello", repo_path=str(tmp_path), file_types=[".py"])
    assert any("hello" in r["snippet"] for r in out)


def test_search_code_repo_scope_filter(tmp_path):
    """repo_scope='myservice' adds glob filter to rg."""
    from app.utils import code_search
    fake_result = MagicMock(returncode=0, stdout="", stderr="")
    with patch.object(code_search, "is_ripgrep_available", return_value=True), \
         patch.object(code_search.subprocess, "run", return_value=fake_result) as mock_run:
        code_search.search_code("x", repo_path=str(tmp_path), repo_scope="myservice")
    cmd = mock_run.call_args[0][0]
    assert any("myservice" in str(c) for c in cmd)


def test_search_code_query_cannot_be_parsed_as_an_rg_option(tmp_path):
    """⭐ P1 (2026-12-05 评审修复): 以 `-` 开头的 query 不得被 rg 当成**选项**。

    query 来自 LLM 的工具调用 (search_code_tool)。`--pre=<命令>` 会让 rg 为每个
    被搜索的文件运行该命令 —— 一段被检索到的提示词注入就能走到这里。
    能红证明: 把 `-e` / `--` 去掉、query 改回裸位置参数 → 本测试红。
    """
    from app.utils import code_search
    fake_result = MagicMock(returncode=0, stdout="", stderr="")
    with patch.object(code_search, "is_ripgrep_available", return_value=True), \
         patch.object(code_search.subprocess, "run", return_value=fake_result) as mock_run:
        code_search.search_code("--pre=calc.exe", repo_path=str(tmp_path))

    cmd = mock_run.call_args[0][0]
    assert "--" in cmd, "rg 命令必须用 -- 结束选项解析"
    separator = cmd.index("--")
    assert cmd[separator - 2:separator] == ["-e", "--pre=calc.exe"], (
        f"query 必须紧跟在 -e 之后 (作为模式, 而不是选项): {cmd}"
    )
    assert cmd[separator + 1] == str(tmp_path), "-- 之后只应是仓库路径"
    assert "--pre=calc.exe" not in cmd[:separator - 2], "query 不得出现在选项区"
