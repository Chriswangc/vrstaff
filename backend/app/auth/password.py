"""
================================================================
密码哈希 + 校验 + 强度策略
对应规约: specs/auth-permissions-spec.md 第 1.4 节
================================================================
设计思路:
1. 不依赖 passlib（与 bcrypt 5.x 不兼容，会触发 __about__ AttributeError），
   直接用 bcrypt 库，API 极简、行为一致。
2. bcrypt 输出是 bytes，存 SQLite 时统一 decode 成 str（UTF-8）。
3. 6 位最小长度策略——Demo 简化版，生产可加混合复杂度。
================================================================
"""

import bcrypt


def hash_password(plain: str) -> str:
    """bcrypt 哈希明文密码, cost=12."""
    if not isinstance(plain, str):
        raise TypeError("password must be str")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文与哈希是否匹配. 错误密码/格式异常返回 False, 不抛异常."""
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def validate_password_strength(plain: str) -> None:
    """校验密码强度, 不通过抛 ValueError. 6 位最小长度."""
    if not isinstance(plain, str):
        raise ValueError("password must be str")
    if len(plain) < 6:
        raise ValueError("password must be at least 6 characters")
