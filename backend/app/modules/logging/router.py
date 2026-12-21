"""M07：操作审计只读查询。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.modules.common.deps import UserContext, require_permission
from app.modules.common.errors import ApiError
from app.modules.common.pagination import Page
from app.storage import dbx

router = APIRouter(prefix="/api/admin/audit-logs", tags=["audit"])


def _out(row: Any) -> dict[str, Any]:
    metadata = row[8]
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except ValueError:
            metadata = {}
    created = row[9]
    return {
        "id": row[0],
        "trace_id": row[1],
        "actor_user_id": row[2],
        "action": row[3],
        "resource_type": row[4],
        "resource_id": row[5],
        "result": row[6],
        "summary": row[7],
        "metadata": metadata or {},
        "created_at": created.isoformat() if isinstance(created, datetime) else created,
    }


@router.get("")
def list_logs(
    keyword: str | None = None,
    action: str | None = None,
    result: str | None = None,
    resource_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _user: UserContext = Depends(require_permission("system:audit:read")),
) -> Page[dict]:
    clauses: list[str] = []
    params: list[Any] = []
    if keyword:
        clauses.append("(summary ILIKE ? OR action ILIKE ? OR resource_id ILIKE ?)")
        params.extend([f"%{keyword}%", f"%{keyword}%", f"%{keyword}%"])
    for column, value in (("action", action), ("result", result), ("resource_type", resource_type)):
        if value:
            clauses.append(f"{column} = ?")
            params.append(value)
    if date_from:
        clauses.append("created_at >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("created_at <= ?")
        params.append(date_to)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = dbx.connect()
    try:
        count_row = conn.execute(
            f"SELECT COUNT(*) FROM operation_logs{where}", params  # noqa: S608
        ).fetchone()
        assert count_row is not None
        total = int(count_row[0])
        rows = conn.execute(
            "SELECT id, trace_id, actor_user_id, action, resource_type, resource_id, result, summary, "
            f"metadata, created_at FROM operation_logs{where} ORDER BY id DESC LIMIT ? OFFSET ?",  # noqa: S608
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
    finally:
        conn.close()
    return Page(
        items=[_out(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
        total_pages=(total + page_size - 1) // page_size,
    )


@router.get("/{log_id}")
def get_log(
    log_id: int,
    _user: UserContext = Depends(require_permission("system:audit:read")),
) -> dict:
    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT id, trace_id, actor_user_id, action, resource_type, resource_id, result, summary, "
            "metadata, created_at FROM operation_logs WHERE id = ?",
            (log_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise ApiError(404, "audit.log.not_found", "审计记录不存在")
    return _out(row)
