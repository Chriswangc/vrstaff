"""M12/M13/M14/M16：通知、业务审批、财务联动与客户运营。"""

from __future__ import annotations

import uuid
from datetime import UTC

import pytest
from app.api.deps import UserContext


def _u(uid: str = "u_admin", roles: list[str] | None = None, perms: set[str] | None = None):
    return UserContext(
        id=uid,
        username=uid,
        team_id="team_default",
        roles=roles or ["admin"],
        permissions=perms or set(),
    )


def test_notifications_are_user_scoped_and_readable():
    from app.modules.notifications import service

    uid = f"notify_{uuid.uuid4().hex[:8]}"
    msg = service.notify(uid, type="approval", title="待审批", body="请处理")
    assert service.unread_count(uid) == 1
    assert service.list_messages(uid, unread_only=True)[0]["id"] == msg["id"]
    service.mark_read(uid, msg["id"])
    assert service.unread_count(uid) == 0
    assert service.unread_count(uid + "_other") == 0


def test_due_crm_task_creates_notification_once():
    from datetime import datetime, timedelta

    from app.modules.crm import service as crm
    from app.modules.notifications import service

    user_id = f"due_{uuid.uuid4().hex[:8]}"
    user = _u(user_id)
    task = crm.create_record(
        "tasks",
        user,
        {
            "title": "到期回访",
            "due_at": datetime.now(UTC) - timedelta(minutes=1),
        },
    )
    first = service.sweep_due_task_notifications()
    second = service.sweep_due_task_notifications()
    messages = [m for m in service.list_messages(user_id) if m["type"] == "crm_task_due"]
    assert first >= 1 and second == 0
    assert len(messages) == 1 and task["id"] in messages[0]["body"]


def test_quote_submit_approval_payment_gate_and_void_keeps_record():
    from app.modules.approvals import service as approvals
    from app.modules.common.errors import ApiError
    from app.modules.finance import service as finance

    applicant = _u("applicant_probe")
    approver = _u(
        "approver_probe",
        perms={"approval:quote:decide", "approval:contract:decide", "action:approve"},
    )
    quote = finance.create_record(
        "quotes", applicant, {"title": f"报价 {uuid.uuid4().hex[:6]}", "amount": 100.5}
    )
    submitted = finance.submit_record("quotes", applicant, quote["id"])
    approval = approvals.detail(approver, submitted["approval_id"])
    assert approval["status"] == "pending"
    with pytest.raises(ApiError) as self_decide:
        approvals.decide(
            _u("applicant_probe", perms=approver.permissions), approval["id"], approve=True
        )
    assert self_decide.value.status_code == 403
    decided = approvals.decide(approver, approval["id"], approve=True, note="同意")
    assert decided["status"] == "approved"
    assert finance.get_record("quotes", applicant, quote["id"])["status"] == "approved"

    contract = finance.create_record("contracts", applicant, {"title": "测试合同", "amount": 100.5})
    with pytest.raises(ApiError) as gate:
        finance.create_record("payments", applicant, {"contract_id": contract["id"], "amount": 10})
    assert gate.value.status_code == 422
    finance.submit_record("contracts", applicant, contract["id"])
    # 直接通过审批以验证回款门槛之后的账本语义
    from app.modules.approvals import service as approval_service

    rows = approval_service.list_business(approver, "inbox")["items"]
    target = next(row for row in rows if row["subject_id"] == contract["id"])
    approval_service.decide(approver, target["id"], approve=True)
    payment = finance.create_record(
        "payments", applicant, {"contract_id": contract["id"], "amount": 10, "note": "首款"}
    )
    voided = finance.delete_record("payments", applicant, payment["id"])
    assert voided["status"] == "voided" and voided["id"] == payment["id"]


def test_customer_ops_create_and_list():
    from app.modules.customer_ops import service

    user = _u()
    ticket = service.create_record(
        "service_tickets", user, {"title": f"服务 {uuid.uuid4().hex[:6]}", "asset_no": "EQ-0001"}
    )
    assert ticket["status"] == "open" and ticket["ticket_no"].startswith("ST-")
    page = service.list_records("service_tickets", user, 1, 20)
    assert any(item["id"] == ticket["id"] for item in page.items)


def test_business_overview_has_funnel_and_perspective_narrows():
    from app.modules.analytics import service

    admin = _u("analytics_admin")
    all_view = service.overview(admin, "all")
    self_view = service.overview(admin, "self")
    assert {"customers", "leads_pending", "opportunity_amount", "won_amount"} <= set(
        all_view["metrics"]
    )
    assert isinstance(all_view["funnel"], dict)
    assert self_view["metrics"]["customers"] <= all_view["metrics"]["customers"]
