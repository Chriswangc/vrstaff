"""
================================================================
test_office_endpoint.py — 虚拟办公室端点守卫
================================================================
对应实现: app/api/tasks.py (GET /office, GET /office/{employee_id})
对应 SPEC: 虚拟办公室实施计划 §测试与验收

⭐ 本文件守的是**语义**, 不是"接口通不通":
   - 端点通了但把"查询失败"显示成"全员空闲" —— 那是**骗人**, 不是功能。
   - 端点通了但把"等审批"显示成"在忙" —— 那是**误导**, 不是功能。
   所以这里最重要的两条断言是:
     test_degraded_stats_yield_unknown_not_idle
     test_awaiting_approval_is_distinguishable_from_running
================================================================
"""

import pytest
from app.tasks.office import (
    WORK_STATE_AWAITING_APPROVAL,
    WORK_STATE_IDLE,
    WORK_STATE_QUEUED,
    WORK_STATE_RUNNING,
    WORK_STATE_UNKNOWN,
)


def _repo():
    """⚠️ **每次调用都重新 import** —— 这是必须的, 不是风格问题。

    conftest 的 _reset_app_modules 每个测试前后都会把 sys.modules 里的
    app.* 整个清掉。若在模块顶层 `from app.tasks import repo`, 拿到的
    是**收集期**那个实例 —— 它绑定的 app.config 不是当前这一批, 于是
    settings.SQLITE_PATH 会回到生产路径, 测试数据直接写进生产库。
    这正是 conftest 注释里记的"测试写生产库"事故的形状。
    (office.py 是纯函数模块, 不碰 config, 所以顶层 import 它是安全的。)
    """
    from app.tasks import repo

    return repo


@pytest.fixture
def client(tmp_db_path):
    """挂 tasks + auth + admin 三个 router。

    ⭐ 刻意**不**用 app.main 的完整应用: 办公室端点只依赖 tasks router,
       挂最小集合跑得快, 且不受主应用启动副作用(连 Milvus/Neo4j 等)影响。
    """
    from app.api import admin as admin_api
    from app.api import auth as auth_api
    from app.api import tasks as tasks_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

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
def viewer_headers(client, admin_headers):
    """viewer 账号 —— 验证 task:read 覆盖只读角色。"""
    from app.auth.password import hash_password
    from app.auth.user_repo import get_user_by_username, update_password_hash

    r = client.post(
        "/api/admin/users",
        headers=admin_headers,
        json={"username": "vw", "password": "Vw123456!", "role_ids": ["role_viewer"]},
    )
    assert r.status_code in (200, 201), r.text
    user = get_user_by_username("vw")
    assert user is not None
    update_password_hash(user["id"], hash_password("Vw123456!"))
    return _login(client, "vw", "Vw123456!")


def _make_task(employee_id: str, title: str = "任务") -> str:
    repo = _repo()
    # ⚠️ create_task **不**自己建表 —— 调用方负责(与 api/tasks.py:80 同款)。
    repo.ensure_schema()
    return repo.create_task(
        title=title,
        goal="",
        acceptance_criteria="",
        employee_id=employee_id,
        source="manual",
        created_by="u1",
    )


def _advance(task_id: str, *path: str) -> None:
    """沿合法路径推进状态(非法迁移会抛 ValueError —— 那正是我们要的纪律)。"""
    repo = _repo()
    current = "PENDING"
    for nxt in path:
        assert repo.compare_and_set_status(task_id, from_status=current, to_status=nxt)
        current = nxt


# ============================================================
# 一、端点基本形状
# ============================================================


