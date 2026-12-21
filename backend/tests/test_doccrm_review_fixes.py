"""评审修复轮（2026-12-21）的回归：数据范围、状态机、公海、去重、审批撤回、财务越权与认证细节。

每条用例都对应审查发现的一个缺陷（见 specs/doccrm-alignment-refactor-spec.md §13.2 轮次 22）。
"""

from __future__ import annotations

import uuid

import pytest
from app.api.deps import UserContext


def _user(
    uid: str | None = None,
    roles: list[str] | None = None,
    perms: set[str] | None = None,
    team: str = "team_default",
):
    uid = uid or f"u_review_{uuid.uuid4().hex[:8]}"
    return UserContext(
        id=uid, username=uid, team_id=team, roles=roles or ["admin"], permissions=perms or set()
    )


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


# ---------------------------------------------------------------------------
# 1. singular 拼写：opportunities / activities 的权限码必须与 rbac 目录一致
# ---------------------------------------------------------------------------


def test_crm_singular_mapping_matches_seeded_permission_catalog():
    from app.modules.crm import service
    from app.modules.crm.router import RESOURCE_SINGULARS
    from app.rbac import _SYSTEM_ROLE_PERMS

    assert RESOURCE_SINGULARS == {
        "customers": "customer",
        "leads": "lead",
        "contacts": "contact",
        "opportunities": "opportunity",
        "activities": "activity",
        "tasks": "task",
    }
    for resource, singular in RESOURCE_SINGULARS.items():
        assert service._resource_name(resource) == singular
        for action in ("read", "create", "update", "delete"):
            code = f"crm:{singular}:{action}"
            assert code in _SYSTEM_ROLE_PERMS["admin"], f"admin 必须持有 {code}"
            assert code in _SYSTEM_ROLE_PERMS["editor"], f"editor 必须持有 {code}"


def test_duplicates_route_accepts_either_pool_permission():
    from app.modules.crm.router import _require_pool_read
    from fastapi import HTTPException

    ok = _user(perms={"crm:lead:pool:read"})
    assert _require_pool_read(ok) is ok
    with pytest.raises(HTTPException) as denied:
        _require_pool_read(_user(perms={"crm:lead:read"}))
    assert denied.value.status_code == 403


# ---------------------------------------------------------------------------
# 2. 状态机不可被 PATCH / 初始值绕过
# ---------------------------------------------------------------------------


def test_lead_patch_cannot_bypass_state_machine_and_create_starts_new():
    from app.modules.common.errors import ApiError
    from app.modules.crm import service

    admin = _user()
    lead = service.create_record("leads", admin, {"name": f"状态机线索 {_suffix()}"})
    with pytest.raises(ApiError) as illegal:
        service.update_record("leads", admin, lead["id"], {"status": "QUALIFIED"})
    assert illegal.value.status_code == 422

    with pytest.raises(ApiError) as bad_create:
        service.create_record(
            "leads", admin, {"name": f"初始值线索 {_suffix()}", "status": "QUALIFIED"}
        )
    assert bad_create.value.status_code == 422

    moved = service.update_record("leads", admin, lead["id"], {"status": "ASSIGNED"})
    assert moved["status"] == "ASSIGNED"


def test_opportunity_patch_cannot_jump_stage():
    from app.modules.common.errors import ApiError
    from app.modules.crm import service

    admin = _user()
    opp = service.create_record(
        "opportunities", admin, {"name": f"阶段商机 {_suffix()}", "amount": 100}
    )
    with pytest.raises(ApiError) as illegal:
        service.update_record("opportunities", admin, opp["id"], {"stage": "WON"})
    assert illegal.value.status_code == 422
    with pytest.raises(ApiError) as bad_create:
        service.create_record(
            "opportunities", admin, {"name": f"初始商机 {_suffix()}", "stage": "WON"}
        )
    assert bad_create.value.status_code == 422


# ---------------------------------------------------------------------------
# 3. leads.normalized_name：去重与重复检查
# ---------------------------------------------------------------------------


def test_lead_normalized_name_backfilled_and_duplicate_conflict():
    from app.modules.common.errors import ApiError
    from app.modules.crm import service

    admin = _user()
    name = f"重名线索 {_suffix()}"
    first = service.create_record("leads", admin, {"name": name})
    assert first["normalized_name"] == service.normalize_name(name)
    with pytest.raises(ApiError) as duplicate:
        service.create_record("leads", admin, {"name": f" {name} "})
    assert duplicate.value.status_code == 409

    groups = service.list_duplicates(admin)["groups"]
    # customers 有唯一索引所以不会成组; leads 同样有唯一索引 —— 查询必须能跑通不报列不存在
    assert isinstance(groups, list)


# ---------------------------------------------------------------------------
# 4. 线索转化回写 converted_* 且不暴露为可改字段
# ---------------------------------------------------------------------------


