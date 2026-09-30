"""
================================================================
测试: auth — 登录 / 密码 / JWT 三类核心场景
（红: app.auth 模块尚未实现, 预期 ImportError 或断言失败）
================================================================
对应规约: specs/auth-permissions-spec.md 第 1 章
"""

import os
import sys
import time
import tempfile
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# Helper: 临时 SQLite 数据库
# ============================================================
# ⚠️ 2026-09-29: 隔离已由 conftest._isolate_sqlite 全局守卫负责, 这里**不再**
#   自己改 config.settings.SQLITE_PATH —— conftest 会删 sys.modules 里的 app.*,
#   patch 落在会被丢弃的旧实例上, 于是测试数据会静默写进生产库。
#   保留本 helper 是因为既有测试用 `with ...: tmp, orig = setup_temp_db()` 的
#   结构; 返回当前守卫路径即可, orig 恒为 None (不再需要还原)。

def setup_temp_db():
    """返回 (守卫分配的临时库路径, None)。

    第二个返回值保留是为了兼容既有 `with` 块里的 `orig` 变量,
    它在本 fixture 模式下不再有还原语义。
    """
    from app import config
    return config.settings.SQLITE_PATH, None


# ============================================================
# T1 密码哈希 (bcrypt)
# ============================================================

def test_hash_and_verify_password():
    """hash_password + verify_password 必须配对: 正确密码返回 True"""
    from app.auth.password import hash_password, verify_password
    h = hash_password("secret123")
    assert isinstance(h, str) and len(h) > 0
    assert verify_password("secret123", h) is True


def test_verify_password_rejects_wrong():
    """错误密码必须返回 False, 不能抛异常"""
    from app.auth.password import hash_password, verify_password
    h = hash_password("secret123")
    assert verify_password("wrong-password", h) is False


def test_hash_produces_different_outputs():
    """bcrypt 同一明文两次哈希, salt 不同, 输出不同"""
    from app.auth.password import hash_password
    a = hash_password("same-input")
    b = hash_password("same-input")
    assert a != b


def test_password_min_length():
    """新密码 <6 字符应抛 ValueError (策略: 6位无复杂度)"""
    from app.auth.password import validate_password_strength
    with pytest.raises(ValueError):
        validate_password_strength("123")


# ============================================================
# T2 JWT 签发 / 验证
# ============================================================

def test_issue_and_decode_access_token():
    """签发 access_token 后能解出 payload, 含 user_id/roles/exp"""
    from app.auth.jwt_handler import issue_access_token, decode_token
    token = issue_access_token(user_id="user_abc", username="alice", roles=["editor"])
    payload = decode_token(token)
    assert payload["user_id"] == "user_abc"
    assert payload["username"] == "alice"
    assert payload["roles"] == ["editor"]
    assert "exp" in payload


def test_refresh_token_longer_expiry():
    """refresh token 有效期应 > access token 有效期 (30d vs 2h)"""
    from app.auth.jwt_handler import issue_access_token, issue_refresh_token
    access = issue_access_token(user_id="u1", username="x", roles=[])
    refresh = issue_refresh_token(user_id="u1", username="x")
    a_payload = decode_token_safe(access)
    r_payload = decode_token_safe(refresh)
    assert r_payload["exp"] > a_payload["exp"]


def decode_token_safe(token):
    from app.auth.jwt_handler import decode_token
    return decode_token(token)


def test_decode_invalid_token_raises():
    """非法 token 必须抛异常 (不静默放行)"""
    from app.auth.jwt_handler import decode_token
    with pytest.raises(Exception):
        decode_token("this.is.not.a.jwt")


# ============================================================
# T3 登录流程 (LocalAuthProvider.authenticate)
# ============================================================

def test_authenticate_success():
    """正确用户名 + 密码 → 返回 user dict + must_change_password=False"""
    from app.auth.password import hash_password
    from app.auth.providers import LocalAuthProvider

    tmp_path, orig = setup_temp_db()
    try:
        # seed 一个用户
        from app.auth import user_repo
        user_repo.create_user(
            username="alice",
            password_hash=hash_password("alice-pwd"),
            role_ids=["editor"],
            team_id="team_dev",
        )
        provider = LocalAuthProvider()
        result = provider.authenticate("alice", "alice-pwd")
        assert result is not None
        assert result["username"] == "alice"
        assert result["must_change_password"] is False
    finally:
        os.unlink(tmp_path)
        from app import config
        config.settings.SQLITE_PATH = orig


def test_authenticate_wrong_password():
    """错误密码 → 返回 None, 不抛异常 (防 timing attack)"""
    from app.auth.password import hash_password
    from app.auth.providers import LocalAuthProvider

    tmp_path, orig = setup_temp_db()
    try:
        from app.auth import user_repo
        user_repo.create_user(
            username="bob",
            password_hash=hash_password("correct"),
            role_ids=[],
            team_id=None,
        )
        provider = LocalAuthProvider()
        result = provider.authenticate("bob", "WRONG")
        assert result is None
    finally:
        os.unlink(tmp_path)
        from app import config
        config.settings.SQLITE_PATH = orig


def test_authenticate_disabled_user():
    """disabled 用户 → 返回 None (即使密码正确)"""
    from app.auth.password import hash_password
    from app.auth.providers import LocalAuthProvider

    tmp_path, orig = setup_temp_db()
    try:
        from app.auth import user_repo
        user_repo.create_user(
            username="carol",
            password_hash=hash_password("carol-pwd"),
            role_ids=["viewer"],
            team_id="team_a",
            status="disabled",
        )
        provider = LocalAuthProvider()
        result = provider.authenticate("carol", "carol-pwd")
        assert result is None
    finally:
        os.unlink(tmp_path)
        from app import config
        config.settings.SQLITE_PATH = orig


def test_authenticate_must_change_password_flag():
    """must_change_password=1 时, 返回结果含 flag=True"""
    from app.auth.password import hash_password
    from app.auth.providers import LocalAuthProvider

    tmp_path, orig = setup_temp_db()
    try:
        from app.auth import user_repo
        user_repo.create_user(
            username="dave",
            password_hash=hash_password("dave-pwd"),
            role_ids=["viewer"],
            team_id=None,
            must_change_password=True,
        )
        provider = LocalAuthProvider()
        result = provider.authenticate("dave", "dave-pwd")
        assert result is not None
        assert result["must_change_password"] is True
    finally:
        os.unlink(tmp_path)
        from app import config
        config.settings.SQLITE_PATH = orig
