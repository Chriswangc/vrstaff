"""M17：CRM 图谱查询与同步管理接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.modules.common.deps import UserContext, require_permission
from app.modules.graph import sync

router = APIRouter(prefix="/api", tags=["graph-sync"])


@router.get("/graph/crm")
def graph_crm(
    center: str = Query(..., pattern=r"^[a-z_]+:.+$"),
    depth: int = Query(default=1, ge=1, le=3),
    _user: UserContext = Depends(require_permission("graph:read")),
) -> dict:
    kind, center_id = center.split(":", 1)
    label = sync.LABELS.get(kind)
    if not label:
        return {"nodes": [], "edges": []}
    driver = sync._driver()
    with driver.session() as session:
        rows = session.run(
            f"MATCH (n:{label} {{id: $id, domain: 'crm'}}) "  # noqa: S608
            f"MATCH p=(n)-[*1..{int(depth)}]-(m) WHERE m.domain = 'crm' "
            "RETURN m.id AS id, labels(m) AS labels, m.name AS name",
            id=center_id,
        ).fetchall()
    return {
        "nodes": [
            {"id": row["id"], "labels": list(row["labels"]), "name": row["name"]} for row in rows
        ],
        "edges": [],
    }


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