def test_convert_lead_writes_back_conversion_ids():
    from app.modules.crm import service
    from app.modules.crm.repository import MUTABLE_FIELDS

    assert "converted_customer_id" not in MUTABLE_FIELDS["leads"]
    admin = _user()
    lead = service.create_record(
        "leads", admin, {"name": f"转化线索 {_suffix()}", "company": f"转化公司 {_suffix()}"}
    )
    service.update_record("leads", admin, lead["id"], {"status": "ASSIGNED"})
    service.update_record("leads", admin, lead["id"], {"status": "FOLLOWING"})
    service.update_record("leads", admin, lead["id"], {"status": "QUALIFIED"})
    converted = service.convert_lead(admin, lead["id"])
    assert converted["lead"]["converted_customer_id"] == converted["customer"]["id"]
    assert converted["lead"]["converted_opportunity_id"] == converted["opportunity"]["id"]
    # PATCH 也不能改写转化字段（不在 MUTABLE 白名单里）
    patched = service.update_record(
        "leads", admin, lead["id"], {"converted_customer_id": "fake", "company": "改公司"}
    )
    assert patched["converted_customer_id"] == converted["customer"]["id"]


# ---------------------------------------------------------------------------
# 5. 公海豁免三档范围 + 系统角色数据范围配置生效
# ---------------------------------------------------------------------------


def test_public_pool_is_visible_to_team_scope_users():
    from app.modules.crm import service

    admin = _user(team="team_pool_admin")
    customer = service.create_record("customers", admin, {"name": f"公海客户 {_suffix()}"})
    service.release_to_pool("customers", admin, customer["id"], "暂不跟进")
    elsewhere = _user(roles=["editor"], team="team_pool_other")
    pooled = service.list_records("customers", elsewhere, page=1, page_size=100, include_pool=True)
    assert any(item["id"] == customer["id"] for item in pooled.items)
    normal = service.list_records("customers", elsewhere, page=1, page_size=100)
    assert all(item["id"] != customer["id"] for item in normal.items)


def test_system_role_data_scope_row_takes_effect_and_is_cleaned_up():
    from app.modules.rbac.data_scope import resolve_scopes
    from app.storage import dbx

    editor = _user(roles=["editor"], team="team_scope_probe")
    conn = dbx.connect()
    try:
        conn.execute("DELETE FROM role_data_scopes WHERE role_id = 'role_editor'")
        conn.commit()
        assert resolve_scopes(editor, "crm.lead", "read") == {"TEAM"}  # 无配置时回落默认
        conn.execute(
            "INSERT INTO role_data_scopes (role_id, resource, action, scope_type) VALUES ('role_editor', 'crm.lead', 'read', 'SELF')"
        )
        conn.commit()
        assert resolve_scopes(editor, "crm.lead", "read") == {"SELF"}
    finally:
        conn.execute("DELETE FROM role_data_scopes WHERE role_id = 'role_editor'")
        conn.commit()
        conn.close()


# ---------------------------------------------------------------------------
# 6. 财务数据范围：写操作 403、SELF 不放宽成 TEAM
# ---------------------------------------------------------------------------


def test_finance_write_operations_enforce_scope():
    from app.modules.common.errors import ApiError
    from app.modules.finance import service as finance

    owner = _user(roles=["editor"], team=f"team_fin_a_{_suffix()}")
    other = _user(roles=["editor"], team=f"team_fin_b_{_suffix()}")
    quote = finance.create_record("quotes", owner, {"title": f"范围报价 {_suffix()}", "amount": 10})
    with pytest.raises(ApiError) as read_denied:
        finance.get_record("quotes", other, quote["id"])
    assert read_denied.value.status_code == 403
    with pytest.raises(ApiError) as patch_denied:
        finance.update_record("quotes", other, quote["id"], {"title": "越权改"})
    assert patch_denied.value.status_code == 403
    with pytest.raises(ApiError) as delete_denied:
        finance.delete_record("quotes", other, quote["id"])
    assert delete_denied.value.status_code == 403
    with pytest.raises(ApiError) as submit_denied:
        finance.submit_record("quotes", other, quote["id"])
    assert submit_denied.value.status_code == 403


def test_finance_get_record_honors_self_scope_within_same_team():
    from app.modules.common.errors import ApiError
    from app.modules.finance import service as finance

    team = f"team_fin_self_{_suffix()}"
    owner = _user(roles=["editor"], team=team)
    quote = finance.create_record("quotes", owner, {"title": f"同队报价 {_suffix()}", "amount": 10})
    # 自定义角色无配置行 ⇒ 回落 SELF（不是 TEAM）：同队他人也不可见
    self_only = _user(roles=[f"role_custom_{_suffix()}"], team=team)
    with pytest.raises(ApiError) as denied:
        finance.get_record("quotes", self_only, quote["id"])
    assert denied.value.status_code == 403


