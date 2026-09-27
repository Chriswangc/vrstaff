"""
================================================================
测试: config.py CODE_REPO_PATH 新增配置项
================================================================
"""

import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_settings_has_code_repo_path():
    """Settings 必须新增 CODE_REPO_PATH 配置项"""
    from app.config import settings
    assert hasattr(settings, "CODE_REPO_PATH")


def test_settings_code_repo_path_default():
    """默认值为 D:\\kd-codeplace"""
    from app.config import settings
    # Windows 路径，含反斜杠转义
    assert settings.CODE_REPO_PATH == "D:\\kd-codeplace"


def test_settings_code_repo_path_overridable_via_env(monkeypatch):
    """可通过环境变量覆盖"""
    monkeypatch.setenv("CODE_REPO_PATH", "/custom/path")
    # 重新加载 settings
    import sys
    from importlib import reload
    import app.config  # 确保在 sys.modules (conftest 会按测试删除 app.* 模块)
    from app import config as config_module
    reload(config_module)
    config_module = sys.modules["app.config"]  # reload 产生新模块对象, 取新的
    try:
        assert config_module.settings.CODE_REPO_PATH == "/custom/path"
    finally:
        # 恢复默认
        monkeypatch.delenv("CODE_REPO_PATH", raising=False)
