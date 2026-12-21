"""M18：统一经营看板 KPI，数字与各列表页同源且受视角/数据范围约束。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.api.deps import UserContext
from app.modules.rbac.data_scope import apply_scope, resolve_scopes
from app.storage import dbx


def _effective_scopes(user: UserContext, resource: str, perspective: str) -> tuple[set[str], bool]:
    scopes = resolve_scopes(user, resource, "read")
    if perspective == "self":
        # ⭐ 2026-12-21 评审修复: self 永远在用户范围内, 不算收窄 (之前判断反了)。
        return {"SELF"}, False
    if perspective == "team":
        if "ALL" in scopes:
            return {"TEAM"}, False
        if "TEAM" in scopes:
            return {"TEAM"}, False
        return {"SELF"}, True
    # perspective == "all": 请求全部但用户最大范围不足 ⇒ 收窄并标注
    if "ALL" in scopes:
        return scopes, False
    return scopes, True


def _metric(
    conn,
    *,
    table: str,
    resource: str,
    user: UserContext,
    perspective: str,
    expr: str = "COUNT(*)",
    extra: str = "",
    params: tuple = (),
    soft: bool = True,
) -> tuple[Any, bool]:
    scopes, narrowed = _effective_scopes(user, resource, perspective)
    scope_sql, scope_params = apply_scope("x", scopes, user)
    where = f"({scope_sql})"
    if soft:
        where = f"x.deleted_at IS NULL AND {where}"
    if extra:
        where += f" AND ({extra})"
    row = conn.execute(
        f"SELECT COALESCE({expr}, 0) FROM {table} x WHERE {where}",  # noqa: S608
        (*params, *scope_params),
    ).fetchone()
    value = row[0] if row else 0
    if isinstance(value, Decimal):
        value = float(value)
    return value, narrowed


def overview(user: UserContext, perspective: str = "all") -> dict[str, Any]:
    conn = dbx.connect()
    try:
        metrics: dict[str, Any] = {}
        narrowed_any = False

        def put(
            key: str,
            table: str,
            resource: str,
            expr: str = "COUNT(*)",
            extra: str = "",
            params: tuple = (),
            soft: bool = True,
        ) -> None:
            nonlocal narrowed_any
            value, narrowed = _metric(
                conn,
                table=table,
                resource=resource,
                user=user,
                perspective=perspective,
                expr=expr,
                extra=extra,
                params=params,
                soft=soft,
            )
            metrics[key] = value
            narrowed_any = narrowed_any or narrowed

        put("customers", "crm.customers", "crm.customer")
        put(
            "leads_pending",
            "crm.leads",
            "crm.lead",
            extra="x.status IN ('NEW','ASSIGNED','FOLLOWING')",
        )
        put(
            "opportunities_open",
            "crm.opportunities",
            "crm.opportunity",
            extra="x.stage NOT IN ('WON','LOST')",
        )
        put(
            "opportunity_amount",
            "crm.opportunities",
            "crm.opportunity",
            expr="SUM(x.amount)",
            extra="x.stage NOT IN ('WON','LOST')",
        )
        put(
            "won_amount",
            "crm.opportunities",
            "crm.opportunity",
            expr="SUM(x.amount)",
            extra="x.stage = 'WON'",
        )
        put("contracts_approved", "crm.contracts", "crm.contract", extra="x.status = 'approved'")
        put(
            "payments_posted",
            "crm.payments",
            "crm.payment",
            expr="SUM(x.amount)",
            extra="x.status = 'posted'",
            soft=False,
        )
        put(
            "tickets_open",
            "crm.service_tickets",
            "ops.ticket",
            extra="x.status NOT IN ('closed','cancelled')",
        )
        put(
            "deliveries_active",
            "crm.deliveries",
            "ops.delivery",
            extra="x.status NOT IN ('done','cancelled')",
        )

        scopes, _ = _effective_scopes(user, "crm.activity", perspective)
        scope_sql, scope_params = apply_scope("x", scopes, user)
        rows = conn.execute(
            "SELECT x.id, x.subject, x.type, x.occurred_at, x.customer_id FROM crm.activities x "
            f"WHERE x.deleted_at IS NULL AND ({scope_sql}) ORDER BY x.occurred_at DESC LIMIT 10",  # noqa: S608
            scope_params,
        ).fetchall()
        recent = [
            {"id": r[0], "subject": r[1], "type": r[2], "occurred_at": r[3], "customer_id": r[4]}
            for r in rows
        ]
        opp_scopes, _ = _effective_scopes(user, "crm.opportunity", perspective)
        opp_scope_sql, opp_params = apply_scope("x", opp_scopes, user)
        funnel_rows = conn.execute(
            "SELECT x.stage, COUNT(*), COALESCE(SUM(x.amount), 0) FROM crm.opportunities x "
            f"WHERE x.deleted_at IS NULL AND ({opp_scope_sql}) GROUP BY x.stage",  # noqa: S608
            opp_params,
        ).fetchall()
        funnel = {
            str(stage): {"count": int(count), "amount": float(amount or 0)}
            for stage, count, amount in funnel_rows
        }
        return {
            "perspective": perspective,
            "metrics": metrics,
            "recent_activities": recent,
            "funnel": funnel,
            "perspective_narrowed": narrowed_any,
        }
    finally:
        conn.close()
