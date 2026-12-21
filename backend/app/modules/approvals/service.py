"""M13：单级业务审批、留痕、自审批拦截与业务状态联动。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.api.deps import UserContext
from app.modules.common.errors import ApiError
from app.modules.notifications.service import notify
from app.storage import dbx

DECIDE_PERMISSION = {
    "quote": "approval:quote:decide",
    "contract": "approval:contract:decide",
}


def required_permission(subject_type: str) -> str:
    return DECIDE_PERMISSION.get(subject_type, "action:approve")


def _out(row: Any) -> dict[str, Any]:
    payload = row[8]
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    return {
        "id": row[0],
        "subject_type": row[1],
        "subject_id": row[2],
        "title": row[3],
        "applicant_user_id": row[4],
        "status": row[5],
        "required_permission": row[6],
        "decision_note": row[7],
        "payload": payload or {},
        "decided_by": row[9],
        "decided_at": row[10],
        "created_at": row[11],
        "updated_at": row[12],
    }


COLS = "id, subject_type, subject_id, title, applicant_user_id, status, required_permission, decision_note, payload, decided_by, decided_at, created_at, updated_at"


def submit(
    user: UserContext,
    *,
    subject_type: str,
    subject_id: str,
    title: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    aid = str(uuid.uuid4())
    now = datetime.now(UTC)
    permission = required_permission(subject_type)
    conn = dbx.connect()
    try:
        row = conn.execute(
            "INSERT INTO approvals (id, subject_type, subject_id, title, applicant_user_id, required_permission, payload, created_at, updated_at) "
            f"VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING {COLS}",  # noqa: S608
            (
                aid,
                subject_type,
                subject_id,
                title,
                user.id,
                permission,
                json.dumps(payload or {}, ensure_ascii=False, default=str),
                now,
                now,
            ),
        ).fetchone()
        conn.execute(
            "INSERT INTO approval_actions (approval_id, actor_user_id, action, note, created_at) VALUES (?, ?, 'submit', '', ?)",
            (aid, user.id, now),
        )
        approvers = conn.execute(
            "SELECT DISTINCT ur.user_id FROM user_roles ur WHERE ur.role_id = 'role_admin'"
        ).fetchall()
        conn.commit()
        for approver in approvers:
            notify(
                str(approver[0]),
                type="approval",
                title=f"待审批：{title}",
                link=f"/approvals/detail/{aid}",
            )
        return _out(row)
    finally:
        conn.close()


def list_business(user: UserContext, kind: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        if kind == "inbox":
            rows = conn.execute(
                f"SELECT {COLS} FROM approvals WHERE status = 'pending' ORDER BY created_at DESC"  # noqa: S608
            ).fetchall()
            rows = [row for row in rows if row[6] in user.permissions]
        elif kind == "initiated":
            rows = conn.execute(
                f"SELECT {COLS} FROM approvals WHERE applicant_user_id = ? ORDER BY created_at DESC",  # noqa: S608
                (user.id,),
            ).fetchall()
        elif kind == "processed":
            rows = conn.execute(
                f"SELECT {COLS} FROM approvals WHERE decided_by = ? ORDER BY decided_at DESC",  # noqa: S608
                (user.id,),
            ).fetchall()
        else:
            raise ApiError(422, "approvals.kind.invalid", "未知审批列表类型")
        return {"items": [_out(row) for row in rows], "total": len(rows)}
    finally:
        conn.close()


def detail(user: UserContext, approval_id: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        row = conn.execute(f"SELECT {COLS} FROM approvals WHERE id = ?", (approval_id,)).fetchone()  # noqa: S608
        if row is None:
            raise ApiError(404, "approvals.approval.not_found", "审批单不存在")
        item = _out(row)
        can_see = (
            item["applicant_user_id"] == user.id
            or item["decided_by"] == user.id
            or item["required_permission"] in user.permissions
        )
        if not can_see:
            raise ApiError(403, "approvals.approval.forbidden", "无权查看该审批")
        actions = conn.execute(
            "SELECT id, actor_user_id, action, note, created_at FROM approval_actions WHERE approval_id = ? ORDER BY id",
            (approval_id,),
        ).fetchall()
        item["actions"] = [
            {"id": a[0], "actor_user_id": a[1], "action": a[2], "note": a[3], "created_at": a[4]}
            for a in actions
        ]
        return item
    finally:
        conn.close()


def _apply_subject_result(conn, item: dict[str, Any], approved: bool | None) -> None:
    """审批结果联动业务对象状态。approved=None 表示撤回: pending → 草稿。"""
    if item["subject_type"] not in {"quote", "contract"}:
        return
    table = "quotes" if item["subject_type"] == "quote" else "contracts"
    status = "draft" if approved is None else ("approved" if approved else "rejected")
    guard = " AND status = 'pending'" if approved is None else ""
    conn.execute(
        f"UPDATE crm.{table} SET status = ?, updated_at = ? WHERE id = ?{guard}",  # noqa: S608
        (status, datetime.now(UTC), item["subject_id"]),
    )


def decide(user: UserContext, approval_id: str, *, approve: bool, note: str = "") -> dict[str, Any]:
    conn = dbx.connect()
    try:
        row = conn.execute(f"SELECT {COLS} FROM approvals WHERE id = ?", (approval_id,)).fetchone()  # noqa: S608
        if row is None:
            raise ApiError(404, "approvals.approval.not_found", "审批单不存在")
        item = _out(row)
        if item["required_permission"] not in user.permissions:
            raise ApiError(403, "approvals.decision.forbidden", "缺少审批决定权限")
        if item["applicant_user_id"] == user.id:
            raise ApiError(403, "approvals.self_decision", "不能审批自己发起的申请")
        if item["status"] != "pending":
            raise ApiError(422, "approvals.invalid_transition", "审批单已处理，不能重复决定")
        now = datetime.now(UTC)
        status = "approved" if approve else "rejected"
        updated = conn.execute(
            f"UPDATE approvals SET status = ?, decided_by = ?, decision_note = ?, decided_at = ?, updated_at = ? "  # noqa: S608
            f"WHERE id = ? AND status = 'pending' RETURNING {COLS}",
            (status, user.id, note, now, now, approval_id),
        ).fetchone()
        if updated is None:
            raise ApiError(409, "approvals.concurrent_decision", "审批单已被处理")
        conn.execute(
            "INSERT INTO approval_actions (approval_id, actor_user_id, action, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (approval_id, user.id, status, note, now),
        )
        _apply_subject_result(conn, item, approve)
        conn.commit()
        notify(
            item["applicant_user_id"],
            type="approval",
            title=f"审批{('通过' if approve else '拒绝')}：{item['title']}",
            link=f"/approvals/detail/{approval_id}",
        )
        return _out(updated)
    finally:
        conn.close()


def withdraw(user: UserContext, approval_id: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        row = conn.execute(f"SELECT {COLS} FROM approvals WHERE id = ?", (approval_id,)).fetchone()  # noqa: S608
        if row is None:
            raise ApiError(404, "approvals.approval.not_found", "审批单不存在")
        item = _out(row)
        if item["applicant_user_id"] != user.id:
            raise ApiError(403, "approvals.withdraw.forbidden", "只能撤回自己的申请")
        if item["status"] != "pending":
            raise ApiError(422, "approvals.invalid_transition", "只有待审批申请可以撤回")
        now = datetime.now(UTC)
        # ⭐ 2026-12-21 评审修复: 撤回也要带 `AND status='pending'` 状态守卫,
        #   与 decide 同口径 —— 并发「已通过 + 撤回」时不能把 approved 覆盖成 withdrawn。
        updated = conn.execute(
            f"UPDATE approvals SET status = 'withdrawn', updated_at = ? WHERE id = ? AND status = 'pending' RETURNING {COLS}",  # noqa: S608
            (now, approval_id),
        ).fetchone()
        if updated is None:
            raise ApiError(409, "approvals.concurrent_decision", "审批单已被处理，不能撤回")
        conn.execute(
            "INSERT INTO approval_actions (approval_id, actor_user_id, action, note, created_at) VALUES (?, ?, 'withdraw', '', ?)",
            (approval_id, user.id, now),
        )
        # ⭐ 2026-12-21 评审修复: 撤回后把报价/合同从 pending 还原为草稿, 否则记录永久锁死。
        _apply_subject_result(conn, item, None)
        conn.commit()
        return _out(updated)
    finally:
        conn.close()
