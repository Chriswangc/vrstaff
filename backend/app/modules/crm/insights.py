"""M15：轻量 CRM AI（记录快照摘要 / 业务问答）与文档绑定。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.api.deps import UserContext
from app.config import settings
from app.modules.common.errors import ApiError
from app.modules.crm.service import get_record
from app.storage import dbx
from app.utils.security import mask_sensitive

SUBJECT_RESOURCE = {"customer": "customers", "lead": "leads", "opportunity": "opportunities"}


def _snapshot(
    subject_type: str, subject_id: str, user: UserContext
) -> tuple[str, dict[str, Any], list[str]]:
    resource = SUBJECT_RESOURCE.get(subject_type)
    if not resource:
        raise ApiError(422, "crm.ai.subject.invalid", "不支持的洞察对象")
    record = get_record(resource, user, subject_id)
    conn = dbx.connect()
    try:
        activities = conn.execute(
            "SELECT subject, content FROM crm.activities WHERE customer_id = ? OR opportunity_id = ? "
            "ORDER BY occurred_at DESC LIMIT 5",
            (subject_id, subject_id),
        ).fetchall()
    finally:
        conn.close()
    masked, _ = mask_sensitive(json.dumps(record, ensure_ascii=False, default=str))
    activity_text, _ = mask_sensitive(
        json.dumps(
            [{"subject": row[0], "content": row[1]} for row in activities], ensure_ascii=False
        )
    )
    evidence = [
        f"{subject_type}.{key}: {record.get(key)}"
        for key in ("name", "status", "amount", "stage", "level")
        if record.get(key) is not None
    ]
    evidence.extend(f"activity.subject: {row[0]}" for row in activities)
    return f"记录：{masked}\n最近跟进：{activity_text}", record, evidence


def summarize(subject_type: str, subject_id: str, user: UserContext) -> dict[str, Any]:
    if not settings.LLM_API_KEY:
        raise ApiError(503, "crm.ai.not_configured", "LLM 密钥未配置，业务智能当前不可用")
    snapshot, _record, evidence = _snapshot(subject_type, subject_id, user)
    from langchain_core.messages import HumanMessage, SystemMessage

    from app.utils.llm import chat_invoke, get_llm

    response = chat_invoke(
        get_llm(),
        [
            SystemMessage(
                content="你是工业设备与 CRM 客户经营助手。只根据给定记录输出简洁中文摘要，并引用字段名。不要编造。"
            ),
            HumanMessage(content=snapshot),
        ],
        node="crm_insight",
    )
    return {"summary": str(getattr(response, "content", response)), "evidence": evidence}


def ask(
    question: str, user: UserContext, subject_type: str | None = None, subject_id: str | None = None
) -> dict[str, Any]:
    if not settings.LLM_API_KEY:
        raise ApiError(503, "crm.ai.not_configured", "LLM 密钥未配置，业务智能当前不可用")
    context = ""
    evidence: list[str] = []
    if subject_type and subject_id:
        context, _record, evidence = _snapshot(subject_type, subject_id, user)
    sanitized, _ = mask_sensitive(question)
    if not context:
        # ⭐ 2026-12-21 评审修复: 无 subject 时的客户快照也受数据范围约束 (§6.3)。
        from app.modules.rbac.data_scope import apply_scope, resolve_scopes

        scopes = resolve_scopes(user, "crm.customer", "read")
        scope_sql, scope_params = apply_scope("x", scopes, user)
        ctx = dbx.connect()
        try:
            rows = ctx.execute(
                "SELECT x.name, x.industry, x.level FROM crm.customers x "
                f"WHERE x.deleted_at IS NULL AND (({scope_sql}) "
                "OR COALESCE(x.is_public_pool, FALSE) = TRUE) "
                "ORDER BY x.updated_at DESC LIMIT 20",  # noqa: S608
                scope_params,
            ).fetchall()
            context, _ = mask_sensitive(
                json.dumps(
                    [{"name": r[0], "industry": r[1], "level": r[2]} for r in rows],
                    ensure_ascii=False,
                )
            )
            evidence = ["customers.name", "customers.industry"]
        finally:
            ctx.close()
    from langchain_core.messages import HumanMessage, SystemMessage

    from app.utils.llm import chat_invoke, get_llm

    response = chat_invoke(
        get_llm(),
        [
            SystemMessage(content="根据提供的业务记录回答中文问题；不知道就明说，并列出引用字段。"),
            HumanMessage(content=f"问题：{sanitized}\n业务快照：{context}"),
        ],
        node="crm_intelligence_ask",
    )
    return {"summary": str(getattr(response, "content", response)), "evidence": evidence}


def get_bindings(document_id: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT subject_type, subject_id, created_at FROM crm.document_bindings WHERE document_id = ? ORDER BY subject_type, subject_id",
            (document_id,),
        ).fetchall()
        return {
            "document_id": document_id,
            "items": [{"subject_type": r[0], "subject_id": r[1], "created_at": r[2]} for r in rows],
        }
    finally:
        conn.close()


def put_bindings(
    document_id: str, bindings: list[dict[str, str]], user: UserContext
) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        conn.execute("DELETE FROM crm.document_bindings WHERE document_id = ?", (document_id,))
        for binding in bindings:
            conn.execute(
                "INSERT INTO crm.document_bindings (document_id, subject_type, subject_id, created_at) VALUES (?, ?, ?, ?)",
                (document_id, binding["subject_type"], binding["subject_id"], datetime.now(UTC)),
            )
        conn.commit()
        from app.modules.logging.audit import audit

        audit.record(user.id, "crm.document.bind", "document", document_id, "SUCCESS")
    finally:
        conn.close()
    return get_bindings(document_id)
