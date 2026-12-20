"""M17：CRM 写入落 outbox；Neo4j 不可达保持 PENDING，恢复后重试成功且不重复节点语义由 MERGE 保证。"""

from __future__ import annotations

import uuid

from app.api.deps import UserContext


class _Result:
    def consume(self):
        return None


class _Session:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def run(self, cypher, **params):
        self.calls.append((cypher, params))
        return _Result()


class _Driver:
    def __init__(self):
        self.last = None

    def session(self):
        self.last = _Session()
        return self.last


def test_crm_write_enqueues_and_unavailable_neoc4j_keeps_pending_then_retry(monkeypatch):
    from app.modules.crm import service
    from app.modules.graph import sync
    from app.storage import dbx

    user = UserContext(id="u_graph", username="admin", roles=["admin"], permissions=set())
    monkeypatch.setattr(service, "_drain_graph", lambda: None)
    customer = service.create_record(
        "customers", user, {"name": f"图谱客户 {uuid.uuid4().hex[:8]}"}
    )
    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT status, attempts FROM crm.graph_outbox WHERE aggregate_type='customer' AND aggregate_id=? ORDER BY id DESC LIMIT 1",
            (customer["id"],),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None and row[0] == "PENDING"

    def unavailable():
        raise RuntimeError("neo4j down")

    monkeypatch.setattr(sync, "_driver", unavailable)
    failed = sync.drain_outbox(limit=200)
    assert failed["failed"] >= 1 and "neo4j down" in failed.get("unavailable", "")
    conn = dbx.connect()
    try:
        still = conn.execute(
            "SELECT status FROM crm.graph_outbox WHERE aggregate_id=? ORDER BY id DESC LIMIT 1",
            (customer["id"],),
        ).fetchone()
    finally:
        conn.close()
    assert still[0] == "PENDING"

    driver = _Driver()
    monkeypatch.setattr(sync, "_driver", lambda: driver)
    result = sync.drain_outbox(limit=200)
    assert result["processed"] >= 1
    assert any("MERGE (n:CrmCustomer" in cypher for cypher, _params in driver.last.calls)
    assert any(params.get("id") == customer["id"] for _cypher, params in driver.last.calls)
