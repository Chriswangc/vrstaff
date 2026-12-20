"""M19：Argon2id、bcrypt 升级、不透明 refresh 轮换/重用吊销与限流。"""

from __future__ import annotations

import bcrypt


def test_argon2id_and_legacy_bcrypt_are_both_verifiable():
    from app.auth.password import hash_password, is_legacy_hash, verify_password

    new_hash = hash_password("secret123")
    assert new_hash.startswith("$argon2id$")
    assert verify_password("secret123", new_hash) and not verify_password("bad", new_hash)
    legacy = bcrypt.hashpw(b"secret123", bcrypt.gensalt(rounds=4)).decode()
    assert is_legacy_hash(legacy) and verify_password("secret123", legacy)


def test_refresh_rotation_reuse_revokes_family_and_logout_revokes():
    from app.modules.auth import token_service

    first = token_service.issue("user_rotate_probe")
    rotated = token_service.rotate(first)
    assert rotated["refresh_token"] != first
    second = rotated["refresh_token"]
    try:
        token_service.rotate(first)  # 重用旧值
    except token_service.RefreshReuseDetected:
        pass
    else:
        raise AssertionError("重用已作废 refresh 未触发检测")
    try:
        token_service.rotate(second)
    except (token_service.RefreshInvalid, token_service.RefreshReuseDetected):
        pass
    else:
        raise AssertionError("整族吊销后新 refresh 仍可用")
    other = token_service.issue("user_logout_probe")
    token_service.revoke(other)
    try:
        token_service.rotate(other)
    except (token_service.RefreshInvalid, token_service.RefreshReuseDetected):
        pass
    else:
        raise AssertionError("logout 后 refresh 仍可用")


def test_login_rate_limit_trips_on_sixth_attempt():
    from app.auth.rate_limit import check_login_rate, reset_rate_limits

    reset_rate_limits()
    assert [check_login_rate("probe-user", "127.0.0.1") for _ in range(5)] == [True] * 5
    assert check_login_rate("probe-user", "127.0.0.1") is False
    reset_rate_limits()
