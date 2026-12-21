"""
模块名: modules.crm.service
作用: CRM 状态机、公海、去重、数据范围、审计与设备关联。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · M11
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.api.deps import UserContext
from app.modules.common.errors import ApiError
from app.modules.common.pagination import Page
from app.modules.crm import repository as repo
from app.modules.logging.audit import audit
from app.modules.rbac.data_scope import apply_scope, assert_can_access, resolve_scopes
from app.storage import dbx

LEAD_TRANSITIONS = {
    "NEW": {"ASSIGNED", "INVALID"},
    "ASSIGNED": {"FOLLOWING", "INVALID"},
    "FOLLOWING": {"QUALIFIED", "INVALID"},
    "QUALIFIED": set(),
    "INVALID": set(),
}
OPPORTUNITY_STAGES = {
    "QUALIFICATION": {"PROPOSAL", "LOST"},
    "PROPOSAL": {"NEGOTIATION", "LOST"},
    "NEGOTIATION": {"WON", "LOST"},
    "WON": set(),
    "LOST": set(),
}


def normalize_name(name: str) -> str:
    value = unicodedata.normalize("NFKC", name or "").strip().lower()
    return re.sub(r"[\s\-_·.,，。]+", "", value)


def _now() -> datetime:
    return datetime.now(UTC)


def _id() -> str:
    return str(uuid.uuid4())


def _filtered_values(resource: str, raw: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in raw.items() if key in repo.MUTABLE_FIELDS[resource]}


def _resource_name(resource: str) -> str:
    """⭐ 2026-12-21 评审修复: 显式白名单, 不再用截尾 (opportunities/activities 会截错)。"""
    mapping = {
        "customers": "customer",
        "leads": "lead",
        "contacts": "contact",
        "opportunities": "opportunity",
        "activities": "activity",
        "tasks": "task",
    }
    return mapping[resource]


def _enqueue(conn, resource: str, record_id: str, op: str = "upsert") -> None:
    mapping = {
        "customers": "customer",
        "leads": "lead",
        "contacts": "contact",
        "opportunities": "opportunity",
        "activities": "activity",
        "tasks": "task",
    }
    aggregate = mapping.get(resource)
    if aggregate:
        from app.modules.graph.sync import enqueue_graph_event

        enqueue_graph_event(conn, aggregate, record_id, op)


def _drain_graph() -> None:
    """事务提交后尽力排空 outbox；Neo4j 失败保留 PENDING，由同步页重试。"""
    try:
        from app.modules.graph.sync import drain_outbox

        drain_outbox(limit=20)
    except Exception:  # noqa: BLE001 - 图谱同步不可用不能回滚已提交的业务写入
        pass


def list_records(
    resource: str,
    user: UserContext,
    *,
    page: int,
    page_size: int,
    query: str | None = None,
    include_pool: bool = False,
    status: str | None = None,
) -> Page[dict[str, Any]]:
    table = f"crm.{resource}"
    alias = "x"
    scopes = resolve_scopes(user, f"crm.{_resource_name(resource)}", "read")
    scope_sql, params = apply_scope(alias, scopes, user)
    if resource in repo.POOL_RESOURCES and include_pool:
        # ⭐ 2026-12-21 评审修复: 公海记录不受三档范围限制 (§6.3: 全员可读、可认领)。
        #   公海行的 owner/team 已置 NULL, 叠加范围子句会让 TEAM/SELF 用户拿到空列表。
        clauses = [f"{alias}.deleted_at IS NULL", f"{alias}.is_public_pool = TRUE"]
        params = []
    else:
        clauses = [f"{alias}.deleted_at IS NULL", f"({scope_sql})"]
        if resource in repo.POOL_RESOURCES:
            clauses.append(f"COALESCE({alias}.is_public_pool, FALSE) = FALSE")
    if query:
        text_column = "name" if "name" in repo.RESOURCE_FIELDS[resource] else "title"
        clauses.append(f"{alias}.{text_column} ILIKE ?")
        params.append(f"%{query}%")
    if status and "status" in repo.RESOURCE_FIELDS[resource]:
        clauses.append(f"{alias}.status = ?")
        params.append(status)
    where = " AND ".join(clauses)
    fields = ", ".join(f"{alias}.{field}" for field in repo.RESOURCE_FIELDS[resource])
    conn = dbx.connect()
    try:
        count_row = conn.execute(
            f"SELECT COUNT(*) FROM {table} {alias} WHERE {where}", params  # noqa: S608
        ).fetchone()
        assert count_row is not None
        total = int(count_row[0])
        rows = conn.execute(
            f"SELECT {fields} FROM {table} {alias} WHERE {where} ORDER BY {alias}.created_at DESC, {alias}.id DESC LIMIT ? OFFSET ?",  # noqa: S608
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
    finally:
        conn.close()
    return Page(
        items=[repo.row_dict(resource, row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
        total_pages=(total + page_size - 1) // page_size,
    )


def get_record(resource: str, user: UserContext, record_id: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        row = repo.get(conn, resource, record_id)
    finally:
        conn.close()
    if row is None:
        raise ApiError(404, "crm.record.not_found", "记录不存在")
    assert_can_access(user, f"crm.{_resource_name(resource)}", "read", row)
    return row


def create_record(resource: str, user: UserContext, raw: dict[str, Any]) -> dict[str, Any]:
    values = _filtered_values(resource, raw)
    required = {
        "customers": ("name",),
        "leads": ("name",),
        "contacts": ("name",),
        "opportunities": ("name",),
        "activities": ("subject",),
        "tasks": ("title",),
    }[resource]
    for field in required:
        if not str(values.get(field) or "").strip():
            raise ApiError(422, "crm.validation.required", f"{field} 必填")
    values.update(
        {
            "id": _id(),
            "owner_user_id": user.id,
            "team_id": user.team_id,
            "created_at": _now(),
            "updated_at": _now(),
        }
    )
    if resource in {"customers", "leads"}:
        values["normalized_name"] = normalize_name(str(values["name"]))
        values.setdefault("status", "active" if resource == "customers" else "NEW")
        if resource == "leads" and values["status"] != "NEW":
            # ⭐ 2026-12-21 评审修复: 新建只能从 NEW 开始, 状态机不能被初始值绕过。
            raise ApiError(
                422,
                "crm.lead.invalid_transition",
                f"新建线索的初始状态只能是 NEW，不能是 {values['status']}",
            )
    if resource in repo.POOL_RESOURCES:
        values["is_public_pool"] = False
    if resource == "opportunities":
        values.setdefault("stage", "QUALIFICATION")
        if values["stage"] != "QUALIFICATION":
            # ⭐ 2026-12-21 评审修复: 商机新建只能从 QUALIFICATION 开始。
            raise ApiError(
                422,
                "crm.opportunity.invalid_transition",
                f"新建商机的初始阶段只能是 QUALIFICATION，不能是 {values['stage']}",
            )
        values["amount"] = Decimal(str(values.get("amount") or 0)).quantize(Decimal("0.01"))
        values.setdefault("currency", "CNY")
    if resource == "activities":
        values.setdefault("occurred_at", _now())
    conn = dbx.connect()
    try:
        row = repo.insert(conn, resource, values)
        _enqueue(conn, resource, row["id"])
        conn.commit()
        audit.record(
            user.id,
            f"crm.{_resource_name(resource)}.create",
            _resource_name(resource),
            row["id"],
            "SUCCESS",
        )
        _drain_graph()
        return row
    except dbx.IntegrityError as exc:
        conn.rollback()
        audit.record(
            user.id,
            f"crm.{_resource_name(resource)}.create",
            _resource_name(resource),
            "",
            "FAILURE",
            str(exc),
        )
        raise ApiError(409, "crm.record.duplicate", "名称已存在", "请先检索重复记录") from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _validate_transition(resource: str, current: dict[str, Any], patch: dict[str, Any]) -> None:
    """⭐ 2026-12-21 评审修复: PATCH 里的 status/stage/patch 也走状态机校验, 不能绕过。"""
    if resource == "leads" and "status" in patch:
        target = str(patch["status"]).upper()
        patch["status"] = target
        if target != current["status"] and target not in LEAD_TRANSITIONS.get(
            current["status"], set()
        ):
            raise ApiError(
                422, "crm.lead.invalid_transition", f"线索不能从 {current['status']} 变为 {target}"
            )
    if resource == "opportunities" and "stage" in patch:
        target = str(patch["stage"]).upper()
        patch["stage"] = target
        if target != current["stage"] and target not in OPPORTUNITY_STAGES.get(
            current["stage"], set()
        ):
            raise ApiError(
                422,
                "crm.opportunity.invalid_transition",
                f"商机不能从 {current['stage']} 进入 {target}",
            )
        amount = Decimal(str(patch.get("amount", current.get("amount") or 0)))
        if target in {"PROPOSAL", "NEGOTIATION"} and amount <= 0:
            raise ApiError(422, "crm.opportunity.amount_required", "进入报价/谈判前必须填写金额")


def update_record(
    resource: str, user: UserContext, record_id: str, raw: dict[str, Any]
) -> dict[str, Any]:
    patch = _filtered_values(resource, raw)
    if resource in {"customers", "leads"} and "name" in patch:
        patch["normalized_name"] = normalize_name(str(patch["name"]))
    if resource == "opportunities" and "amount" in patch:
        patch["amount"] = Decimal(str(patch["amount"])).quantize(Decimal("0.01"))
    if not patch:
        return get_record(resource, user, record_id)
    conn = dbx.connect()
    try:
        current = repo.get(conn, resource, record_id)
        if current is None:
            raise ApiError(404, "crm.record.not_found", "记录不存在")
        assert_can_access(user, f"crm.{_resource_name(resource)}", "write", current)
        _validate_transition(resource, current, patch)
        patch["updated_at"] = _now()
        row = repo.update(conn, resource, record_id, patch)
        _enqueue(conn, resource, record_id)
        conn.commit()
        audit.record(
            user.id,
            f"crm.{_resource_name(resource)}.update",
            _resource_name(resource),
            record_id,
            "SUCCESS",
        )
        _drain_graph()
        assert row is not None
        return row
    except dbx.IntegrityError as exc:
        conn.rollback()
        raise ApiError(409, "crm.record.duplicate", "名称已存在") from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def delete_record(resource: str, user: UserContext, record_id: str) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        current = repo.get(conn, resource, record_id)
        if current is None:
            raise ApiError(404, "crm.record.not_found", "记录不存在")
        assert_can_access(user, f"crm.{_resource_name(resource)}", "write", current)
        repo.soft_delete(conn, resource, record_id)
        _enqueue(conn, resource, record_id, "delete")
        conn.commit()
        audit.record(
            user.id,
            f"crm.{_resource_name(resource)}.delete",
            _resource_name(resource),
            record_id,
            "SUCCESS",
        )
        _drain_graph()
        return {"ok": True, "id": record_id}
    finally:
        conn.close()


def transition_lead(user: UserContext, lead_id: str, target: str) -> dict[str, Any]:
    target = target.upper()
    current = get_record("leads", user, lead_id)
    if target not in LEAD_TRANSITIONS.get(current["status"], set()):
        raise ApiError(
            422, "crm.lead.invalid_transition", f"线索不能从 {current['status']} 变为 {target}"
        )
    return update_record("leads", user, lead_id, {"status": target})


def transition_opportunity(user: UserContext, opportunity_id: str, stage: str) -> dict[str, Any]:
    stage = stage.upper()
    current = get_record("opportunities", user, opportunity_id)
    if stage not in OPPORTUNITY_STAGES.get(current["stage"], set()):
        raise ApiError(
            422, "crm.opportunity.invalid_transition", f"商机不能从 {current['stage']} 进入 {stage}"
        )
    if stage in {"PROPOSAL", "NEGOTIATION"} and Decimal(str(current.get("amount") or 0)) <= 0:
        raise ApiError(422, "crm.opportunity.amount_required", "进入报价/谈判前必须填写金额")
    return update_record("opportunities", user, opportunity_id, {"stage": stage})


def convert_lead(user: UserContext, lead_id: str) -> dict[str, Any]:
    lead = get_record("leads", user, lead_id)
    if lead["status"] != "QUALIFIED":
        raise ApiError(422, "crm.lead.not_qualified", "只有已确认线索可以转化")
    customer = create_record(
        "customers",
        user,
        {
            "name": lead.get("company") or lead["name"],
            "industry": "",
            "level": "B",
            "phone": lead.get("phone", ""),
            "email": lead.get("email", ""),
        },
    )
    opportunity = create_record(
        "opportunities",
        user,
        {
            "name": f"{lead['name']} 商机",
            "customer_id": customer["id"],
            "stage": "QUALIFICATION",
            "amount": 0,
            "currency": "CNY",
        },
    )
    # ⭐ 2026-12-21 评审修复: converted_* 不在用户可改字段 (MUTABLE_FIELDS) 里,
    #   之前经 update_record 会被 _filtered_values 清空丢弃 ⇒ 回写永远为 NULL。
    #   这里走内部写路径 (不暴露给 PATCH), 并保留写范围断言与审计。
    conn = dbx.connect()
    try:
        current = repo.get(conn, "leads", lead_id)
        if current is None:
            raise ApiError(404, "crm.record.not_found", "记录不存在")
        assert_can_access(user, "crm.lead", "write", current)
        row = repo.update(
            conn,
            "leads",
            lead_id,
            {
                "converted_customer_id": customer["id"],
                "converted_opportunity_id": opportunity["id"],
                "updated_at": _now(),
            },
        )
        _enqueue(conn, "leads", lead_id)
        conn.commit()
        audit.record(user.id, "crm.lead.convert", "lead", lead_id, "SUCCESS", customer["id"])
        _drain_graph()
        assert row is not None
        updated = row
    finally:
        conn.close()
    return {"lead": updated, "customer": customer, "opportunity": opportunity}


def release_to_pool(
    resource: str, user: UserContext, record_id: str, reason: str
) -> dict[str, Any]:
    if resource not in {"customers", "leads"}:
        raise ApiError(422, "crm.pool.unsupported", "该资源不支持公海")
    current = get_record(resource, user, record_id)
    assert_can_access(user, f"crm.{_resource_name(resource)}", "write", current)
    conn = dbx.connect()
    try:
        now = _now()
        row = repo.update(
            conn,
            resource,
            record_id,
            {
                "owner_user_id": None,
                "team_id": None,
                "is_public_pool": True,
                "pool_reason": reason,
                "released_at": now,
                "updated_at": now,
            },
        )
        _enqueue(conn, resource, record_id)
        conn.commit()
        audit.record(
            user.id,
            f"crm.{_resource_name(resource)}.release",
            _resource_name(resource),
            record_id,
            "SUCCESS",
            reason,
        )
        from app.modules.notifications.service import notify

        for admin_row in conn.execute(
            "SELECT DISTINCT user_id FROM user_roles WHERE role_id = 'role_admin'",
        ).fetchall():
            notify(
                str(admin_row[0]),
                type="crm_pool",
                title=f"公海新增：{current.get('name') or record_id}",
                body=f"释放原因：{reason}",
                link="/crm/lifecycle",
            )
        _drain_graph()
        assert row is not None
        return row
    finally:
        conn.close()


def claim_from_pool(resource: str, user: UserContext, record_id: str) -> dict[str, Any]:
    if resource not in {"customers", "leads"}:
        raise ApiError(422, "crm.pool.unsupported", "该资源不支持公海")
    conn = dbx.connect()
    try:
        current = repo.get(conn, resource, record_id)
        if current is None:
            raise ApiError(404, "crm.record.not_found", "记录不存在")
        if not (current.get("owner_user_id") in (None, "") and current.get("is_public_pool")):
            raise ApiError(409, "crm.pool.not_in_pool", "记录不在公海")
        row = repo.update(
            conn,
            resource,
            record_id,
            {
                "owner_user_id": user.id,
                "team_id": user.team_id,
                "is_public_pool": False,
                "pool_reason": None,
                "released_at": None,
                "updated_at": _now(),
            },
        )
        _enqueue(conn, resource, record_id)
        conn.commit()
        audit.record(
            user.id,
            f"crm.{_resource_name(resource)}.claim",
            _resource_name(resource),
            record_id,
            "SUCCESS",
        )
        _drain_graph()
        assert row is not None
        return row
    finally:
        conn.close()


def list_duplicates(user: UserContext) -> dict[str, Any]:
    conn = dbx.connect()
    try:
        groups: list[dict[str, Any]] = []
        for resource in ("customers", "leads"):
            # ⭐ 2026-12-21 评审修复: 去重结果也受数据范围约束, 不把跨团队记录泄漏出去。
            scopes = resolve_scopes(user, f"crm.{_resource_name(resource)}", "read")
            scope_sql, scope_params = apply_scope("x", scopes, user)
            rows = conn.execute(
                f"SELECT x.normalized_name, COUNT(*) FROM crm.{resource} x "  # noqa: S608
                f"WHERE x.deleted_at IS NULL AND ({scope_sql}) "
                "GROUP BY x.normalized_name HAVING COUNT(*) > 1",
                scope_params,
            ).fetchall()
            for normalized, count in rows:
                items = conn.execute(
                    f"SELECT x.id, x.name FROM crm.{resource} x "  # noqa: S608
                    f"WHERE x.normalized_name = ? AND x.deleted_at IS NULL AND ({scope_sql})",
                    (normalized, *scope_params),
                ).fetchall()
                groups.append(
                    {
                        "resource": resource,
                        "normalized_name": normalized,
                        "count": int(count),
                        "items": [{"id": r[0], "name": r[1]} for r in items],
                    }
                )
        return {"groups": groups}
    finally:
        conn.close()


def list_customer_assets(customer_id: str, user: UserContext) -> dict[str, Any]:
    get_record("customers", user, customer_id)
    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT asset_no, created_at FROM crm.customer_assets WHERE customer_id = ? ORDER BY asset_no",
            (customer_id,),
        ).fetchall()
        return {"items": [{"asset_no": row[0], "created_at": row[1]} for row in rows]}
    finally:
        conn.close()


def attach_customer_asset(customer_id: str, asset_no: str, user: UserContext) -> dict[str, Any]:
    current = get_record("customers", user, customer_id)
    assert_can_access(user, "crm.customer", "write", current)
    conn = dbx.connect()
    try:
        exists = conn.execute(
            "SELECT 1 FROM eam.equipment WHERE asset_no = ?", (asset_no,)
        ).fetchone()
        if exists is None:
            raise ApiError(422, "crm.asset.not_found", "设备台账不存在")
        try:
            conn.execute(
                "INSERT INTO crm.customer_assets (customer_id, asset_no, created_at) VALUES (?, ?, ?)",
                (customer_id, asset_no, _now()),
            )
            conn.commit()
        except dbx.IntegrityError as exc:
            conn.rollback()
            raise ApiError(
                409, "crm.asset.already_attached", "设备已关联其他客户或已在本客户名下"
            ) from exc
        audit.record(
            user.id, "crm.customer.asset.attach", "customer", customer_id, "SUCCESS", asset_no
        )
        return {"customer_id": customer_id, "asset_no": asset_no}
    finally:
        conn.close()


def detach_customer_asset(customer_id: str, asset_no: str, user: UserContext) -> dict[str, Any]:
    current = get_record("customers", user, customer_id)
    assert_can_access(user, "crm.customer", "write", current)
    conn = dbx.connect()
    try:
        cur = conn.execute(
            "DELETE FROM crm.customer_assets WHERE customer_id = ? AND asset_no = ?",
            (customer_id, asset_no),
        )
        conn.commit()
        if not int(getattr(cur, "rowcount", 0) or 0):
            raise ApiError(404, "crm.asset.not_attached", "设备未关联此客户")
        audit.record(
            user.id, "crm.customer.asset.detach", "customer", customer_id, "SUCCESS", asset_no
        )
        return {"ok": True}
    finally:
        conn.close()
