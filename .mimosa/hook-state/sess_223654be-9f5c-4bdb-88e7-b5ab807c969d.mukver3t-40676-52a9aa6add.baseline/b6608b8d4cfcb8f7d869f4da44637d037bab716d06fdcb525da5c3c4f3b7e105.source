"""
================================================================
JWT 签发 / 验证（HS256, access 2h + refresh 30d）
对应规约: specs/auth-permissions-spec.md 第 1.1 节
对应审查报告 Cody §C-03 (P0-03): 禁止回退硬编码默认密钥

设计思路:
1. SECRET_KEY 强制来自环境变量 JWT_SECRET_KEY, 经 _get_secret_key() 懒校验:
   - 未配置 → RuntimeError (fail-fast, 拒绝降级到公开值)
   - 长度 < 32 字节 → RuntimeError (HS256 需要 256 位熵)
   - 已知占位符 (从 git 历史泄露) → RuntimeError
2. access token 载荷含 user_id / username / roles / exp / iat / type。
3. refresh token 与 access 区分通过 type 字段，避免误用。
4. decode_token 失败时抛 JWTError（由调用方决定如何处理）。
================================================================
"""

import os
import time
from functools import lru_cache
from typing import List, Dict, Any

from jose import jwt, JWTError

# 2h access token, 30d refresh token (Demo 简化策略)
ACCESS_TOKEN_EXPIRE_SECONDS = 2 * 60 * 60
REFRESH_TOKEN_EXPIRE_SECONDS = 30 * 24 * 60 * 60

ALGORITHM = "HS256"
JWT_SECRET_MIN_LENGTH = 32

# 已知占位符 (公开值, 从 git 历史泄露 — 即使长度达标也必须拒绝)
_KNOWN_PLACEHOLDERS = {
    "dev-secret-key-change-in-production",
    "replace-me-with-python-secrets-token-urlsafe-32-output",
    "change-me", "your-secret-key", "changeme",
}


@lru_cache(maxsize=1)
def _get_secret_key() -> str:
    """
    读取并校验 JWT_SECRET_KEY 环境变量

    - 未设置 → RuntimeError
    - 长度 < 32 字节 → RuntimeError (HS256 推荐 256 位熵)
    - 是已知占位符 (从 git 历史泄露) → RuntimeError

    缓存: lru_cache(maxsize=1) 保证进程内只读一次 env, 但测试可 cache_clear() 强制重读
    """
    secret = os.getenv("JWT_SECRET_KEY", "").strip()
    if not secret:
        raise RuntimeError(
            "JWT_SECRET_KEY 未配置。请在 .env 中设置 (长度 ≥ "
            f"{JWT_SECRET_MIN_LENGTH} 字节), 或在 main.py 启动前注入。"
        )
    if len(secret) < JWT_SECRET_MIN_LENGTH:
        raise RuntimeError(
            f"JWT_SECRET_KEY 长度不足 (当前 {len(secret)} 字节, 要求 ≥ "
            f"{JWT_SECRET_MIN_LENGTH} 字节 / 256 位). "
            "生成方式: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
    if secret.lower() in _KNOWN_PLACEHOLDERS:
        raise RuntimeError(
            "JWT_SECRET_KEY 是已公开的占位符 (从 git 历史泄露), "
            "必须更换为随机强密钥。"
        )
    return secret


def issue_access_token(user_id: str, username: str, roles: List[str]) -> str:
    """签发 access token (2h 过期)."""
    now = int(time.time())
    payload = {
        "user_id": user_id,
        "username": username,
        "roles": roles,
        "type": "access",
        "iat": now,
        "exp": now + ACCESS_TOKEN_EXPIRE_SECONDS,
    }
    return jwt.encode(payload, _get_secret_key(), algorithm=ALGORITHM)


def issue_refresh_token(user_id: str, username: str) -> str:
    """签发 refresh token (30d 过期)."""
    now = int(time.time())
    payload = {
        "user_id": user_id,
        "username": username,
        "type": "refresh",
        "iat": now,
        "exp": now + REFRESH_TOKEN_EXPIRE_SECONDS,
    }
    return jwt.encode(payload, _get_secret_key(), algorithm=ALGORITHM)


def decode_token(token: str) -> Dict[str, Any]:
    """解码 JWT, 返回 payload dict. 非法/过期抛 JWTError."""
    if not token:
        raise JWTError("empty token")
    return jwt.decode(token, _get_secret_key(), algorithms=[ALGORITHM])
