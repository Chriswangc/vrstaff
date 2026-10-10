"""
================================================================
测试: 任务域 REST 面 —— 路由遮蔽 / 运行端点 / 巡检排空
================================================================
实施验证补全的守卫测试。守的不变量:

  A1  /api/tasks/queue 不得被 /api/tasks/{task_id} 吃掉 —— 同文件
      hooks/scan 与 taskmeta/health 都为这条纪律挪过位置, 本端点曾
      漏网, 恒返回 404 "Task not found: queue"(同一坑踩三遍)。
  A2  POST /api/tasks/{id}/run 需 action:execute 权限; 驱动运行器执行。
  A3  POST /api/tasks/hooks/scan 排空队列(无人值守完成的最后一公里)。
  A4  审批定案响应携带 resume 摘要(批准端点必须驱动恢复, 不只是改表)。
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


def _mk_task(client, headers):
    r = client.post(
        "/api/tasks",
        headers=headers,
        json={"title": "t", "goal": "g", "employee_id": "hr_assistant"},
    )
    assert r.status_code == 201, r.text
    return r.json()


class TestQueueRouteNotShadowed:
    def test_queue_route_is_reachable(self, client, admin_headers):
        """A1: 字面量路径必须排在 {task_id} 之前。"""
        r = client.get("/api/tasks/queue", headers=admin_headers)
        assert r.status_code == 200, (
            f"GET /api/tasks/queue 返回 {r.status_code}: {r.text} —— "
            "被 /tasks/{{task_id}} 遮蔽成 404 'Task not found: queue'"
        )
        assert r.json() == []

    def test_queue_route_needs_token(self, client):
        assert client.get("/api/tasks/queue").status_code == 401


class TestRunEndpoint:
    def test_run_needs_token(self, client):
        assert client.post("/api/tasks/task_x/run").status_code == 401

    def test_run_drives_the_task(self, client, admin_headers, monkeypatch, tmp_db_path):
        """A2: 运行端点驱动 execute_task; 终态任务重跑得到 skipped(幂等)。"""
        from app.tasks import repo

        task = _mk_task(client, admin_headers)
        repo.ensure_schema()
        repo.compare_and_set_status(
            task["task_id"], from_status="PENDING", to_status="CANCELLED"
        )
        r = client.post(f"/api/tasks/{task['task_id']}/run", headers=admin_headers)
        assert r.status_code == 200, r.text
        assert r.json()["skipped"] == "already_terminal"

    def test_missing_task_is_404(self, client, admin_headers):
        r = client.post("/api/tasks/task_nope/run", headers=admin_headers)
        assert r.status_code == 404


class TestScanDrainsQueue:
    def test_scan_executes_due_tasks(self, client, admin_headers, monkeypatch):
        """A3: scan 端点必须排空队列, 只入队不执行的话无人值守完成差最后一公里。"""
        from app.tasks import queue as q
        from app.tasks import repo

        repo.ensure_schema()
        q.ensure_schema()

        async def _fake_drain():
            return {"enqueued": 1, "executed": [{"task_id": "task_x", "status": "DONE"}]}

        import app.tasks.runner as runner_mod

        monkeypatch.setattr(runner_mod, "run_due_tasks", _fake_drain)
        r = client.post("/api/tasks/hooks/scan", headers=admin_headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["enqueued"] == 1 and body["executed"], body

    def test_scan_needs_token(self, client):
        assert client.post("/api/tasks/hooks/scan").status_code == 401


class TestApproveCarriesResume:
    def test_decide_response_contains_resume_summary(self, client, admin_headers):
        """A4: 审批端点必须驱动恢复 —— 响应里带 resume 摘要, 且被拒动作落账。"""
        from app.actions.bus import ActionBus, ActionRequest
        from app.tasks import repo

        task = _mk_task(client, admin_headers)
        repo.ensure_schema()
        out = ActionBus(executor=lambda t, a: "x").invoke(
            ActionRequest(
                task_id=task["task_id"],
                tool_name="notify",
                args={"a": 1},
                declared_risk="EXTERNAL",
                requested_by="someone_else",
                task_status="EXECUTING",
            )
        )
        approval_id = repo.find_pending_approval_by_action(out.action_id)["id"]
        r = client.post(
            f"/api/approvals/{approval_id}",
            headers=admin_headers,
            json={"approve": False, "note": "不批"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "rejected"
        assert "resume" in body, "审批端点没有驱动恢复 —— 批了/拒了都不会有人推进任务"
        row = repo.get_action(out.action_id)
        assert row["status"] == "REJECTED", (
            "被拒动作没有落账 —— 动作会永远停在 PENDING_APPROVAL"
        )
