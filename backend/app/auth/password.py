"""密码哈希：新密码 Argon2id，存量 bcrypt 透明校验并升级。"""

from __future__ import annotations

import bcrypt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_HASHER = PasswordHasher()


def hash_password(plain: str) -> str:
    """Argon2id 哈希明文密码。"""
    if not isinstance(plain, str):
        raise TypeError("password must be str")
    return _HASHER.hash(plain)


def is_legacy_hash(hashed: str) -> bool:
    return hashed.startswith(("$2a$", "$2b$", "$2y$"))


def verify_password(plain: str, hashed: str) -> bool:
    """校验 Argon2id 或存量 bcrypt；错误密码与坏格式一律 False。"""
    if not plain or not hashed:
        return False
    try:
        if hashed.startswith("$argon2"):
            return _HASHER.verify(hashed, plain)
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError, TypeError):
        return False


def validate_password_strength(plain: str) -> None:
    """校验密码强度, 不通过抛 ValueError. 6 位最小长度."""
    if not isinstance(plain, str):
        raise ValueError("password must be str")
    if len(plain) < 6:
        raise ValueError("password must be at least 6 characters")
