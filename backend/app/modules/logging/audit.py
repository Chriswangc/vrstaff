"""
模块名: modules.logging.audit
作用: 所有新业务写操作的操作审计唯一入口。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · §6.6 · M07
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.storage import dbx


class AuditService:
    def record(
        self,
        actor_user_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        result: str,
        summary: str = "",
        metadata: dict[str, Any] | None = None,
        trace_id: str = "",
    ) -> None:
        if not trace_id:
            try:
                from app.observability.tracer import current_trace_context

                trace_id = str((current_trace_context() or {}).get("trace_id") or "")
            except Exception:  # noqa: BLE001 - 观测上下文失败不影响审计落库
                trace_id = ""
        conn = dbx.connect()
        try:
            conn.execute(
                "INSERT INTO operation_logs "
                "(trace_id, actor_user_id, action, resource_type, resource_id, result, summary, metadata, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    trace_id,
                    actor_user_id,
                    action,
                    resource_type,
                    resource_id,
                    result,
                    summary,
                    json.dumps(metadata or {}, ensure_ascii=False),
                    datetime.now(UTC),
                ),
            )
            conn.commit()
        finally:
            conn.close()


audit = AuditService()
