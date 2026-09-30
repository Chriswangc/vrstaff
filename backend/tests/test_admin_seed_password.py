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

    def test_empty_value_means_random(self, monkeypatch, tmp_path):
        """
        留空 → 必须回落到随机密码, 不能变成空密码。

        ⚠️ 这条曾经 monkeypatch 了配置却**从不调用 seed_initial_admin**,
        只对源码做 `inspect.getsource` 字符串匹配 —— 于是分支 unreachable、
        `or` 短路顺序写反、甚至整个函数被删掉, 它照样绿。
        字符串断言守不住运行时行为。这里改成**真的跑一遍**,
        再用 verify_password 反查落库的那个哈希。
        """
        from app import config
        from app.api import admin as admin_mod
        from app.auth.password import verify_password

        _use_tmp_db(monkeypatch, tmp_path)
        monkeypatch.setattr(config.settings, "ADMIN_SEED_PASSWORD", "", raising=False)

        returned = admin_mod.seed_initial_admin()
        assert returned, "留空时必须生成随机密码, 不能返回空串"
        assert returned != "admin" or len(returned) > 5, \
            "随机密码应带随机后缀, 而不是裸 'admin'"

        # 落库的哈希必须能用返回的密码校验通过
        row = _fetch_admin_hash(admin_mod)
        assert row, "users 表应有一行 admin"
        assert verify_password(returned, row) is True, \
            "落库哈希必须与返回的密码匹配, 否则 admin 永远登不上"

    def test_seed_reads_config(self, monkeypatch, tmp_path):
        """配置了固定密码时, 必须用它建账号而不是随机密码"""
        from app import config
        from app.api import admin as admin_mod
        from app.auth.password import verify_password

        _use_tmp_db(monkeypatch, tmp_path)
        monkeypatch.setattr(
            config.settings, "ADMIN_SEED_PASSWORD", "ConfiguredPw123", raising=False
        )

        returned = admin_mod.seed_initial_admin()
        assert returned == "ConfiguredPw123", \
            "配置了固定密码就必须用它, 不能被随机分支覆盖"
        assert verify_password(
            "ConfiguredPw123", _fetch_admin_hash(admin_mod)
        ) is True

    def test_migrate_permissions_uses_same_source(self):
        """两条 seed 路径必须同一取值来源, 否则行为分叉"""
        from pathlib import Path

        src = (Path(__file__).resolve().parents[1]
               / "migrate_permissions.py").read_text(encoding="utf-8")
        assert "ADMIN_SEED_PASSWORD" in src, \
            "migrate_permissions.py 必须读同一配置项, 否则两条路径行为分叉"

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


def _use_tmp_db(monkeypatch, tmp_path):
    """把 admin 模块的 SQLite 指向临时文件, 不碰生产库"""
    db = tmp_path / "admin_test.db"
    from app.api import admin as admin_mod

    # admin 模块是 `from app.config import config`, 所以要改它自己引用的那个对象
    monkeypatch.setattr(admin_mod.config.settings, "SQLITE_PATH", str(db),
                        raising=False)
    return db


def _fetch_admin_hash(admin_mod) -> str | None:
    """直读 users 表拿 admin 的哈希 —— 不走 seed 的返回值, 验证真实落库结果"""
    conn = admin_mod._conn()
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE username='admin'"
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()
