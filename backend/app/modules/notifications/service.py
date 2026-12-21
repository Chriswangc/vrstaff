"""M12：站内消息写入、未读数与已读状态。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.storage import dbx


def notify(user_id: str, *, type: str, title: str, body: str = "", link: str | None = None) -> dict:
    nid = str(uuid.uuid4())
    now = datetime.now(UTC)
    conn = dbx.connect()
    try:
        row = conn.execute(
            "INSERT INTO notifications (id, user_id, type, title, body, link, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id, user_id, type, title, body, link, read_at, created_at",
            (nid, user_id, type, title, body, link, now),
        ).fetchone()
        assert row is not None
        conn.commit()
        return {
            "id": row[0],
            "user_id": row[1],
            "type": row[2],
            "title": row[3],
            "body": row[4],
            "link": row[5],
            "read_at": row[6],
            "created_at": row[7],
        }
    finally:
        conn.close()


def list_messages(user_id: str, *, unread_only: bool = False, limit: int = 50) -> list[dict]:
    sweep_due_task_notifications()
    conn = dbx.connect()
    try:
        extra = " AND read_at IS NULL" if unread_only else ""
        rows = conn.execute(
            "SELECT id, type, title, body, link, read_at, created_at FROM notifications "
            f"WHERE user_id = ?{extra} ORDER BY created_at DESC LIMIT ?",  # noqa: S608
            (user_id, max(1, min(limit, 200))),
        ).fetchall()
        return [
            {
                "id": r[0],
                "type": r[1],
                "title": r[2],
                "body": r[3],
                "link": r[4],
                "read_at": r[5],
                "created_at": r[6],
            }
            for r in rows
        ]
    finally:
        conn.close()


def unread_count(user_id: str) -> int:
    sweep_due_task_notifications()
    conn = dbx.connect()
    try:
        count_row = conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL",
            (user_id,),
        ).fetchone()
        assert count_row is not None
        return int(count_row[0])
    finally:
        conn.close()


def mark_read(user_id: str, notification_id: str) -> dict:
    conn = dbx.connect()
    try:
        row = conn.execute(
            "UPDATE notifications SET read_at = COALESCE(read_at, now()) "
            "WHERE id = ? AND user_id = ? RETURNING id, read_at",
            (notification_id, user_id),
        ).fetchone()
        conn.commit()
        if row is None:
            from app.modules.common.errors import ApiError

            raise ApiError(404, "notifications.message.not_found", "消息不存在")
        return {"ok": True, "id": row[0], "read_at": row[1]}
    finally:
        conn.close()


def mark_all_read(user_id: str) -> dict:
    conn = dbx.connect()
    try:
        cur = conn.execute(
            "UPDATE notifications SET read_at = now() WHERE user_id = ? AND read_at IS NULL",
            (user_id,),
        )
        conn.commit()
        return {"ok": True, "updated": int(getattr(cur, "rowcount", 0) or 0)}
    finally:
        conn.close()


def sweep_due_task_notifications(limit: int = 200) -> int:
    """为已到期且仍 open 的 CRM 任务写一次提醒；重复执行幂等。"""
    now = datetime.now(UTC)
    conn = dbx.connect()
    created = 0
    try:
        rows = conn.execute(
            "SELECT id, title, owner_user_id FROM crm.tasks "
            "WHERE deleted_at IS NULL AND status = 'open' AND due_at IS NOT NULL AND due_at <= ? "
            "AND owner_user_id IS NOT NULL LIMIT ?",
            (now, limit),
        ).fetchall()
        for task_id, title, owner in rows:
            marker = f"任务 ID: {task_id}"
            exists = conn.execute(
                "SELECT 1 FROM notifications WHERE user_id = ? AND type = 'crm_task_due' AND body = ? LIMIT 1",
                (owner, marker),
            ).fetchone()
            if exists is not None:
                continue
            conn.execute(
                "INSERT INTO notifications (id, user_id, type, title, body, link, created_at) VALUES (?, ?, 'crm_task_due', ?, ?, '/crm/tasks', ?)",
                (str(uuid.uuid4()), owner, f"任务到期：{title}", marker, now),
            )
            created += 1
        conn.commit()
        return created
    finally:
        conn.close()
