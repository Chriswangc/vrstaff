"""
============================================================
测试: 带降级的任务, 降级明细必须到达「用户可见的那一侧」
============================================================
批次: P1 · 2026-12-04
PRD:  dev-team/prd-vrstaff-degraded-task-status-2026-12-04.md

为什么要有这一组:
  C2 给普通员工路径补了墙钟预算后, 步数用满从「抛异常 ⇒ 任务 FAILED」
  改成「单趟作答 + 降级记录 + 答案正文前置说明」。于是出现一个口径不一致:

    · 任务最终状态由**动作**是否 FAILED/REJECTED 决定, **不看 degradations**
      (app/tasks/runner.py::finalize_task)
    · 任务的 result_json 只写 answer/verdict/actions, **不带 degradations**
      (app/tasks/runner.py::repo.set_result)

  ⇒ 合成结果: 任务列表显示 DONE, 但答案正文写着「工具调用未完成」
    ⇒ 状态说成功、答案说没干完。

这一组钉住修完之后的契约:
  N-D1 有降级 ⇒ result_json 带 degradations, 且 stage/reason 逐字保留
  N-D2 任务列表接口(用户真正看的那一侧)能拿到 degradations
  N-D3 无降级 ⇒ result_json **没有** degradations 键(反向: 别把降级做成总是显示)
  N-D4 审批往返后降级不丢(恢复路径是**另一次**写 result_json)
  N-D5 repo 层 merge_result/get_result 的语义(读-改-写; 坏 JSON 不抛)
"""

import asyncio
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ============================================================
# 夹具
# ============================================================

@pytest.fixture
def runner_env(tmp_db_path):
    from app.tasks import queue as task_queue
    from app.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()
    return {"repo": repo, "queue": task_queue}


def _mk_task(repo, **over):
    kw = {
        "title": "报销差旅",
        "goal": "提交 8 月差旅报销",
        "employee_id": "hr_assistant",
        "source": "manual",
        "created_by": "u1",
    }
    kw.update(over)
    return repo.create_task(**kw)


#: 一条降级记录 —— 形状取自侧车(app/graph/state.py::degradations, app/agents/safety.py)
DEGRADATION = {"stage": "tool_loop", "reason": "步数用满, 工具调用未完成"}


