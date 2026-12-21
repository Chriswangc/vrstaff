"""M17：事务性 outbox 与 Neo4j domain='crm' 同步。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.storage import dbx

LABELS = {
    "customer": "CrmCustomer",
    "contact": "CrmContact",
    "lead": "CrmLead",
    "opportunity": "CrmOpportunity",
    "quote": "CrmQuote",
    "contract": "CrmContract",
    "payment": "CrmPayment",
    "ticket": "CrmTicket",
    "delivery": "CrmDelivery",
    "success_plan": "CrmSuccessPlan",
    "task": "CrmTask",
    "activity": "CrmActivity",
}
TABLES = {
    "customer": "crm.customers",
    "contact": "crm.contacts",
    "lead": "crm.leads",
    "opportunity": "crm.opportunities",
    "quote": "crm.quotes",
    "contract": "crm.contracts",
    "payment": "crm.payments",
    "ticket": "crm.service_tickets",
    "delivery": "crm.deliveries",
    "success_plan": "crm.success_plans",
    "task": "crm.tasks",
    "activity": "crm.activities",
}


def enqueue_graph_event(conn, aggregate_type: str, aggregate_id: str, op: str = "upsert") -> None:
    if aggregate_type not in LABELS:
        return
    conn.execute(
        "INSERT INTO crm.graph_outbox (aggregate_type, aggregate_id, op, status, attempts, created_at) "
        "VALUES (?, ?, ?, 'PENDING', 0, ?)",
        (aggregate_type, aggregate_id, op, datetime.now(UTC)),
    )


def _display_name(row: dict[str, Any]) -> str:
    return str(row.get("name") or row.get("title") or row.get("ticket_no") or row.get("id"))


def _pg_row(conn, aggregate_type: str, aggregate_id: str) -> dict[str, Any] | None:
    table = TABLES[aggregate_type]
    soft = "" if table == "crm.payments" else " AND deleted_at IS NULL"
    row = conn.execute(
        f"SELECT * FROM {table} WHERE id = ?{soft}",
        (aggregate_id,),  # noqa: S608
    ).fetchone()
    if row is None:
        return None
    # dbx.Row 支持按列名取；转换成 dict。
    try:
        return dict(row)
    except Exception:  # noqa: BLE001
        return {"id": aggregate_id}


def _alive_where(table: str) -> str:
    """⭐ 2026-12-21 评审修复: 软删行不算「图谱里该有的行」。
    重建/对账不过滤 deleted_at 会把已软删记录重新灌回图谱并让对账恒不一致。"""
    return "" if table == "crm.payments" else " WHERE deleted_at IS NULL"


def _driver():
    from app.knowledge.kg.queries import get_neo4j_driver

    return get_neo4j_driver()


def drain_outbox(limit: int = 200) -> dict[str, Any]:
    conn = dbx.connect()
    processed = failed = 0
    try:
        events = conn.execute(
            "SELECT id, aggregate_type, aggregate_id, op FROM crm.graph_outbox "
            "WHERE status = 'PENDING' ORDER BY id LIMIT ?",
            (limit,),
        ).fetchall()
        driver = _driver()
        with driver.session() as session:
            for event_id, aggregate_type, aggregate_id, op in events:
                try:
                    label = LABELS[aggregate_type]
                    if op == "delete":
                        session.run(
                            f"MATCH (n:{label} {{id: $id, domain: 'crm'}}) DETACH DELETE n",  # noqa: S608
                            id=aggregate_id,
                        ).consume()
                    else:
                        row = _pg_row(conn, aggregate_type, aggregate_id)
                        if row is None:
                            session.run(
                                f"MATCH (n:{label} {{id: $id, domain: 'crm'}}) DETACH DELETE n",  # noqa: S608
                                id=aggregate_id,
                            ).consume()
                        else:
                            session.run(
                                f"MERGE (n:{label} {{id: $id, domain: 'crm'}}) "  # noqa: S608
                                "SET n.name = $name, n.updated_at = datetime()",
                                id=aggregate_id,
                                name=_display_name(row),
                            ).consume()
                    conn.execute(
                        "UPDATE crm.graph_outbox SET status = 'PROCESSED', processed_at = ?, attempts = attempts + 1 WHERE id = ?",
                        (datetime.now(UTC), event_id),
                    )
                    processed += 1
                except Exception as exc:  # noqa: BLE001
                    conn.execute(
                        "UPDATE crm.graph_outbox SET attempts = attempts + 1, last_error = ? WHERE id = ?",
                        (f"{type(exc).__name__}: {exc}", event_id),
                    )
                    failed += 1
                    break
            conn.commit()
        return {"processed": processed, "failed": failed}
    except Exception as exc:  # noqa: BLE001 - Neo4j 不可达时 outbox 保持 PENDING
        conn.rollback()
        return {"processed": processed, "failed": failed or 1, "unavailable": str(exc)}
    finally:
        conn.close()


def status() -> dict[str, Any]:
    conn = dbx.connect()
    try:
        counts = conn.execute(
            "SELECT status, COUNT(*) FROM crm.graph_outbox GROUP BY status"
        ).fetchall()
        recent = conn.execute(
            "SELECT id, aggregate_type, aggregate_id, op, status, attempts, last_error, created_at "
            "FROM crm.graph_outbox ORDER BY id DESC LIMIT 50"
        ).fetchall()
        return {
            "counts": {str(row[0]): int(row[1]) for row in counts},
            "items": [
                {
                    "id": r[0],
                    "aggregate_type": r[1],
                    "aggregate_id": r[2],
                    "op": r[3],
                    "status": r[4],
                    "attempts": r[5],
                    "last_error": r[6],
                    "created_at": r[7],
                }
                for r in recent
            ],
        }
    finally:
        conn.close()


def rebuild() -> dict[str, Any]:
    conn = dbx.connect()
    synced = 0
    try:
        driver = _driver()
        with driver.session() as session:
            session.run("MATCH (n {domain: 'crm'}) DETACH DELETE n").consume()
            for aggregate_type, table in TABLES.items():
                rows = conn.execute(f"SELECT * FROM {table}{_alive_where(table)}").fetchall()  # noqa: S608
                label = LABELS[aggregate_type]
                for raw in rows:
                    row = dict(raw)
                    session.run(
                        f"MERGE (n:{label} {{id: $id, domain: 'crm'}}) SET n.name = $name",  # noqa: S608
                        id=row.get("id"),
                        name=_display_name(row),
                    ).consume()
                    synced += 1
        return {"synced": synced}
    finally:
        conn.close()


def reconcile() -> dict[str, Any]:
    conn = dbx.connect()
    try:
        pg: dict[str, int] = {}
        for kind, table in TABLES.items():
            count_row = conn.execute(
                f"SELECT COUNT(*) FROM {table}{_alive_where(table)}"  # noqa: S608
            ).fetchone()
            assert count_row is not None
            pg[kind] = int(count_row[0])
        driver = _driver()
        neo: dict[str, int] = {}
        with driver.session() as session:
            for kind, label in LABELS.items():
                value = session.run(
                    f"MATCH (n:{label} {{domain: 'crm'}}) RETURN count(n) AS c"  # noqa: S608
                ).single()
                neo[kind] = int(value["c"] if value else 0)
        return {"postgres": pg, "neo4j": neo, "consistent": pg == neo}
    finally:
        conn.close()
