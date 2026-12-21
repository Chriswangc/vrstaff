"""M03/M09：工作台聚合逐源失败隔离与视角过滤。"""

from __future__ import annotations


def _user(permissions: set[str] | None = None):
    from app.api.deps import UserContext

    return UserContext(
        id="u1",
        username="admin",
        team_id="team_default",
        roles=["admin"],
        permissions=permissions if permissions is not None else {"action:approve"},
    )


def test_workspace_aggregates_existing_sources_and_perspective(monkeypatch):
    from app.agent.tasks import repo
    from app.data import db
    from app.modules.workspace.service import build_workspace

    monkeypatch.setattr(
        db, "list_equipment", lambda **_k: [{"asset_no": "EQ-1"}, {"asset_no": "EQ-2"}]
    )
    monkeypatch.setattr(
        db,
        "get_device_state",
        lambda asset: {"state": "running" if asset == "EQ-1" else "fault"},
    )
    monkeypatch.setattr(db, "list_alarms", lambda **_k: [{"id": 1}])
    monkeypatch.setattr(
        db,
        "list_work_orders",
        lambda **_k: [{"id": 1, "closed_at": None}, {"id": 2, "closed_at": "2026-12-20"}],
    )
    monkeypatch.setattr(
        repo,
        "list_tasks",
        lambda **_k: [
            {"task_id": "t1", "title": "我的", "status": "EXECUTING", "created_by": "u1"},
            {"task_id": "t2", "title": "别人的", "status": "DONE", "created_by": "u2"},
        ],
    )
    monkeypatch.setattr(repo, "list_approvals", lambda **_k: [{"id": 7, "task_title": "待批"}])
    monkeypatch.setattr(repo, "count_approvals", lambda **_k: 3)
    from app.modules.analytics import service as analytics_service

    monkeypatch.setattr(
        analytics_service, "overview", lambda *_a, **_k: {"metrics": {"customers": 2}}
    )

    result = build_workspace(_user(), "self")

    assert result["perspective"] == "self"
    assert result["kpis"] == {
        "equipment_total": 2,
        "active_alarms": 1,
        "open_work_orders": 1,
        "active_tasks": 1,
        "pending_approvals": 3,
    }
    assert result["equipment"]["by_state"] == {"running": 1, "fault": 1}
    assert [row["task_id"] for row in result["tasks"]["recent"]] == ["t1"]
    assert all(source["status"] == "ok" for source in result["sources"].values())
    assert result["available_perspectives"] == ["all", "team", "self"]
    assert result["default_perspective"] == "all"
    assert result["priorities"][0]["id"] == "alarm:1"
    assert result["priorities"][0]["target_view"] == "ops-alarms"
    assert result["domains"]["equipment"]["primary_view"] == "devices"
    assert all(source["as_of"] for source in result["sources"].values())


def test_one_source_failure_does_not_turn_into_zero_or_break_other_panels(monkeypatch):
    from app.agent.tasks import repo
    from app.data import db
    from app.modules.workspace.service import build_workspace

    def boom(**_k):
        raise RuntimeError("equipment unavailable")

    monkeypatch.setattr(db, "list_equipment", boom)
    monkeypatch.setattr(
        repo,
        "list_tasks",
        lambda **_k: [
            {"task_id": "t1", "title": "仍在", "status": "EXECUTING", "created_by": "u1"}
        ],
    )
    monkeypatch.setattr(repo, "list_approvals", lambda **_k: [])
    monkeypatch.setattr(repo, "count_approvals", lambda **_k: 0)
    from app.modules.analytics import service as analytics_service

    monkeypatch.setattr(analytics_service, "overview", lambda *_a, **_k: {"metrics": {}})

    result = build_workspace(_user(), "all")

    assert result["sources"]["equipment"]["status"] == "error"
    assert "equipment unavailable" in result["sources"]["equipment"]["error"]
    assert result["sources"]["equipment"]["error_code"] == "source_unavailable"
    assert result["sources"]["equipment"]["as_of"]
    assert result["kpis"]["equipment_total"] is None
    assert result["kpis"]["active_tasks"] == 1
    assert result["sources"]["tasks"]["status"] == "ok"


def test_pagination_and_module_registry_are_live():
    from app.module_registry import module_routers
    from app.modules.common.pagination import Page

    page = Page(items=[1, 2], page=1, page_size=20, total=2, total_pages=1)
    assert page.items == [1, 2]
    assert any(getattr(router, "prefix", "") == "/api/workspace" for router in module_routers())
