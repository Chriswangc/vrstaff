"""
================================================================
JWT 签发 / 验证（HS256, access 2h + refresh 30d）
对应规约: specs/auth-permissions-spec.md 第 1.1 节
================================================================
设计思路:
1. SECRET_KEY 来自环境变量（JWT_SECRET_KEY），未配置时回退到 dev 默认值，
   生产环境必须在 .env 中显式设置。
2. access token 载荷含 user_id / username / roles / exp / iat / type。
3. refresh token 与 access 区分通过 type 字段，避免误用。
4. decode_token 失败时抛 JWTError（由调用方决定如何处理）。
================================================================
"""

import os
import time
from typing import List, Dict, Any
from jose import jwt, JWTError

# 2h access token, 30d refresh token (Demo 简化策略)
ACCESS_TOKEN_EXPIRE_SECONDS = 2 * 60 * 60
REFRESH_TOKEN_EXPIRE_SECONDS = 30 * 24 * 60 * 60

SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-secret-key-change-in-production")
ALGORITHM = "HS256"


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
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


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
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Dict[str, Any]:
    """解码 JWT, 返回 payload dict. 非法/过期抛 JWTError."""
    if not token:
        raise JWTError("empty token")
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
