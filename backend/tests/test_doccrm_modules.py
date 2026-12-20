"""M06/M07/M11：范围、审计、CRM 状态机、公海与去重。"""

from __future__ import annotations

import uuid

import pytest


def _admin():
    from app.api.deps import UserContext

    return UserContext(
        id="u_crm_admin",
        username="admin",
        team_id="team_default",
        roles=["admin"],
        permissions=set(),
    )


def _editor():
    from app.api.deps import UserContext

    return UserContext(
        id="u_crm_editor",
        username="editor",
        team_id="team_default",
        roles=["editor"],
        permissions=set(),
    )


def test_scope_union_admin_and_sql_filter():
    from app.modules.rbac.data_scope import apply_scope, resolve_scopes

    assert resolve_scopes(_admin(), "crm.customer", "read") == {"ALL"}
    assert resolve_scopes(_editor(), "crm.customer", "read") == {"TEAM"}
    sql, params = apply_scope("x", {"SELF", "TEAM"}, _editor())
    assert "x.owner_user_id = ?" in sql and "x.team_id = ?" in sql
    assert params == ["u_crm_editor", "team_default"]


def test_crm_duplicate_lead_transition_pool_and_audit():
    from app.modules.common.errors import ApiError
    from app.modules.crm import service
    from app.storage import dbx

    suffix = uuid.uuid4().hex[:10]
    name = f"测试客户 {suffix}"
    customer = service.create_record("customers", _admin(), {"name": name, "phone": "13800001111"})
    assert customer["normalized_name"] == f"测试客户{suffix}"
    with pytest.raises(ApiError) as duplicate:
        service.create_record("customers", _admin(), {"name": f" 测试客户-{suffix} "})
    assert duplicate.value.status_code == 409

    released = service.release_to_pool("customers", _admin(), customer["id"], "暂不跟进")
    assert released["is_public_pool"] is True and released["owner_user_id"] is None
    pooled = service.list_records("customers", _admin(), page=1, page_size=50, include_pool=True)
    assert any(item["id"] == customer["id"] for item in pooled.items)
    normal = service.list_records("customers", _admin(), page=1, page_size=100)
    assert all(item["id"] != customer["id"] for item in normal.items)
    claimed = service.claim_from_pool("customers", _editor(), customer["id"])
    assert claimed["owner_user_id"] == "u_crm_editor" and claimed["is_public_pool"] is False

    lead = service.create_record(
        "leads", _admin(), {"name": f"线索 {suffix}", "company": f"公司 {suffix}"}
    )
    with pytest.raises(ApiError) as illegal:
        service.transition_lead(_admin(), lead["id"], "QUALIFIED")
    assert illegal.value.status_code == 422
    service.transition_lead(_admin(), lead["id"], "ASSIGNED")
    service.transition_lead(_admin(), lead["id"], "FOLLOWING")
    qualified = service.transition_lead(_admin(), lead["id"], "QUALIFIED")
    converted = service.convert_lead(_admin(), qualified["id"])
    assert converted["customer"]["id"] and converted["opportunity"]["stage"] == "QUALIFICATION"

    conn = dbx.connect()
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM operation_logs WHERE resource_id = ? AND result = 'SUCCESS'",
            (customer["id"],),
        ).fetchone()[0]
    finally:
        conn.close()
    assert int(count) >= 2
