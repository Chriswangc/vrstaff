"""M19：不透明 refresh token 服务端存储、轮换、吊销和重用检测。"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from app.storage import dbx

REFRESH_DAYS = 30


class RefreshReuseDetected(Exception):
    pass


class RefreshInvalid(Exception):
    pass


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def issue(user_id: str, family_id: str | None = None) -> str:
    raw = secrets.token_urlsafe(48)
    token_id = str(uuid.uuid4())
    family = family_id or str(uuid.uuid4())
    conn = dbx.connect()
    try:
        conn.execute(
            "INSERT INTO auth_refresh_tokens (id, family_id, user_id, token_hash, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (token_id, family, user_id, _hash(raw), _now() + timedelta(days=REFRESH_DAYS), _now()),
        )
        conn.commit()
        return raw
    finally:
        conn.close()


def rotate(raw: str) -> dict[str, str]:
    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT id, family_id, user_id, expires_at, revoked_at, replaced_by_id FROM auth_refresh_tokens WHERE token_hash = ?",
            (_hash(raw),),
        ).fetchone()
        if row is None:
            raise RefreshInvalid("Invalid refresh token")
        token_id, family, user_id, expires_at, revoked_at, replaced_by = row
        if revoked_at is not None or replaced_by is not None:
            conn.execute(
                "UPDATE auth_refresh_tokens SET reuse_detected_at = ?, revoked_at = COALESCE(revoked_at, ?) WHERE family_id = ?",
                (_now(), _now(), family),
            )
            conn.execute(
                "UPDATE auth_refresh_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE id = ?",
                (_now(), token_id),
            )
            conn.commit()
            raise RefreshReuseDetected("refresh token reuse detected")
        if expires_at <= _now():
            conn.execute(
                "UPDATE auth_refresh_tokens SET revoked_at = ? WHERE id = ?", (_now(), token_id)
            )
            conn.commit()
            raise RefreshInvalid("Expired refresh token")
        new_raw = secrets.token_urlsafe(48)
        new_id = str(uuid.uuid4())
        now = _now()
        conn.execute(
            "INSERT INTO auth_refresh_tokens (id, family_id, user_id, token_hash, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (new_id, family, user_id, _hash(new_raw), now + timedelta(days=REFRESH_DAYS), now),
        )
        conn.execute(
            "UPDATE auth_refresh_tokens SET revoked_at = ?, replaced_by_id = ?, last_used_at = ? WHERE id = ?",
            (now, new_id, now, token_id),
        )
        conn.commit()
        return {"user_id": str(user_id), "refresh_token": new_raw}
    finally:
        conn.close()


def revoke(raw: str) -> None:
    if not raw:
        return
    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT family_id FROM auth_refresh_tokens WHERE token_hash = ?", (_hash(raw),)
        ).fetchone()
        if row is not None:
            conn.execute(
                "UPDATE auth_refresh_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE family_id = ?",
                (_now(), row[0]),
            )
            conn.commit()
    finally:
        conn.close()
