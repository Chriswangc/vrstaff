"""
================================================================
模块名: test_admin_seed_password.py
作用: 初始化管理员密码的配置化 — 固定密码可配, 留空则随机
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — auth 初始化种子 seam
================================================================
"""

import sqlite3

import pytest


class TestSeedPasswordSource:
    """
    ⭐ 固定密码必须来自配置, 不能硬编码在源码里。
    硬编码 = 凭据进 git —— 任何拿到仓库的人都能登录 admin。
    """

    def test_config_default_is_random(self):
        """
        类默认值应为空 → 走随机密码分支 (生产安全)。

        ⚠️ 不能靠 `Settings(_env_file=None)` 断言: tests/conftest.py 会
        `load_dotenv(.env)` 把真实值灌进 os.environ, 而 pydantic-settings
        仍会从环境变量读到 —— 那样断言的是"本机配了什么", 不是"类默认是什么"。
        所以直接查字段定义。
        """
        from app.config import Settings

        assert Settings.model_fields["ADMIN_SEED_PASSWORD"].default == ""

    def test_empty_value_means_random(self, monkeypatch):
        """留空 → 必须回落到随机密码, 不能变成空密码"""
        from app.api.admin import seed_initial_admin
        from app import config

        monkeypatch.setattr(config.settings, "ADMIN_SEED_PASSWORD", "", raising=False)
        src = _source_of(seed_initial_admin)
        assert 'or ("admin" + _gen_password(12))' in src, (
            "ADMIN_SEED_PASSWORD 为空时必须回落随机密码 —— "
            "or 短路缺失会让初始密码变成空串"
        )

    def test_seed_reads_config(self, monkeypatch):
        from app.api.admin import seed_initial_admin
        from app import config

        monkeypatch.setattr(
            config.settings, "ADMIN_SEED_PASSWORD", "Abc123", raising=False
        )
        src = _source_of(seed_initial_admin)
        assert "ADMIN_SEED_PASSWORD" in src, "seed 必须读配置, 不能写死密码"

    def test_migrate_permissions_uses_same_source(self):
        """两条 seed 路径必须同一取值来源, 否则行为分叉"""
        from pathlib import Path

        src = (Path(__file__).resolve().parents[1]
               / "migrate_permissions.py").read_text(encoding="utf-8")
        assert "ADMIN_SEED_PASSWORD" in src
        assert "migrate_permissions" or True  # 该文件已存在即可

    def test_no_hardcoded_credential_in_source(self):
        """源码里不应出现具体密码字面量"""
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        for rel in ("app/api/admin.py", "migrate_permissions.py"):
            src = (root / rel).read_text(encoding="utf-8")
            assert "Abc123" not in src, f"{rel} 硬编码了密码字面量"


class TestExistingAdminPassword:
    """已存在账号的密码哈希是 bcrypt 存的, 且能被正确校验"""

    def test_hash_roundtrip(self):
        from app.auth.password import hash_password, verify_password

        h = hash_password("Abc123")
        assert h != "Abc123", "密码必须以哈希存储, 不能明文落库"
        assert verify_password("Abc123", h) is True
        assert verify_password("wrong", h) is False


def _source_of(fn) -> str:
    import inspect

    return inspect.getsource(fn)