# ---------------------------------------------------------------------------
# 7. 审批撤回：还原草稿 + 状态守卫；被拒记录可修订后重新提交
# ---------------------------------------------------------------------------


def test_withdraw_restores_draft_and_rejected_can_resubmit():
    from app.modules.approvals import service as approvals
    from app.modules.finance import service as finance

    applicant = _user()
    approver = _user(perms={"approval:quote:decide", "action:approve"})
    quote = finance.create_record(
        "quotes", applicant, {"title": f"撤回报价 {_suffix()}", "amount": 20}
    )
    submitted = finance.submit_record("quotes", applicant, quote["id"])
    assert finance.get_record("quotes", applicant, quote["id"])["status"] == "pending"
    approvals.withdraw(applicant, submitted["approval_id"])
    assert finance.get_record("quotes", applicant, quote["id"])["status"] == "draft"

    # 再次提交 → 拒绝 → 修订回到草稿 → 可重新提交
    resubmitted = finance.submit_record("quotes", applicant, quote["id"])
    approvals.decide(approver, resubmitted["approval_id"], approve=False, note="不行")
    assert finance.get_record("quotes", applicant, quote["id"])["status"] == "rejected"
    edited = finance.update_record("quotes", applicant, quote["id"], {"title": "修订后标题"})
    assert edited["status"] == "draft"
    again = finance.submit_record("quotes", applicant, quote["id"])
    assert again["status"] == "pending"


def test_withdraw_after_decision_is_rejected():
    from app.modules.approvals import service as approvals
    from app.modules.common.errors import ApiError
    from app.modules.finance import service as finance

    applicant = _user()
    approver = _user(perms={"approval:quote:decide"})
    quote = finance.create_record(
        "quotes", applicant, {"title": f"已决报价 {_suffix()}", "amount": 5}
    )
    submitted = finance.submit_record("quotes", applicant, quote["id"])
    approvals.decide(approver, submitted["approval_id"], approve=True)
    with pytest.raises(ApiError) as late:
        approvals.withdraw(applicant, submitted["approval_id"])
    assert late.value.status_code == 422
    # 已通过的报价状态不能被撤回覆盖
    assert finance.get_record("quotes", applicant, quote["id"])["status"] == "approved"


# ---------------------------------------------------------------------------
# 8. 图谱：软删行不算「该同步的行」
# ---------------------------------------------------------------------------


def test_graph_soft_delete_is_excluded_from_sync():
    from app.modules.crm import service
    from app.modules.graph import sync
    from app.storage import dbx

    admin = _user()
    customer = service.create_record("customers", admin, {"name": f"软删客户 {_suffix()}"})
    service.delete_record("customers", admin, customer["id"])
    conn = dbx.connect()
    try:
        assert sync._pg_row(conn, "customer", customer["id"]) is None
    finally:
        conn.close()
    assert sync._alive_where("crm.customers") == " WHERE deleted_at IS NULL"
    assert sync._alive_where("crm.payments") == ""


# ---------------------------------------------------------------------------
# 9. 经营看板视角收窄判断不再反向
# ---------------------------------------------------------------------------


def test_overview_perspective_narrowed_semantics():
    from app.modules.analytics.service import _effective_scopes

    admin = _user()
    assert _effective_scopes(admin, "crm.customer", "self") == ({"SELF"}, False)
    assert _effective_scopes(admin, "crm.customer", "all") == ({"ALL"}, False)
    editor = _user(roles=["editor"])
    assert _effective_scopes(editor, "crm.customer", "self") == ({"SELF"}, False)
    assert _effective_scopes(editor, "crm.customer", "all") == ({"TEAM"}, True)


# ---------------------------------------------------------------------------
# 10. bcrypt 透明重哈希不清 must_change_password
# ---------------------------------------------------------------------------


def test_bcrypt_rehash_keeps_must_change_password_flag():
    from datetime import UTC, datetime

    from app.auth import user_repo
    from app.storage import dbx

    uid = f"u_pw_{_suffix()}"
    now = datetime.now(UTC)
    conn = dbx.connect()
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, status, team_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, uid, "$argon2id$placeholder", True, "active", "team_default", now, now),
        )
        conn.commit()
        user_repo.update_password_hash(uid, "$argon2id$upgraded", clear_must_change=False)
        row = conn.execute("SELECT must_change_password FROM users WHERE id = ?", (uid,)).fetchone()
        assert bool(row[0]) is True
        user_repo.update_password_hash(uid, "$argon2id$changed")
        row = conn.execute("SELECT must_change_password FROM users WHERE id = ?", (uid,)).fetchone()
        assert bool(row[0]) is False
    finally:
        conn.execute("DELETE FROM users WHERE id = ?", (uid,))
        conn.commit()
        conn.close()
