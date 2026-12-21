"""M14：财务三资源、版本快照、合同设备清单、只追加回款与提交审批。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.api.deps import UserContext
from app.modules.approvals.service import submit as submit_approval
from app.modules.common.errors import ApiError
from app.modules.common.pagination import Page
from app.modules.logging.audit import audit
from app.modules.rbac.data_scope import apply_scope, assert_can_access, resolve_scopes
from app.storage import dbx

FIELDS = {
    "quotes": (
        "id",
        "quote_no",
        "customer_id",
        "opportunity_id",
        "title",
        "amount",
        "currency",
        "valid_until",
        "status",
        "revision",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "contracts": (
        "id",
        "contract_no",
        "customer_id",
        "title",
        "amount",
        "currency",
        "start_date",
        "end_date",
        "status",
        "revision",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "payments": (
        "id",
        "contract_id",
        "amount",
        "currency",
        "received_at",
        "status",
        "note",
        "owner_user_id",
        "team_id",
        "voided_at",
        "void_reason",
        "created_at",
    ),
}
MUTABLE = {
    "quotes": {"title", "amount", "currency", "valid_until", "customer_id", "opportunity_id"},
    "contracts": {"title", "amount", "currency", "start_date", "end_date", "customer_id"},
    "payments": {"note"},
}


def _now() -> datetime:
    return datetime.now(UTC)


def _dict(kind: str, row: Any) -> dict[str, Any]:
    return {name: row[i] for i, name in enumerate(FIELDS[kind])}


def _get_conn(conn, kind: str, record_id: str) -> dict[str, Any]:
    soft = " AND deleted_at IS NULL" if kind != "payments" else ""
    row = conn.execute(
        f"SELECT {', '.join(FIELDS[kind])} FROM crm.{kind} WHERE id = ?{soft}",  # noqa: S608
        (record_id,),
    ).fetchone()
    if row is None:
        raise ApiError(404, "finance.record.not_found", "记录不存在")
    return _dict(kind, row)


def list_records(
    kind: str,
    user: UserContext,
    page: int,
    page_size: int,
    query: str | None = None,
    contract_id: str | None = None,
) -> Page[dict]:
    scopes = resolve_scopes(user, f"crm.{kind[:-1]}", "read")
    scope, params = apply_scope("x", scopes, user)
    clauses = [f"({scope})"]
    if kind != "payments":
        clauses.insert(0, "x.deleted_at IS NULL")
    if query:
        clauses.append("x.title ILIKE ?" if kind != "payments" else "x.note ILIKE ?")
        params.append(f"%{query}%")
    if kind == "payments" and contract_id:
        # ⭐ 2026-12-21 评审修复: 合同详情按合同筛回款, 不再在前端拿全局首页硬筛。
        clauses.append("x.contract_id = ?")
        params.append(contract_id)
    where = " AND ".join(clauses)
    conn = dbx.connect()
    try:
        count_row = conn.execute(
            f"SELECT COUNT(*) FROM crm.{kind} x WHERE {where}", params  # noqa: S608
        ).fetchone()
        assert count_row is not None
        total = int(count_row[0])
        rows = conn.execute(
            f"SELECT {', '.join('x.' + f for f in FIELDS[kind])} FROM crm.{kind} x WHERE {where} "  # noqa: S608
            "ORDER BY x.created_at DESC LIMIT ? OFFSET ?",
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
    finally:
        conn.close()
    return Page(
        items=[_dict(kind, row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
        total_pages=(total + page_size - 1) // page_size,
    )


def get_record(kind: str, user: UserContext, record_id: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        item = _get_conn(conn, kind, record_id)
    finally:
        conn.close()
    # ⭐ 2026-12-21 评审修复: 之前的手写判断在非 ALL 时把同团队一律放行
    #   (配了 SELF 也能读同团队他人单据) ⇒ 统一收口到 assert_can_access。
    assert_can_access(user, f"crm.{kind[:-1]}", "read", item)
    return item


def create_record(kind: str, user: UserContext, raw: dict[str, Any]) -> dict[str, Any]:
    data = {k: v for k, v in raw.items() if k in MUTABLE[kind]}
    if kind in {"quotes", "contracts"}:
        title_key = "title"
        if not str(data.get(title_key) or "").strip():
            raise ApiError(422, "finance.validation.required", "标题必填")
        data["amount"] = Decimal(str(data.get("amount") or 0)).quantize(Decimal("0.01"))
        data.setdefault("currency", "CNY")
        data["id"] = str(uuid.uuid4())
        data[kind[:-1] + "_no"] = f"{kind[:3].upper()}-{uuid.uuid4().hex[:8].upper()}"
        data.update(
            owner_user_id=user.id,
            team_id=user.team_id,
            status="draft",
            revision=1,
            created_at=_now(),
            updated_at=_now(),
        )
    else:
        if not data.get("contract_id") and not raw.get("contract_id"):
            raise ApiError(422, "finance.validation.required", "合同必填")
        data.update(
            id=str(uuid.uuid4()),
            contract_id=raw["contract_id"],
            amount=Decimal(str(raw.get("amount") or 0)).quantize(Decimal("0.01")),
            currency=raw.get("currency") or "CNY",
            received_at=raw.get("received_at") or _now(),
            status="posted",
            note=raw.get("note") or "",
            owner_user_id=user.id,
            team_id=user.team_id,
            created_at=_now(),
        )
    conn = dbx.connect()
    try:
        if kind == "payments":
            contract = _get_conn(conn, "contracts", data["contract_id"])
            # ⭐ 2026-12-21 评审修复: 登记回款也要过合同的数据范围 (不能给他人合同记账)。
            assert_can_access(user, "crm.contract", "write", contract)
            if contract["status"] != "approved":
                raise ApiError(
                    422, "finance.payment.contract_not_approved", "合同审批通过前不能登记回款"
                )
        fields = [f for f in FIELDS[kind] if f in data]
        row = conn.execute(
            f"INSERT INTO crm.{kind} ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)}) RETURNING {', '.join(FIELDS[kind])}",  # noqa: S608
            [data[f] for f in fields],
        ).fetchone()
        assert row is not None
        conn.commit()
        audit.record(user.id, f"finance.{kind}.create", kind, data["id"], "SUCCESS")
        return _dict(kind, row)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def update_record(
    kind: str, user: UserContext, record_id: str, raw: dict[str, Any]
) -> dict[str, Any]:
    if kind == "payments":
        raise ApiError(422, "finance.payment.append_only", "回款账本只追加，不允许修改")
    patch = {k: v for k, v in raw.items() if k in MUTABLE[kind]}
    if "amount" in patch:
        patch["amount"] = Decimal(str(patch["amount"])).quantize(Decimal("0.01"))
    conn = dbx.connect()
    try:
        current = _get_conn(conn, kind, record_id)
        # ⭐ 2026-12-21 评审修复: 单条写操作前必须 assert_can_access (§6.3)。
        assert_can_access(user, f"crm.{kind[:-1]}", "write", current)
        if current["status"] not in {"draft", "rejected"}:
            raise ApiError(422, "finance.record.locked", "审批中或已通过的记录需修订新版本")
        if current["status"] == "rejected":
            # ⭐ 2026-12-21 评审修复: 被拒记录修订后回到草稿, 否则永远无法重新提交。
            patch["status"] = "draft"
        patch.update(revision=int(current["revision"]) + 1, updated_at=_now())
        row = conn.execute(
            f"UPDATE crm.{kind} SET {', '.join(f'{k} = ?' for k in patch)} WHERE id = ? RETURNING {', '.join(FIELDS[kind])}",  # noqa: S608
            [*patch.values(), record_id],
        ).fetchone()
        updated = _dict(kind, row)
        conn.execute(
            f"INSERT INTO crm.{kind[:-1]}_revisions ({kind[:-1]}_id, revision, snapshot, created_by) VALUES (?, ?, ?, ?)",  # noqa: S608
            (
                record_id,
                updated["revision"],
                json.dumps(updated, default=str, ensure_ascii=False),
                user.id,
            ),
        )
        conn.commit()
        audit.record(user.id, f"finance.{kind}.update", kind, record_id, "SUCCESS")
        return updated
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def delete_record(kind: str, user: UserContext, record_id: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        current = _get_conn(conn, kind, record_id)
        # ⭐ 2026-12-21 评审修复: 删除/作废前必须过写范围断言。
        assert_can_access(user, f"crm.{kind[:-1]}", "write", current)
        if kind == "payments":
            if current["status"] == "voided":
                return current
            row = conn.execute(
                "UPDATE crm.payments SET status = 'voided', voided_at = ?, void_reason = ? WHERE id = ? "
                "RETURNING " + ", ".join(FIELDS[kind]),
                (_now(), "用户作废", record_id),
            ).fetchone()
            result = _dict(kind, row)
        else:
            conn.execute(f"UPDATE crm.{kind} SET deleted_at = ? WHERE id = ?", (_now(), record_id))  # noqa: S608
            result = {"ok": True, "id": record_id}
        conn.commit()
        audit.record(user.id, f"finance.{kind}.delete", kind, record_id, "SUCCESS")
        return result
    finally:
        conn.close()


def submit_record(kind: str, user: UserContext, record_id: str) -> dict[str, Any]:
    item = get_record(kind, user, record_id)
    # ⭐ 2026-12-21 评审修复: 提交是写操作, 需过写范围断言 (读范围之外还要写)。
    assert_can_access(user, f"crm.{kind[:-1]}", "write", item)
    if item["status"] != "draft":
        raise ApiError(422, "finance.submit.invalid_status", "只有草稿可以提交审批")
    conn = dbx.connect()
    try:
        conn.execute(
            f"UPDATE crm.{kind} SET status = 'pending', updated_at = ? WHERE id = ?",
            (_now(), record_id),
        )  # noqa: S608
        conn.commit()
    finally:
        conn.close()
    subject = "quote" if kind == "quotes" else "contract"
    try:
        approval = submit_approval(
            user, subject_type=subject, subject_id=record_id, title=item["title"], payload=item
        )
    except Exception:
        # ⭐ 2026-12-21 评审修复: 审批单创建失败要把 pending 还原成草稿,
        #   否则记录永久卡在 pending, 既不能改也不能重新提交。
        restore = dbx.connect()
        try:
            restore.execute(
                f"UPDATE crm.{kind} SET status = 'draft', updated_at = ? WHERE id = ? AND status = 'pending'",  # noqa: S608
                (_now(), record_id),
            )
            restore.commit()
        finally:
            restore.close()
        raise
    audit.record(user.id, f"finance.{kind}.submit", kind, record_id, "SUCCESS", approval["id"])
    return {
        "record_id": record_id,
        "status": "pending",
        "approval_id": approval["id"],
        "approval": approval,
    }


def list_items(contract_id: str, user: UserContext) -> dict[str, Any]:
    get_record("contracts", user, contract_id)
    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT id, contract_id, asset_no, description, created_at FROM crm.contract_items WHERE contract_id = ? ORDER BY asset_no",
            (contract_id,),
        ).fetchall()
        return {
            "items": [
                {
                    "id": r[0],
                    "contract_id": r[1],
                    "asset_no": r[2],
                    "description": r[3],
                    "created_at": r[4],
                }
                for r in rows
            ]
        }
    finally:
        conn.close()


def add_item(
    contract_id: str, asset_no: str, description: str, user: UserContext
) -> dict[str, Any]:
    contract = get_record("contracts", user, contract_id)
    assert_can_access(user, "crm.contract", "write", contract)
    conn = dbx.connect()
    try:
        if (
            conn.execute("SELECT 1 FROM eam.equipment WHERE asset_no = ?", (asset_no,)).fetchone()
            is None
        ):
            raise ApiError(422, "finance.item.asset_not_found", "asset_no 不存在于设备台账")
        item_id = str(uuid.uuid4())
        row = conn.execute(
            "INSERT INTO crm.contract_items (id, contract_id, asset_no, description, created_at) VALUES (?, ?, ?, ?, ?) "
            "RETURNING id, contract_id, asset_no, description, created_at",
            (item_id, contract_id, asset_no, description, _now()),
        ).fetchone()
        assert row is not None
        conn.commit()
        audit.record(
            user.id, "finance.contract.item.add", "contract", contract_id, "SUCCESS", asset_no
        )
        return {
            "id": row[0],
            "contract_id": row[1],
            "asset_no": row[2],
            "description": row[3],
            "created_at": row[4],
        }
    except dbx.IntegrityError as exc:
        conn.rollback()
        raise ApiError(409, "finance.item.duplicate", "设备已在该合同中") from exc
    finally:
        conn.close()


def remove_item(contract_id: str, item_id: str, user: UserContext) -> dict[str, Any]:
    contract = get_record("contracts", user, contract_id)
    assert_can_access(user, "crm.contract", "write", contract)
    conn = dbx.connect()
    try:
        cur = conn.execute(
            "DELETE FROM crm.contract_items WHERE id = ? AND contract_id = ?",
            (item_id, contract_id),
        )
        conn.commit()
        if not int(getattr(cur, "rowcount", 0) or 0):
            raise ApiError(404, "finance.item.not_found", "设备清单项不存在")
        audit.record(
            user.id, "finance.contract.item.remove", "contract", contract_id, "SUCCESS", item_id
        )
        return {"ok": True}
    finally:
        conn.close()


def revisions(kind: str, user: UserContext, record_id: str) -> dict[str, Any]:
    get_record(kind, user, record_id)
    conn = dbx.connect()
    try:
        rows = conn.execute(
            f"SELECT id, revision, snapshot, created_by, created_at FROM crm.{kind[:-1]}_revisions WHERE {kind[:-1]}_id = ? ORDER BY revision DESC",  # noqa: S608
            (record_id,),
        ).fetchall()
        return {
            "items": [
                {
                    "id": r[0],
                    "revision": r[1],
                    "snapshot": r[2],
                    "created_by": r[3],
                    "created_at": r[4],
                }
                for r in rows
            ]
        }
    finally:
        conn.close()
