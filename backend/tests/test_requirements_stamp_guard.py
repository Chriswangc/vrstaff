"""
================================================================
测试: 依赖安装判据（E-5）
================================================================
背景:

start.sh 此前用 `python -c "import fastapi, langgraph"` 判断"依赖装好了没"。
只看**两个包** ⇒ requirements.txt 新增任何依赖都判"已装" → 永远不装 →
运行期 ImportError，而报错点离根因（清单变了）很远。

本仓正在新增依赖（2026-10-22 那批就补了 langchain-core / aiosqlite /
numpy / langchain-anthropic 四个声明），所以这条判据会**真的**踩中。

本文件守:
  - 指纹随清单变化而变（变了就该重装）
  - 没有戳 / 戳过期 / 冒烟检查不过 → 都判"未就绪"
  - 一致且冒烟通过 → 判"就绪"
  - ⭐ start.sh 真的在用这个判据（接线守卫 —— 工具对了但没接上，
    是这类改动最常见的失败形态：单测全绿，生产照旧）
================================================================
"""

import os
import sys
from pathlib import Path

import pytest

# 与 tests/test_config_security.py 同一手法: 让 backend/ 在 sys.path 里,
# 于是 `scripts.dev.check_requirements` 能按包路径导入。
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

REPO_ROOT = Path(__file__).resolve().parents[2]
START_SH = REPO_ROOT / "start.sh"


@pytest.fixture
def req_file(tmp_path):
    p = tmp_path / "requirements.txt"
    p.write_text("fastapi>=0.100\nlanggraph>=1.0\n", encoding="utf-8")
    return p


class TestFingerprint:
    def test_same_content_same_fingerprint(self, req_file):
        from scripts.dev.check_requirements import fingerprint

        assert fingerprint(req_file) == fingerprint(req_file)

    def test_changed_requirements_change_fingerprint(self, req_file):
        """清单变了 → 指纹必须变。这是整个判据的地基。"""
        from scripts.dev.check_requirements import fingerprint

        before = fingerprint(req_file)
        req_file.write_text(
            "fastapi>=0.100\nlanggraph>=1.0\nnumpy>=1.26\n", encoding="utf-8"
        )
        assert fingerprint(req_file) != before

    def test_comment_change_also_changes_fingerprint(self, req_file):
        """连注释都算 —— 因为注释里可能有 --index-url 这类会影响安装的选项。"""
        from scripts.dev.check_requirements import fingerprint

        before = fingerprint(req_file)
        req_file.write_text(
            "fastapi>=0.100\nlanggraph>=1.0\n# 换成国内源\n", encoding="utf-8"
        )
        assert fingerprint(req_file) != before


class TestReadiness:
    def test_missing_stamp_is_not_ready(self, req_file, tmp_path):
        from scripts.dev.check_requirements import is_up_to_date

        ok, reason = is_up_to_date(req_file, tmp_path / "nope.sha256")
        assert ok is False
        assert "安装戳" in reason

    def test_stale_stamp_is_not_ready(self, req_file, tmp_path):
        """⭐ 清单变了但戳没更新 → 必须判"要重装"。

        这正是旧判据漏掉的那一类: 清单新增了一个依赖, 而环境还是老的。
        """
        from scripts.dev.check_requirements import is_up_to_date, write_stamp

        stamp = tmp_path / "req.sha256"
        write_stamp(req_file, stamp)
        assert is_up_to_date(req_file, stamp)[0] is True

        req_file.write_text(
            "fastapi>=0.100\nlanggraph>=1.0\nnumpy>=1.26\n", encoding="utf-8"
        )
        ok, reason = is_up_to_date(req_file, stamp)
        assert ok is False
        assert "变更" in reason

    def test_fresh_stamp_and_healthy_env_is_ready(self, req_file, tmp_path):
        from scripts.dev.check_requirements import is_up_to_date, write_stamp

        stamp = tmp_path / "req.sha256"
        write_stamp(req_file, stamp)
        ok, reason = is_up_to_date(req_file, stamp)
        assert ok is True, reason

    def test_smoke_failure_is_detected(self, req_file, tmp_path, monkeypatch):
        """戳对但环境坏了 → 仍然判"未就绪"。

        指纹只回答"清单变了没有", 回答不了"环境还好不好"。两条都要。
        """
        import scripts.dev.check_requirements as mod

        stamp = tmp_path / "req.sha256"
        mod.write_stamp(req_file, stamp)
        monkeypatch.setattr(mod, "SMOKE_IMPORTS", ("definitely_not_installed_pkg_xyz",))

        ok, reason = mod.is_up_to_date(req_file, stamp)
        assert ok is False
        assert "冒烟" in reason

    def test_missing_requirements_file_is_not_ready(self, tmp_path):
        from scripts.dev.check_requirements import is_up_to_date

        ok, reason = is_up_to_date(tmp_path / "nope.txt", tmp_path / "s.sha256")
        assert ok is False
        assert "找不到" in reason


class TestCli:
    def test_check_exit_codes(self, req_file, tmp_path, monkeypatch):
        """退出码是给 shell 用的: 0=就绪, 1=要装。"""
        import scripts.dev.check_requirements as mod

        stamp = tmp_path / "req.sha256"
        monkeypatch.setattr(
            sys, "argv", ["check_requirements.py", "--requirements", str(req_file), "--stamp", str(stamp)]
        )

        assert mod.main() == 1, "没有安装戳时应返回 1"

        mod.write_stamp(req_file, stamp)
        assert mod.main() == 0, "戳写好后应返回 0"

    def test_write_stamp_creates_the_file(self, req_file, tmp_path, monkeypatch):
        import scripts.dev.check_requirements as mod

        stamp = tmp_path / "sub" / "req.sha256"
        monkeypatch.setattr(
            sys, "argv", ["check_requirements.py", "--requirements", str(req_file), "--stamp", str(stamp)]
        )
        # 默认是检查模式: 还没写戳 → 1 (要装)
        assert mod.main() == 1

        monkeypatch.setattr(
            sys, "argv",
            ["check_requirements.py", "--requirements", str(req_file), "--stamp", str(stamp), "--write-stamp"],
        )
        assert mod.main() == 0
        assert stamp.exists()
        assert mod.read_stamp(stamp) == mod.fingerprint(req_file)


class TestStartScriptWiring:
    """⭐ 接线守卫: 工具写对了但没接上, 是这类改动最常见的失败形态。"""

    def test_start_sh_uses_the_stamp_checker(self):
        text = START_SH.read_text(encoding="utf-8")
        assert "check_requirements.py" in text, (
            "start.sh 没有引用 check_requirements.py —— "
            "依赖判据可能又退回 'import fastapi, langgraph' 了"
        )

    def test_start_sh_writes_the_stamp_after_installing(self):
        """装完必须写戳 —— 否则每次启动都会重装一遍依赖。"""
        text = START_SH.read_text(encoding="utf-8")
        assert "--write-stamp" in text, (
            "start.sh 安装后没有写安装戳 —— 每次启动都会重新装依赖"
        )

    def test_start_sh_no_longer_gates_on_two_packages(self):
        """旧的脆弱判据不能**继续**当闸门。

        ⚠️ 它仍会作为"装不上时的兜底探测"出现(那是刻意的: 离线机器上
          放行比直接退出好), 所以这里只盯**它不再单独当判据** ——
          即 check_requirements.py 必须同时在用。
        """
        text = START_SH.read_text(encoding="utf-8")
        assert "check_requirements.py" in text
        assert "--requirements" in text and "--stamp" in text
