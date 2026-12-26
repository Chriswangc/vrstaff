"""
================================================================
测试: S5 · 运维工作台只读数据面（设备 / 机理 / 审计账本 / 复核事件）
================================================================
覆盖:
  · 权限：设备与机理走 equipment:read；审计走 audit:read（缺权限 403）；
  · GET /api/devices 返回种子设备 + 当前状态（state 缺省为 None，不冒充 idle）；
  · GET /api/devices/{asset_no} 返回台账/状态/测点时序/告警/工单/拓扑；未知 404；
  · GET /api/mechanism 返回阈值/公式/故障树；未配置 ⇒ configured:false；
  · GET /api/audit/actions 跨任务最近动作（按 id 倒序，可按状态/风险过滤）；
  · GET /api/audit/verifications 返回执行后复核事件。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
PACK_SRC = REPO_ROOT / "packs" / "equipment_ops"


def _build(perms=("equipment:read", "audit:read")):
    from app.api import deps
    from app.modules.ops import legacy_router as api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[deps.get_current_user] = lambda: deps.UserContext(
        id="u1", username="tester", permissions=set(perms)
    )
    return TestClient(app)


@pytest.fixture
def seeded():
    from scripts.seed_equipment_ops import seed_equipment_ops

    now = datetime.now(UTC).replace(second=0, microsecond=0)
    seed_equipment_ops(now=now, days=2)
    return now


def test_devices_require_equipment_read() -> None:
    http = _build(perms=("audit:read",))
    assert http.get("/api/devices").status_code == 403
    assert http.get("/api/mechanism").status_code == 403


def test_audit_requires_audit_read() -> None:
    http = _build(perms=("equipment:read",))
    assert http.get("/api/audit/actions").status_code == 403
    assert http.get("/api/audit/verifications").status_code == 403


def test_list_devices_includes_state_field(seeded) -> None:
    http = _build()
    resp = http.get("/api/devices")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == len(body["devices"]) > 0
    first = body["devices"][0]
    assert "asset_no" in first and "state" in first
    # state 是 None 或含 state 字段的映射 —— 不允许用 {} 冒充 idle
    if first["state"] is not None:
        assert "state" in first["state"]


def test_device_detail_has_series_alarms_orders_topology(seeded) -> None:
    http = _build()
    devices = http.get("/api/devices").json()["devices"]
    asset_no = devices[0]["asset_no"]
    resp = http.get(f"/api/devices/{asset_no}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["equipment"]["asset_no"] == asset_no
    assert isinstance(body["equipment"]["measurement_points"], list)
    assert isinstance(body["series"], dict)
    assert isinstance(body["alarms"], list)
    assert isinstance(body["work_orders"], list)
    assert isinstance(body["inspections"], list)
    assert "parent" in body["topology"] and "children" in body["topology"]
    # 测点时序长度与测点一一对应，且时间已序列化
    for point in body["equipment"]["measurement_points"]:
        rows = body["series"].get(point["point_code"])
        assert rows is not None
        if rows:
            assert isinstance(rows[0]["ts"], str)


def test_unknown_device_returns_404() -> None:
    http = _build()
    assert http.get("/api/devices/EQ-NOPE").status_code == 404


def test_device_detail_does_not_swallow_read_query_errors(seeded, monkeypatch) -> None:
    """H6: 数据层参数非法（ReadQueryError）必须 422，不得吞成空列表/空时序。"""
    from app.data import db

    http = _build()
    asset_no = http.get("/api/devices").json()["devices"][0]["asset_no"]

    def _boom(*args, **kwargs):
        raise db.ReadQueryError("bad query params")

    with monkeypatch.context() as m:
        m.setattr(db, "query_readings_batch", _boom)
        resp = http.get(f"/api/devices/{asset_no}")
        assert resp.status_code == 422, "query_readings_batch 的 ReadQueryError 被吞了"

    with monkeypatch.context() as m:
        m.setattr(db, "list_child_equipment", _boom)
        resp = http.get(f"/api/devices/{asset_no}")
        assert resp.status_code == 422, "list_child_equipment 的 ReadQueryError 被吞了"


def test_mechanism_returns_rules_and_fault_trees(monkeypatch) -> None:
    monkeypatch.setenv("VRSTAFF_DOMAIN_PACK", str(PACK_SRC))
    from app.packs.runtime import reset_active_pack

    reset_active_pack()
    try:
        http = _build()
        resp = http.get("/api/mechanism")
        assert resp.status_code == 200
        body = resp.json()
        assert body["configured"] is True
        assert body["path"]
        ids = {m["id"] for m in body["mechanisms"]}
        assert "temp_high" in ids
        assert any(m.get("kind") == "formula" for m in body["mechanisms"])
        assert isinstance(body["fault_trees"], list)
    finally:
        reset_active_pack()


def test_mechanism_unconfigured_is_explicit(monkeypatch, tmp_path: Path) -> None:
    # 造一个没有 knowledge.mechanism 的最小包（只验证 configured:false 的分支）
    pack = tmp_path / "minimal_pack"
    pack.mkdir()
    (pack / "pack.yaml").write_text(
        "id: minimal_pack\nname: 最小包\ndescription: 无机理配置\n", encoding="utf-8"
    )
    monkeypatch.setenv("VRSTAFF_DOMAIN_PACK", str(pack))
    from app.packs.runtime import reset_active_pack

    reset_active_pack()
    try:
        http = _build()
        resp = http.get("/api/mechanism")
        assert resp.status_code == 200
        body = resp.json()
        assert body["configured"] is False
        assert body["mechanisms"] == [] and body["fault_trees"] == []
    finally:
        reset_active_pack()


def test_audit_actions_lists_recent_across_tasks() -> None:
    from app.agent.tasks import repo

    task_a = repo.create_task(
        title="A",
        goal="",
        acceptance_criteria="",
        employee_id="ops_lead",
        source="manual",
        created_by="tester",
    )
    task_b = repo.create_task(
        title="B",
        goal="",
        acceptance_criteria="",
        employee_id="ops_lead",
        source="manual",
        created_by="tester",
    )
    repo.insert_action(
        task_id=task_a,
        tool_name="mcp_work_order_ops_create_work_order",
        idempotency_key="k-a",
        risk_level="EXTERNAL",
        status="PENDING_APPROVAL",
    )
    repo.insert_action(
        task_id=task_b,
        tool_name="equipment_data_list_equipment",
        idempotency_key="k-b",
        risk_level="READ",
    )
    http = _build()
    resp = http.get("/api/audit/actions?limit=10")
    assert resp.status_code == 200
    body = resp.json()
    assert [a["task_id"] for a in body["actions"]][:2] == [task_b, task_a]
    filtered = http.get("/api/audit/actions?status=PENDING_APPROVAL").json()
    assert len(filtered["actions"]) == 1
    assert filtered["actions"][0]["risk_level"] == "EXTERNAL"
    assert filtered["actions"][0]["executed_at"] is None


def test_audit_verifications_lists_events() -> None:
    from app.agent.validation.post_check import record_verification_event

    record_verification_event(
        task_id="t-v",
        action_id="1",
        expected={"equipment.state": "maintenance"},
        actual={"equipment.state": "maintenance"},
        verdict="ok",
    )
    http = _build()
    resp = http.get("/api/audit/verifications?limit=5")
    assert resp.status_code == 200
    rows = resp.json()["verifications"]
    assert rows and rows[0]["verdict"] == "ok"
