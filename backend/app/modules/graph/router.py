"""M17：CRM 图谱查询与同步管理接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.modules.common.deps import UserContext, require_permission
from app.modules.graph import sync
from app.modules.rbac.data_scope import apply_scope, resolve_scopes
from app.storage import dbx

router = APIRouter(prefix="/api", tags=["graph-sync"])

#: 节点 kind → (表, 数据范围资源)。⭐ 2026-12-21 评审修复: 图谱读取也要守数据范围。
KIND_TABLES = {
    "customer": ("crm.customers", "crm.customer"),
    "contact": ("crm.contacts", "crm.contact"),
    "lead": ("crm.leads", "crm.lead"),
    "opportunity": ("crm.opportunities", "crm.opportunity"),
    "quote": ("crm.quotes", "crm.quote"),
    "contract": ("crm.contracts", "crm.contract"),
    "payment": ("crm.payments", "crm.payment"),
    "ticket": ("crm.service_tickets", "ops.ticket"),
    "delivery": ("crm.deliveries", "ops.delivery"),
    "success_plan": ("crm.success_plans", "ops.success"),
    "task": ("crm.tasks", "crm.task"),
    "activity": ("crm.activities", "crm.activity"),
}


def _visible_ids(user: UserContext) -> set[str]:
    """按 §6.7 先在 SQL 算出用户可见的节点 id 集合, 再作 Cypher 参数。

    可见集 = 各资源表里落在用户数据范围 (含公海) 的有效行 id 的并集。
    """
    conn = dbx.connect()
    try:
        visible: set[str] = set()
        for table, resource in KIND_TABLES.values():
            scopes = resolve_scopes(user, resource, "read")
            scope_sql, params = apply_scope("x", scopes, user)
            soft = "" if table == "crm.payments" else " AND x.deleted_at IS NULL"
            pool = (
                " OR COALESCE(x.is_public_pool, FALSE) = TRUE"
                if resource in {"crm.customer", "crm.lead", "crm.opportunity"}
                else ""
            )
            rows = conn.execute(
                f"SELECT x.id FROM {table} x WHERE (({scope_sql}){pool}){soft}",  # noqa: S608
                params,
            ).fetchall()
            visible.update(str(row[0]) for row in rows)
        return visible
    finally:
        conn.close()


@router.get("/graph/crm")
def graph_crm(
    center: str = Query(..., pattern=r"^[a-z_]+:.+$"),
    depth: int = Query(default=1, ge=1, le=3),
    user: UserContext = Depends(require_permission("graph:read")),
) -> dict:
    kind, center_id = center.split(":", 1)
    label = sync.LABELS.get(kind)
    if not label:
        return {"nodes": [], "edges": []}
    visible = _visible_ids(user)
    if center_id not in visible:
        # ⭐ 2026-12-21 评审修复: 越权/不存在的中心节点返回空图, 不泄漏邻居。
        return {"nodes": [], "edges": []}
    driver = sync._driver()
    with driver.session() as session:
        rows = session.run(
            f"MATCH (n:{label} {{id: $id, domain: 'crm'}}) "  # noqa: S608
            f"MATCH p=(n)-[*1..{int(depth)}]-(m) WHERE m.domain = 'crm' AND m.id IN $visible "
            "RETURN m.id AS id, labels(m) AS labels, m.name AS name",
            id=center_id,
            visible=sorted(visible),
        ).data()
    nodes = [{"id": row["id"], "labels": list(row["labels"]), "name": row["name"]} for row in rows]
    if not any(node["id"] == center_id for node in nodes):
        nodes.insert(0, {"id": center_id, "labels": [label], "name": center_id})
    return {"nodes": nodes, "edges": []}


@router.get("/admin/graph/status")
def graph_status(_user: UserContext = Depends(require_permission("graph:manage"))) -> dict:
    return sync.status()


@router.post("/admin/graph/retry")
def graph_retry(_user: UserContext = Depends(require_permission("graph:manage"))) -> dict:
    return sync.drain_outbox(limit=200)


@router.post("/admin/graph/rebuild")
def graph_rebuild(_user: UserContext = Depends(require_permission("graph:manage"))) -> dict:
    return sync.rebuild()


@router.post("/admin/graph/reconcile")
def graph_reconcile(_user: UserContext = Depends(require_permission("graph:manage"))) -> dict:
    return sync.reconcile()
