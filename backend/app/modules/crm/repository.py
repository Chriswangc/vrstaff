"""
模块名: modules.crm.repository
作用: CRM 七个资源的白名单 SQL 仓储。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · M11
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

RESOURCE_FIELDS: dict[str, tuple[str, ...]] = {
    "customers": (
        "id",
        "name",
        "normalized_name",
        "owner_user_id",
        "team_id",
        "industry",
        "level",
        "status",
        "phone",
        "email",
        "address",
        "is_public_pool",
        "pool_reason",
        "released_at",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "leads": (
        "id",
        "name",
        # ⭐ 2026-12-21 评审修复: 去重/重复检查依赖 normalized_name, 之前表与字段表都缺它。
        "normalized_name",
        "company",
        "contact_name",
        "phone",
        "email",
        "source",
        "status",
        "owner_user_id",
        "team_id",
        "is_public_pool",
        "pool_reason",
        "released_at",
        "converted_customer_id",
        "converted_opportunity_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "contacts": (
        "id",
        "customer_id",
        "name",
        "title",
        "phone",
        "email",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "opportunities": (
        "id",
        "name",
        "customer_id",
        "stage",
        "amount",
        "currency",
        "expected_close_date",
        "owner_user_id",
        "team_id",
        "is_public_pool",
        "pool_reason",
        "released_at",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "activities": (
        "id",
        "customer_id",
        "contact_id",
        "opportunity_id",
        "type",
        "subject",
        "content",
        "occurred_at",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
    "tasks": (
        "id",
        "title",
        "description",
        "due_at",
        "priority",
        "status",
        "related_type",
        "related_id",
        "owner_user_id",
        "team_id",
        "deleted_at",
        "created_at",
        "updated_at",
    ),
}
POOL_RESOURCES = frozenset({"customers", "leads", "opportunities"})
MUTABLE_FIELDS: dict[str, set[str]] = {
    "customers": {
        "name",
        "normalized_name",
        "industry",
        "level",
        "status",
        "phone",
        "email",
        "address",
    },
    "leads": {"name", "company", "contact_name", "phone", "email", "source", "status"},
    "contacts": {"customer_id", "name", "title", "phone", "email"},
    "opportunities": {"name", "customer_id", "stage", "amount", "currency", "expected_close_date"},
    "activities": {
        "customer_id",
        "contact_id",
        "opportunity_id",
        "type",
        "subject",
        "content",
        "occurred_at",
    },
    "tasks": {"title", "description", "due_at", "priority", "status", "related_type", "related_id"},
}


def row_dict(resource: str, row: Any) -> dict[str, Any]:
    fields = RESOURCE_FIELDS[resource]
    return {name: row[index] for index, name in enumerate(fields)}


def get(
    conn, resource: str, record_id: str, *, include_deleted: bool = False
) -> dict[str, Any] | None:
    fields = ", ".join(RESOURCE_FIELDS[resource])
    deleted = "" if include_deleted else " AND deleted_at IS NULL"
    row = conn.execute(
        f"SELECT {fields} FROM crm.{resource} WHERE id = ?{deleted}",  # noqa: S608
        (record_id,),
    ).fetchone()
    return row_dict(resource, row) if row is not None else None


def insert(conn, resource: str, values: dict[str, Any]) -> dict[str, Any]:
    fields = [
        field
        for field in RESOURCE_FIELDS[resource]
        if field in values and field not in {"deleted_at"}
    ]
    placeholders = ", ".join("?" for _ in fields)
    returning = ", ".join(RESOURCE_FIELDS[resource])
    row = conn.execute(
        f"INSERT INTO crm.{resource} ({', '.join(fields)}) VALUES ({placeholders}) RETURNING {returning}",  # noqa: S608
        [values[field] for field in fields],
    ).fetchone()
    return row_dict(resource, row)


def update(conn, resource: str, record_id: str, values: dict[str, Any]) -> dict[str, Any] | None:
    assignments = ", ".join(f"{field} = ?" for field in values)
    returning = ", ".join(RESOURCE_FIELDS[resource])
    row = conn.execute(
        f"UPDATE crm.{resource} SET {assignments} WHERE id = ? AND deleted_at IS NULL RETURNING {returning}",  # noqa: S608
        [*values.values(), record_id],
    ).fetchone()
    return row_dict(resource, row) if row is not None else None


def soft_delete(conn, resource: str, record_id: str) -> bool:
    now = datetime.now(UTC)
    cur = conn.execute(
        f"UPDATE crm.{resource} SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",  # noqa: S608
        (now, now, record_id),
    )
    return int(getattr(cur, "rowcount", 0) or 0) > 0
