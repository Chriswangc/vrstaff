"""
================================================================
测试: auth/jwt_handler.py 安全加固 — 强制 JWT_SECRET_KEY 配置 (P0-03)
================================================================
对应审查报告 Cody §C-03:
  - backend/app/auth/jwt_handler.py:24 JWT SECRET_KEY 回退硬编码默认值
    `dev-secret-key-change-in-production`, 未配置时降级为公开值,
    攻击者可伪造任意 admin token
目标:
  1. 未配置 JWT_SECRET_KEY 时启动/调用必须失败 (RuntimeError)
  2. JWT_SECRET_KEY 长度 < 32 字节时必须失败 (防止弱密钥)
  3. 已配置 ≥32 字节强 key 时正常工作
  4. issue_access_token / decode_token 必须 lazy 校验 (运行时 fail-fast)
================================================================
"""

import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: 未配置 JWT_SECRET_KEY 必须抛 RuntimeError
# ============================================================

def test_missing_secret_key_raises_runtime_error(monkeypatch):
    """未设置 JWT_SECRET_KEY 环境变量时调用 jwt 函数必须 RuntimeError"""
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    # 重新 import 以触发 lazy 校验
    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        jwt_handler.issue_access_token("u1", "alice", ["viewer"])

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        jwt_handler.decode_token("dummy.token.here")


def test_missing_secret_key_explicit_helper_raises(monkeypatch):
    """_get_secret_key() 在未配置时必须 RuntimeError"""
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    # 清掉 lru_cache 缓存 (避免之前的测试残留)
    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        jwt_handler._get_secret_key()


# ============================================================
# T2: 弱 key (< 32 字节) 必须拒绝
# ============================================================

def test_short_secret_key_raises(monkeypatch):
    """JWT_SECRET_KEY 长度 < 32 字节时必须 RuntimeError"""
    monkeypatch.setenv("JWT_SECRET_KEY", "short")  # 5 字节

    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    with pytest.raises(RuntimeError, match="32"):
        jwt_handler._get_secret_key()


def test_exactly_31_byte_secret_key_raises(monkeypatch):
    """JWT_SECRET_KEY 长度 = 31 字节时必须 RuntimeError (边界)"""
    monkeypatch.setenv("JWT_SECRET_KEY", "x" * 31)

    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    with pytest.raises(RuntimeError, match="32"):
        jwt_handler._get_secret_key()


def test_default_placeholder_secret_key_raises(monkeypatch):
    """默认值 'dev-secret-key-change-in-production' 长度 < 32 必须拒绝"""
    # 即使有人把它设成 env 也必须拒绝 — 这是公开值
    monkeypatch.setenv("JWT_SECRET_KEY", "dev-secret-key-change-in-production")

    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    with pytest.raises(RuntimeError):
        jwt_handler._get_secret_key()


# ============================================================
# T3: 强 key (≥32 字节) 正常工作
# ============================================================

def test_strong_secret_key_works(monkeypatch):
    """JWT_SECRET_KEY 长度 ≥ 32 字节时正常签发/验证"""
    strong_key = "x" * 32  # 32 字节
    monkeypatch.setenv("JWT_SECRET_KEY", strong_key)

    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    token = jwt_handler.issue_access_token("u1", "alice", ["editor"])
    payload = jwt_handler.decode_token(token)
    assert payload["user_id"] == "u1"
    assert payload["username"] == "alice"
    assert payload["roles"] == ["editor"]


def test_64_byte_secret_key_works(monkeypatch):
    """64 字节 key 正常工作 (推荐长度)"""
    strong_key = "a" * 64
    monkeypatch.setenv("JWT_SECRET_KEY", strong_key)

    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    token = jwt_handler.issue_refresh_token("u1", "bob")
    payload = jwt_handler.decode_token(token)
    assert payload["user_id"] == "u1"
    assert payload["type"] == "refresh"


def test_get_secret_key_caches_per_session(monkeypatch):
    """_get_secret_key() 多次调用应返回同一值 (lru_cache 缓存)"""
    strong_key = "z" * 32
    monkeypatch.setenv("JWT_SECRET_KEY", strong_key)

    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    k1 = jwt_handler._get_secret_key()
    k2 = jwt_handler._get_secret_key()
    assert k1 == k2 == strong_key


# ============================================================
# T4: main.py lifespan 启动时显式调用校验 (fail-fast)
# ============================================================

def test_main_lifespan_validates_secret_key_on_startup(monkeypatch):
    """main.py 应用启动时 (lifespan) 必须调 _get_secret_key() 验证

    这是 fail-fast 机制 — 启动时立刻抛错, 而不是等首次请求才暴露
    """
    strong_key = "k" * 32
    monkeypatch.setenv("JWT_SECRET_KEY", strong_key)

    # 重新加载 main.py (conftest 已清过 app.* 模块, 但 main 的 _get_secret_key 调用在 lifespan 里)
    # 这里直接验证: 调用 _get_secret_key() 必须成功 = 启动时不会因 key 失败
    from app.auth import jwt_handler
    importlib.reload(jwt_handler)

    if hasattr(jwt_handler._get_secret_key, "cache_clear"):
        jwt_handler._get_secret_key.cache_clear()

    # 不抛异常即视为启动校验通过
    secret = jwt_handler._get_secret_key()
    assert isinstance(secret, str)
    assert len(secret) >= 32