class TestOfficeEndpointShape:
    def test_requires_auth(self, client):
        assert client.get("/api/office").status_code == 401

    def test_lists_all_six_employees_on_empty_db(self, client, admin_headers):
        """空库时也要返回 7 个人 —— 不是空数组, 不是 404, 不是 500。

        ⭐ "名册是静态注册表" 与 "任务账本是动态数据" 的分离在这里同样成立:
           还没建过任务也必须看得到有哪些员工。
           (2026-10-26: front_desk 上岗, 6 → 7。)
        """
        resp = client.get("/api/office", headers=admin_headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert {e["employee_id"] for e in data["employees"]} == {
            "it_support",
            "hr_assistant",
            "finance",
            "sales",
            "ops",
            "researcher",
            "front_desk",
        }

    def test_employee_fields_present(self, client, admin_headers):
        resp = client.get("/api/office", headers=admin_headers)
        emp = resp.json()["employees"][0]
        for field in (
            "employee_id",
            "display_name",
            "title",
            "avatar",
            "work_state",
            "waiting_approval_count",
            "active_task_count",
            "stats",
            "current_task",
            "last_action",
            "capabilities",
            "handoff_targets",
        ):
            assert field in emp, f"缺少字段 {field}"

    def test_sorted_by_employee_id(self, client, admin_headers):
        """工位顺序 = employee_id 字典序(决策 D1), 与名册一致。"""
        resp = client.get("/api/office", headers=admin_headers)
        ids = [e["employee_id"] for e in resp.json()["employees"]]
        assert ids == sorted(ids)

    def test_viewer_can_read(self, client, viewer_headers):
        """task:read 覆盖 viewer —— 办公室是只读概览, 不需要更高权限。"""
        resp = client.get("/api/office", headers=viewer_headers)
        assert resp.status_code == 200, resp.text


# ============================================================
# 二、⭐ 四态映射
# ============================================================


class TestWorkStateMapping:
    def _state_of(self, client, headers, employee_id: str) -> str:
        resp = client.get("/api/office", headers=headers)
        for e in resp.json()["employees"]:
            if e["employee_id"] == employee_id:
                return e["work_state"]
        raise AssertionError(f"没找到员工 {employee_id}")

    def test_empty_db_all_idle(self, client, admin_headers):
        resp = client.get("/api/office", headers=admin_headers)
        assert all(e["work_state"] == WORK_STATE_IDLE for e in resp.json()["employees"])

    def test_queued_task_is_queued(self, client, admin_headers):
        _make_task("sales")
        assert self._state_of(client, admin_headers, "sales") == WORK_STATE_QUEUED

    def test_executing_task_is_running(self, client, admin_headers):
        tid = _make_task("it_support")
        _advance(tid, "PLANNING", "PLANNED", "EXECUTING")
        assert self._state_of(client, admin_headers, "it_support") == WORK_STATE_RUNNING

    def test_waiting_approval_task_is_its_own_state(self, client, admin_headers):
        """⭐ 等审批**不是**"在忙" —— 它是卡住了。"""
        tid = _make_task("finance")
        _advance(tid, "PLANNING", "PLANNED", "EXECUTING", "WAITING_APPROVAL")
        assert self._state_of(client, admin_headers, "finance") == WORK_STATE_AWAITING_APPROVAL

    def test_terminal_task_is_idle(self, client, admin_headers):
        tid = _make_task("ops")
        _advance(tid, "PLANNING", "PLANNED", "EXECUTING", "VERIFYING", "DONE")
        assert self._state_of(client, admin_headers, "ops") == WORK_STATE_IDLE

    def test_waiting_approval_count_is_independent(self, client, admin_headers):
        """⭐ 主状态是"执行中", 但等审批计数仍然是 1 —— 两件事不互相吞。"""
        running = _make_task("it_support", "在跑的活")
        _advance(running, "PLANNING", "PLANNED", "EXECUTING")
        blocked = _make_task("it_support", "等人批的活")
        _advance(blocked, "PLANNING", "PLANNED", "EXECUTING", "WAITING_APPROVAL")

        resp = client.get("/api/office", headers=admin_headers)
        emp = next(e for e in resp.json()["employees"] if e["employee_id"] == "it_support")
        assert emp["work_state"] == WORK_STATE_RUNNING
        assert emp["waiting_approval_count"] == 1

    def test_current_task_is_the_most_recently_updated(self, client, admin_headers):
        tid = _make_task("it_support", "当前任务")
        _advance(tid, "PLANNING", "PLANNED", "EXECUTING")
        resp = client.get("/api/office", headers=admin_headers)
        emp = next(e for e in resp.json()["employees"] if e["employee_id"] == "it_support")
        assert emp["current_task"]["task_id"] == tid
        assert emp["current_task"]["status"] == "EXECUTING"

    def test_active_task_count(self, client, admin_headers):
        _make_task("sales")
        _make_task("sales", "第二个")
        resp = client.get("/api/office", headers=admin_headers)
        emp = next(e for e in resp.json()["employees"] if e["employee_id"] == "sales")
        assert emp["active_task_count"] == 2

    def test_stats_present_for_employee_without_tasks(self, client, admin_headers):
        """没有任务 ≠ 没有数据 —— 这里是**真的** 0, 可以显示。

        ⭐ 8-P: 统计里必须带 `window_days` —— 窗口是后端的真相源
        (repo.EMPLOYEE_STATS_WINDOW_DAYS), 前端两个渲染点据此显示
        "N 日完成/失败"。少了这个字段, 前端要么写死窗口(界面许诺了
        做不到的事), 要么干脆不显示(算得出来却不显示)。
        """
        repo = _repo()
        resp = client.get("/api/office", headers=admin_headers)
        emp = next(e for e in resp.json()["employees"] if e["employee_id"] == "hr_assistant")
        assert emp["stats"] == {
            "active": 0,
            "done_7d": 0,
            "failed_7d": 0,
            "window_days": repo.EMPLOYEE_STATS_WINDOW_DAYS,
        }


# ============================================================
# 三、⭐⭐ 降级: 失败 ≠ 全员空闲 (设计纪律 #3)
# ============================================================


class TestDegradationIsNotIdle:
    def test_degraded_stats_yield_unknown_not_idle(self, client, admin_headers, monkeypatch):
        """⭐⭐ 统计查询失败时, work_state 必须是 "unknown", **不能**是 "idle"。

        这是整个方案里最容易漏的一处: 名册的降级路径
        (app/api/tasks.py 的 _employee_task_stats) 会静默变成"全员 idle",
        而办公室是状态页 —— 一次数据库故障显示成"六个人都没在干活"
        正是"降级把故障伪装成正常"。
        """
        import app.api.tasks as tasks_api

        def _boom():
            raise RuntimeError("模拟数据库故障")

        monkeypatch.setattr(tasks_api.repo, "employee_task_stats", _boom)

        resp = client.get("/api/office", headers=admin_headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["degraded"] is True
        for e in data["employees"]:
            assert e["work_state"] == WORK_STATE_UNKNOWN, (
                f"{e['employee_id']} 降级后应显示状态未知, 实际 {e['work_state']}"
            )
            assert e["stats"] is None, "降级时 stats 必须是 null(表示取不到), 不是 {0,0,0}"

    def test_degraded_active_tasks_yield_unknown(self, client, admin_headers, monkeypatch):
        """非终态任务查询失败同样必须降级成 unknown。"""
        import app.api.tasks as tasks_api

        def _boom(*a, **kw):
            raise RuntimeError("模拟查询失败")

        monkeypatch.setattr(tasks_api.repo, "list_active_tasks", _boom)

        resp = client.get("/api/office", headers=admin_headers)
        data = resp.json()
        assert data["degraded"] is True
        assert all(e["work_state"] == WORK_STATE_UNKNOWN for e in data["employees"])

    def test_healthy_response_is_not_degraded(self, client, admin_headers):
        resp = client.get("/api/office", headers=admin_headers)
        assert resp.json()["degraded"] is False


# ============================================================
# 四、详情端点
# ============================================================


class TestOfficeDetail:
    def test_unknown_employee_is_404(self, client, admin_headers):
        resp = client.get("/api/office/nobody", headers=admin_headers)
        assert resp.status_code == 404

    def test_detail_has_expected_sections(self, client, admin_headers):
        tid = _make_task("finance", "报销审核")
        _advance(tid, "PLANNING", "PLANNED", "EXECUTING", "WAITING_APPROVAL")

        resp = client.get("/api/office/finance", headers=admin_headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["employee_id"] == "finance"
        assert data["work_state"] == WORK_STATE_AWAITING_APPROVAL
        assert data["waiting_approval_count"] == 1
        assert len(data["active_tasks"]) == 1
        assert data["active_tasks"][0]["task_id"] == tid
        assert isinstance(data["duties"], list)
        assert "recent_tasks" in data
        assert "actions" in data

    def test_detail_requires_auth(self, client):
        assert client.get("/api/office/finance").status_code == 401

    def test_detail_lists_actions_across_tasks(self, client, admin_headers):
        repo = _repo()
        tid = _make_task("it_support", "查资料")
        repo.insert_action(
            task_id=tid,
            tool_name="knowledge_search",
            idempotency_key="office-probe-1",
            risk_level="READ",
            step_index=0,
        )
        resp = client.get("/api/office/it_support", headers=admin_headers)
        data = resp.json()
        assert len(data["actions"]) == 1
        assert data["actions"][0]["tool_name"] == "knowledge_search"
        assert data["actions"][0]["risk_level"] == "READ"
        # ⭐ 动作行必须带任务标题 —— 否则抽屉里只有工具名, 不知道是哪件事
        assert data["actions"][0]["task_title"] == "查资料"


# ============================================================
# 五、诚实性: 办公室不假装实时
# ============================================================


class TestHonestyAboutLiveness:
    def test_no_inflight_claim_in_payload(self, client, admin_headers):
        """响应里**不许**出现"正在调用工具"这类 in-flight 字段。

        ⭐ in-flight 的工具调用根本不落库, 任何这样的字段都是编的。
        守卫的形状: 端点契约里没有它, 以后有人加它时这条会红。
        """
        resp = client.get("/api/office", headers=admin_headers)
        emp = resp.json()["employees"][0]
        for forbidden in ("current_tool", "inflight", "running_tool", "active_tool"):
            assert forbidden not in emp, f"办公室不许声称 in-flight 状态: {forbidden}"

    def test_last_action_is_null_when_never_acted(self, client, admin_headers):
        resp = client.get("/api/office", headers=admin_headers)
        emp = next(e for e in resp.json()["employees"] if e["employee_id"] == "ops")
        assert emp["last_action"] is None
