"""build_expansion 命中 kind=pending 的 exempt 条目时打 ℹ️ 提示行 ——
行为级测试（8-AP 落提示行 / 8-AT 补 pytest 覆盖）。

通过公共 API（build_expansion）测试可观察行为：
  1. kind=pending 的 exempt 条目命中时 → stdout 含 "[expand] ℹ️ exempt 命中 kind=pending"
  2. kind=impossible 的 exempt 条目命中时 → stdout 不含该提示行（两种可区分）
  3. 提示行含来源文件与用例名（可追溯）
"""

import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys_path = str(Path(__file__).resolve().parents[1] / "scripts" / "dev")
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)
from backend_matrix_expand import build_expansion


class TestExpandPendingInfoLine:
    """exempt kind=pending 命中时 build_expansion 打 ℹ️ 提示行。"""

    def _make_env(self, tmp_path, kind):
        test_dir = tmp_path / "tests"
        test_dir.mkdir(parents=True, exist_ok=True)
        test_file = test_dir / "test_sample.py"
        test_file.write_text("def test_a(): pass\ndef test_b(): pass\n")
        rel = "tests/test_sample.py"
        manifest = {rel: {}}
        exempt = [
            {
                "file": rel,
                "case": "test_a",
                "kind": kind,
                "reason": "8-AP 登记待补测" if kind == "pending" else "原理上造不出变异",
            }
        ]
        return manifest, rel, exempt, test_file

    def test_pending_kind_exempt_hits_info_line(self, tmp_path):
        """exempt kind=pending 的条目命中时 stdout 含 ℹ️ 提示行。"""
        manifest, rel, exempt, _ = self._make_env(tmp_path, "pending")
        buf = io.StringIO()
        with redirect_stdout(buf):
            build_expansion(manifest, [], {"mapping": {}}, backend_root=tmp_path, exempt=exempt)
        out = buf.getvalue()
        assert "exempt 命中 kind=pending" in out, f"提示行缺失: {out[-300:]}"

    def test_impossible_kind_exempt_no_info_line(self, tmp_path):
        """exempt kind=impossible 的条目命中时不打 ℹ️（两种 kind 可区分）。"""
        manifest, rel, exempt, _ = self._make_env(tmp_path, "impossible")
        buf = io.StringIO()
        with redirect_stdout(buf):
            build_expansion(manifest, [], {"mapping": {}}, backend_root=tmp_path, exempt=exempt)
        out = buf.getvalue()
        assert "exempt 命中 kind=pending" not in out, "kind=impossible 不应触发提示行"

    def test_info_line_contains_file_and_case(self, tmp_path):
        """提示行包含来源文件与用例名（可追溯到具体条目）。"""
        manifest, rel, exempt, _ = self._make_env(tmp_path, "pending")
        buf = io.StringIO()
        with redirect_stdout(buf):
            build_expansion(manifest, [], {"mapping": {}}, backend_root=tmp_path, exempt=exempt)
        out = buf.getvalue()
        assert "test_sample" in out and "test_a" in out, f"提示行缺文件/用例名: {out[-300:]}"
