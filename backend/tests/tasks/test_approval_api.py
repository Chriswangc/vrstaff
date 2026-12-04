"""
================================================================
测试: 任务域 REST + 审批中心的授权边界
================================================================
Slice 6 的 API 层。领域规则在 tests/tasks/test_approval.py, 本文件只守
**HTTP 层的授权边界** —— 领域层再对, 端点没挂 require_permission 就等于没守。

本文件守的不变量:

  H1  无 token → 401
  H2  editor **不能**审批(action:approve 只给 admin)。
      审批权与执行权分离是数字员工的核心安全属性; 若这里放行, 一个能
      发起任务的普通用户就能自己批自己的不可逆动作。
  H3  admin 审批自己发起的动作 → 403, 且审批仍是 pending
  H4  viewer 不能建任务
  H5  动作/事件审计端点对有 task:read 的人开放(审计不可见 = 审计不存在)
  H6  调用方**不能**通过请求体指定 status —— 否则可跳过"先规划再执行"
================================================================
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture
def client(tmp_db_path):
    """挂 tasks + auth + admin 三个 router。

    admin router 也要挂: 建 editor 用户要走它的端点, 而不是直接写
    user_roles 表 —— 后者得知道 role_id 字面量, 角色种子一改名就静默失效。
    """
    from app.api import admin as admin_api
    from app.api import auth as auth_api
    from app.api import tasks as tasks_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    app.include_router(tasks_api.router)
    with TestClient(app) as c:
        yield c


def _login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def admin_headers(client):
    from app.api import admin as admin_api

    pwd = admin_api.seed_initial_admin()
    assert pwd is not None
    return _login(client, "admin", pwd)


@pytest.fixture
def editor(client, admin_headers):
    """建一个 editor 账号并登录。

    两处必须做对, 否则会以"Invalid credentials"这种完全误导的形式失败:
      1. 走 admin HTTP API 建号, 而不是直接写 user_roles 表 —— 后者得
         知道 role_id 字面量, 角色种子一改名就静默失效。
      2. 建完必须 update_password_hash 清掉 must_change_password, 否则
         登录接口会拒绝(它要求先改初始密码)。
    """
    from app.auth.password import hash_password
    from app.auth.user_repo import get_user_by_username, update_password_hash

    r = client.post(
        "/api/admin/users",
        headers=admin_headers,
        json={"username": "ed", "password": "Ed123456!", "role_ids": ["role_editor"]},
    )
    assert r.status_code in (200, 201), r.text

    user = get_user_by_username("ed")
    assert user is not None
    update_password_hash(user["id"], hash_password("Ed123456!"))
    return _login(client, "ed", "Ed123456!")


def _mk_task(client, headers):
    r = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "title": "报销差旅",
            "goal": "提交 8 月差旅报销",
            "acceptance_criteria": "工单已建",
            "employee_id": "hr_assistant",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _pending_action(client, headers, requester="u1"):
    """建任务 + 走总线落一个待审批动作, 返回 (task, action_id)。"""
    from app.actions.bus import ActionBus, ActionRequest
    from app.tasks import repo

    task = _mk_task(client, headers)
    repo.ensure_schema()
    out = ActionBus(executor=lambda t, a: "TKT-1").invoke(
        ActionRequest(
            task_id=task["task_id"],
            tool_name="create_ticket",
            args={"amount": 100},
            server_id="ext_hr",
            declared_risk="DESTRUCTIVE",
            requested_by=requester,
            task_status="EXECUTING",
        )
    )
    assert out.needs_approval is True
    return task, out.action_id


def _approval_id(action_id):
    from app.tasks import repo

    return repo.find_pending_approval_by_action(action_id)["id"]


# ============================================================
# H1 —— 认证
# ============================================================


class TestAuthRequired:
    def test_list_tasks_needs_token(self, client):
        assert client.get("/api/tasks").status_code == 401

    def test_create_task_needs_token(self, client):
        r = client.post("/api/tasks", json={"title": "x", "employee_id": "hr_assistant"})
        assert r.status_code == 401

    def test_approvals_needs_token(self, client):
        assert client.get("/api/approvals").status_code == 401


# ============================================================
# H2 / H4 —— 角色边界
# ============================================================


class TestRoleSeparation:
    def test_editor_can_create_task(self, client, editor):
        r = client.post(
            "/api/tasks", headers=editor, json={"title": "t", "employee_id": "hr_assistant"}
        )
        assert r.status_code == 201, r.text

    def test_editor_cannot_approve(self, client, editor):
        """H2: 核心安全属性。editor 能干活, 但不能批。"""
        from app.tasks import repo

        _task, aid = _pending_action(client, editor)
        approval_id = _approval_id(aid)

        r = client.post(f"/api/approvals/{approval_id}", headers=editor, json={"approve": True})
        assert r.status_code == 403, f"editor 竟能审批: {r.status_code} {r.text}"
        assert repo.get_approval(approval_id)["status"] == "pending", (
            "editor 被拒后审批状态被改动了"
        )

    def test_admin_can_approve(self, client, admin_headers):
        _task, aid = _pending_action(client, admin_headers)
        r = client.post(
            f"/api/approvals/{_approval_id(aid)}",
            headers=admin_headers,
            json={"approve": True, "note": "同意"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "approved"
        assert body["decision_note"] == "同意"


# ============================================================
# H3 —— 自审批
# ============================================================


class TestSelfApprovalOverHttp:
    def test_approving_your_own_action_is_403(self, client, admin_headers):
        """admin 也不能批自己发起的动作。

        这正是"权限位给了 admin 就以为安全了"的陷阱: 单租户演示里常常
        只有 admin 一个账号, 他既是发起人也是唯一可能的审批人。此时唯一
        拦住自审批的就是这条领域规则 —— 权限位救不了。
        """
        from app.actions.bus import ActionBus, ActionRequest
        from app.auth.jwt_handler import decode_token

        admin_id = decode_token(admin_headers["Authorization"].removeprefix("Bearer "))["user_id"]

        task = _mk_task(client, admin_headers)
        out = ActionBus(executor=lambda t, a: "x").invoke(
            ActionRequest(
                task_id=task["task_id"],
                tool_name="t",
                args={"a": 1},
                declared_risk="DESTRUCTIVE",
                requested_by=admin_id,
                task_status="EXECUTING",
            )
        )
        approval_id = _approval_id(out.action_id)

        resp = client.post(
            f"/api/approvals/{approval_id}", headers=admin_headers, json={"approve": True}
        )
        assert resp.status_code == 403, f"自审批竟然通过了: {resp.text}"
        assert "自审批" in resp.json().get("detail", "")

        from app.tasks import repo

        assert repo.get_approval(approval_id)["status"] == "pending", (
            "自审批被拒后竟然消耗掉了审批额度 —— 攻击者可用它把动作永久卡死"
        )


# ============================================================
# H5 / H6 —— 审计可见 + 状态不可外部指定
# ============================================================


class TestAuditAndInvariants:
    def test_actions_and_events_are_queryable(self, client, admin_headers):
        task, _aid = _pending_action(client, admin_headers)

        r = client.get(f"/api/tasks/{task['task_id']}/actions", headers=admin_headers)
        assert r.status_code == 200
        assert len(r.json()) == 1
        assert r.json()[0]["risk_level"] == "DESTRUCTIVE"

        r = client.get(f"/api/tasks/{task['task_id']}/events", headers=admin_headers)
        assert r.status_code == 200

    def test_pending_approvals_are_listed(self, client, admin_headers):
        _pending_action(client, admin_headers)
        r = client.get("/api/approvals", headers=admin_headers)
        assert r.status_code == 200
        # ⭐ 8-L: 响应体是对象 {approvals, total} —— 裸 list 时前端只能拿
        #   len() 当"待批总数", 数据超过 limit(50) 时那个数永久封顶。
        body = r.json()
        assert len(body["approvals"]) == 1
        assert body["total"] == 1

    def test_status_cannot_be_forced_from_the_request_body(self, client, admin_headers):
        """H6: 外部指定 status 等于允许跳过"先规划再执行"。"""
        r = client.post(
            "/api/tasks",
            headers=admin_headers,
            json={
                "title": "t",
                "employee_id": "hr_assistant",
                "status": "DONE",
                "risk_level": "READ",
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["status"] == "PENDING", f"请求体里的 status 被接受了: {r.json()['status']}"

    def test_health_route_is_not_shadowed_by_task_id(self, client, admin_headers):
        """自检路径不能被 /tasks/{task_id} 吃掉。"""
        r = client.get("/api/taskmeta/health", headers=admin_headers)
        assert r.status_code == 200, r.text
        assert r.json()["ok"] is True

    def test_missing_task_is_404(self, client, admin_headers):
        r = client.get("/api/tasks/task_nope", headers=admin_headers)
        assert r.status_code == 404

    def test_unknown_approval_is_404(self, client, admin_headers):
        r = client.post("/api/approvals/999999", headers=admin_headers, json={"approve": True})
        assert r.status_code == 404


class TestEmployeeRosterEndpoint:
    """员工名册是**静态注册表**(启动期从 profile 派生), 与动态任务账本分开。

    前端的审批下拉框与名册页都要求"还没建过任务就能看到有哪些员工" ——
    若名册从任务里聚合, 空库时审批中心是空的, 却分不清是"没人"还是"没数据"。
    """

    def test_roster_needs_token(self, client):
        assert client.get("/api/employees").status_code == 401

    def test_roster_lists_all_seven_employees(self, client, admin_headers):
        # ⚠️ 2026-10-26: 原名 six —— front_desk(虚拟前台)上岗后是 7 位。
        #   名字与断言必须一致(test_employee_roster.py 的改名教训)。
        r = client.get("/api/employees", headers=admin_headers)
        assert r.status_code == 200, r.text
        emps = r.json()["employees"]
        assert {e["employee_id"] for e in emps} == {
            "it_support", "hr_assistant", "finance", "sales", "ops", "researcher",
            "front_desk",
        }

    def test_roster_exposes_what_the_ui_needs(self, client, admin_headers):
        """前端渲染名册卡片 + 画 handoff 箭头所需的字段必须齐。"""
        r = client.get("/api/employees", headers=admin_headers)
        for e in r.json()["employees"]:
            assert e["display_name"], f"{e['employee_id']} 没有展示名"
            assert e["node"], f"{e['employee_id']} 没有图节点"
            assert isinstance(e["handoff_targets"], list)

    def test_roster_is_populated_with_zero_tasks(self, client, admin_headers):
        """名册不依赖任务存在 —— 零任务时也必须返回全部员工。"""
        r = client.get("/api/employees", headers=admin_headers)
        assert r.json()["employees"], "零任务时名册为空, 前端会误判成'没有员工'"

    def test_viewer_can_read_roster(self, client, admin_headers):
        """viewer 在 rbac 里已有 task:read, 所以能看名册(审批仍不行)。"""
        from app.auth.password import hash_password
        from app.auth.user_repo import get_user_by_username, update_password_hash

        r = client.post(
            "/api/admin/users", headers=admin_headers,
            json={"username": "vw", "password": "Vw123456!", "role_ids": ["role_viewer"]},
        )
        assert r.status_code in (200, 201), r.text
        u = get_user_by_username("vw")
        update_password_hash(u["id"], hash_password("Vw123456!"))
        lr = client.post("/api/auth/login", json={"username": "vw", "password": "Vw123456!"})
        assert lr.status_code == 200, lr.text
        h = {"Authorization": f"Bearer {lr.json()['access_token']}"}
        assert client.get("/api/employees", headers=h).status_code == 200
        # ⭐ 但审批仍必须被拒 —— 名册可读不等于可批
        assert client.get("/api/approvals", headers=h).status_code == 403
