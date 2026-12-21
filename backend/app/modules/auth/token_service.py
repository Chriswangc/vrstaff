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
        now = _now()
        # ⭐ 2026-12-21 评审修复: 用**条件更新**原子地占用旧令牌 (WHERE revoked_at IS NULL)。
        #   之前 SELECT 与 UPDATE 之间有竞态窗口: 两个并发请求携同一旧 token 都能通过
        #   检查各自轮换, 绕过重用检测。占不到 ⇒ 并发竞用, 按重用处理 (吊销整族)。
        claimed = conn.execute(
            "UPDATE auth_refresh_tokens SET revoked_at = ?, last_used_at = ? "
            "WHERE id = ? AND revoked_at IS NULL AND replaced_by_id IS NULL RETURNING id",
            (now, now, token_id),
        ).fetchone()
        if claimed is None:
            conn.execute(
                "UPDATE auth_refresh_tokens SET reuse_detected_at = ?, revoked_at = COALESCE(revoked_at, ?) WHERE family_id = ?",
                (now, now, family),
            )
            conn.commit()
            raise RefreshReuseDetected("refresh token reuse detected")
        new_raw = secrets.token_urlsafe(48)
        new_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO auth_refresh_tokens (id, family_id, user_id, token_hash, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (new_id, family, user_id, _hash(new_raw), now + timedelta(days=REFRESH_DAYS), now),
        )
        conn.execute(
            "UPDATE auth_refresh_tokens SET replaced_by_id = ? WHERE id = ?",
            (new_id, token_id),
        )
        conn.commit()
        return {"user_id": str(user_id), "refresh_token": new_raw}
    finally:
        conn.close()


def revoke(raw: str, *, user_id: str | None = None) -> None:
    """吊销令牌族。⭐ 2026-12-21 评审修复: 传入 user_id 时只吊销属于该用户的令牌族。"""
    if not raw:
        return
    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT family_id, user_id FROM auth_refresh_tokens WHERE token_hash = ?", (_hash(raw),)
        ).fetchone()
        if row is not None and (user_id is None or str(row[1]) == user_id):
            conn.execute(
                "UPDATE auth_refresh_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE family_id = ?",
                (_now(), row[0]),
            )
            conn.commit()
    finally:
        conn.close()