class TestDegradationsIntoResultJson:
    """N-D1 / N-D2 / N-D3"""

    def test_degraded_task_exposes_degradations_to_the_task_card(self, runner_env, monkeypatch):
        """⭐ 效果级: 「步数用满 ⇒ 降级」的任务 ⇒ 任务卡那一侧能看出降级过。

        这条走的是**真实**的 execute_task → _run_graph(打桩) → finalize_task
        → repo.set_result 全链, 只有图本身是打桩 ⇒ 断言的是真实落库行为。
        """
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        tid = _mk_task(repo)

        async def _fake_graph(state, config):
            # 降级侧车: 图执行完把降级记录放进 state["degradations"]
            return {
                "agent_outputs": {"final": "工具调用未完成, 以下是已知信息…"},
                "degradations": [dict(DEGRADATION)],
            }

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)

        result = asyncio.run(runner_mod.execute_task(tid))
        assert result["status"] == "DONE", result

        task = repo.get_task(tid)
        res = json.loads(task["result_json"])
        # ⭐ 用户可见的那一侧: 任务卡读的就是 result_json
        assert "degradations" in res, f"result_json 里没有 degradations: {res}"
        assert res["degradations"], "degradations 是空的"
        # stage/reason **逐字保留** —— 后端不重塑形, 前端才有单一真相源
        assert res["degradations"][0]["stage"] == DEGRADATION["stage"]
        assert res["degradations"][0]["reason"] == DEGRADATION["reason"]
        # 答案仍在(降级不是失败, 答案照给)
        assert res["answer"] == "工具调用未完成, 以下是已知信息…"
        # 状态仍是 DONE —— 本批不动状态机
        assert task["status"] == "DONE"

    def test_task_list_endpoint_returns_degradations(self, runner_env, monkeypatch):
        """N-D2: GET /api/tasks 返回的行里能读到降级 ⇒ 任务卡才画得出标记。

        ⚠️ 走**接口层**(用户真正吃的那条路), 不是 repo 层。
        """
        import app.tasks.runner as runner_mod
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        repo = runner_env["repo"]
        tid = _mk_task(repo)

        async def _fake_graph(state, config):
            return {
                "agent_outputs": {"final": "降级答案"},
                "degradations": [dict(DEGRADATION)],
            }

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)
        asyncio.run(runner_mod.execute_task(tid))

        # 建一个 admin 用户并签 token(与 tests/test_count_semantics.py 同款)
        from app.api import admin as admin_api
        from app.auth.jwt_handler import issue_access_token

        admin_api._ensure_tables()
        uid = "user_degraded_admin"
        conn = admin_api._conn()
        try:
            conn.execute(
                "INSERT INTO users (id, username, password_hash, must_change_password, "
                "status, team_id, created_at, updated_at) "
                "VALUES (?, ?, ?, 0, 'active', 'team_default', ?, ?)",
                (uid, "degraded_admin", "x", "2026-12-04T00:00:00", "2026-12-04T00:00:00"),
            )
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, "admin"),
            )
            conn.commit()
        finally:
            conn.close()

        from app.api import tasks as tasks_api

        app = FastAPI()
        app.include_router(tasks_api.router)
        headers = {"Authorization": f"Bearer {issue_access_token(uid, 'degraded_admin', ['admin'])}"}
        with TestClient(app) as client:
            r = client.get("/api/tasks", headers=headers)
        assert r.status_code == 200, r.text

        rows = [row for row in r.json()["tasks"] if row["task_id"] == tid]
        assert rows, "接口没返回这个任务"
        payload = json.loads(rows[0]["result_json"])
        assert payload.get("degradations"), f"接口返回的 result_json 里没有降级: {payload}"
        assert payload["degradations"][0]["reason"] == DEGRADATION["reason"]

    def test_task_without_degradation_has_no_degradations_key(self, runner_env, monkeypatch):
        """⭐ 反向: 正常完成的任务**不得**带降级键 —— 别把降级做成"总是显示"。"""
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        tid = _mk_task(repo)

        async def _fake_graph(state, config):
            return {"agent_outputs": {"final": "报销制度如下…"}}

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)

        result = asyncio.run(runner_mod.execute_task(tid))
        assert result["status"] == "DONE", result

        res = json.loads(repo.get_task(tid)["result_json"])
        assert "degradations" not in res, f"正常任务不该带 degradations: {res}"
        assert res["answer"] == "报销制度如下…"

    def test_empty_degradation_list_is_not_written(self, runner_env, monkeypatch):
        """降级列表为空 ⇒ 不落键(与"没有降级"同形)。"""
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        tid = _mk_task(repo)

        async def _fake_graph(state, config):
            return {"agent_outputs": {"final": "答案"}, "degradations": []}

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)
        asyncio.run(runner_mod.execute_task(tid))

        res = json.loads(repo.get_task(tid)["result_json"])
        assert "degradations" not in res, f"空降级不该落键: {res}"


class TestDegradationsSurviveApprovalRoundtrip:
    """N-D4: 审批往返后降级不丢。"""

    def test_degradations_survive_approval_and_resume(self, runner_env, monkeypatch):
        """任务带降级 → 停在 WAITING_APPROVAL → 批准 → 恢复 → DONE ⇒ 降级仍在。

        ⚠️ 这条守的是**两次写 result_json**的配合:
           第一次: 图执行后落降级明细(merge_result)
           第二次: 恢复路径 finalize_task 落 answer/verdict/actions(**整体覆盖**)
           ⇒ 第二次必须把第一次的内容带过去, 否则降级被抹掉。
        """
        import app.tasks.runner as runner_mod
        from app.actions.bus import ActionBus, ActionRequest
        from app.actions.resume import resume_after_decision

        repo = runner_env["repo"]
        tid = _mk_task(repo, created_by="u1")

        async def _fake_graph(state, config):
            bus = ActionBus(executor=lambda t, a: "unused")
            out = bus.invoke(
                ActionRequest(
                    task_id=state["task_id"],
                    tool_name="create_ticket",
                    args={"amount": 100},
                    server_id="ext_hr",
                    declared_risk="DESTRUCTIVE",
                    requested_by=state.get("user_id") or "u1",
                    task_status=state.get("status") or "EXECUTING",
                )
            )
            assert out.needs_approval
            return {
                "agent_outputs": {"final": "已提交审批"},
                "degradations": [dict(DEGRADATION)],
            }

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)

        import app.api.extensions as ext_mod
        import app.retrieval.mcp_client as mcp_mod

        monkeypatch.setattr(
            ext_mod,
            "get_by_id",
            lambda ext_id: type("Ext", (), {"id": ext_id, "enabled": True, "config": {}})(),
        )
        monkeypatch.setattr(
            mcp_mod,
            "make_server_executor",
            lambda config: (lambda t, a: "TKT-1"),
        )

        first = asyncio.run(runner_mod.execute_task(tid))
        assert first["status"] == "WAITING_APPROVAL", first
        assert first.get("waiting_approval") is True

        # 图执行后就该能读到降级(此时还没 finalize)
        mid = json.loads(repo.get_task(tid)["result_json"])
        assert mid.get("degradations"), f"挂起时降级没落库: {mid}"

        action = [a for a in repo.list_actions(tid) if a["status"] == "PENDING_APPROVAL"][0]
        approval_id = repo.find_pending_approval_by_action(action["id"])["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=True)
        result = resume_after_decision(tid)
        assert result["final"]["status"] == "DONE", result

        final = json.loads(repo.get_task(tid)["result_json"])
        assert final.get("degradations"), f"审批往返后降级丢了: {final}"
        assert final["degradations"][0]["reason"] == DEGRADATION["reason"]


class TestRepoResultMerge:
    """N-D5: repo 层语义。"""

    def test_merge_result_preserves_existing_keys(self, runner_env):
        """merge 是读-改-写 ⇒ 先落的键不会被抹。"""
        repo = runner_env["repo"]
        tid = _mk_task(repo)

        repo.set_result(tid, {"answer": "旧答案"})
        repo.merge_result(tid, {"degradations": [dict(DEGRADATION)]})
        res = repo.get_result(tid)
        assert res["answer"] == "旧答案"
        assert res["degradations"][0]["reason"] == DEGRADATION["reason"]

    def test_merge_result_overwrites_same_key(self, runner_env):
        repo = runner_env["repo"]
        tid = _mk_task(repo)

        repo.merge_result(tid, {"degradations": [{"stage": "a", "reason": "1"}]})
        repo.merge_result(tid, {"degradations": [{"stage": "b", "reason": "2"}]})
        assert repo.get_result(tid)["degradations"][0]["stage"] == "b"

    def test_get_result_tolerates_broken_json(self, runner_env):
        """坏 result_json ⇒ 返回 {} 而不是抛 —— 结果字段是展示用的。"""
        repo = runner_env["repo"]
        tid = _mk_task(repo)

        import sqlite3

        from app.config import settings as cfg

        conn = sqlite3.connect(cfg.SQLITE_PATH)
        try:
            conn.execute(
                "UPDATE tasks SET result_json = ? WHERE task_id = ?",
                ("{不是合法 JSON", tid),
            )
            conn.commit()
        finally:
            conn.close()

        assert repo.get_result(tid) == {}

    def test_get_result_of_missing_task_is_empty(self, runner_env):
        repo = runner_env["repo"]
        assert repo.get_result("task_does_not_exist") == {}
