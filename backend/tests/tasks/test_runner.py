"""
================================================================
测试: 任务运行器 (app/tasks/runner.py)
================================================================
实施验证补全的守卫测试。守的不变量:

  N1  execute_task 把 PENDING 任务沿**合法**状态链推进到终态
      (PENDING→PLANNING→PLANNED→EXECUTING→VERIFYING→DONE),
      plan_json / result_json / finished_at 全部落库。
  N2  图执行中出现待审批动作 → 任务停在 WAITING_APPROVAL(而非 DONE),
      审批批准 + 恢复后任务能收敛 DONE —— P0 主线的无人值守闭环。
  N3  图执行抛异常 → 任务 FAILED, 结果与错误落库, 队列条目释放。
  N4  终态任务重复 execute 是 no-op(不重跑图, 不重复发动作)。
  N5  finalize 从 WAITING_APPROVAL 恢复(全部动作已处理)能直接收敛。
================================================================
"""

import asyncio
import json
import os
import sys

import pytest
from langchain_core.messages import AIMessage

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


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


class TestHappyPath:
    def test_pending_task_runs_to_done(self, runner_env, monkeypatch):
        """N1: 全链推进 + plan/result 落库。"""
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        tid = _mk_task(repo)
        graph_calls: list[dict] = []

        async def _fake_graph(state, config):
            graph_calls.append({"state": dict(state), "config": dict(config)})
            # ⭐ 切片 1：内核的答案在 **messages** 里（内核没有 agent_outputs["final"]）
            return {"messages": [AIMessage(content="报销制度如下…")]}

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)

        result = asyncio.run(runner_mod.execute_task(tid))
        assert result["status"] == "DONE", result
        assert result["verdict"] == "验收通过(无失败动作)"

        task = repo.get_task(tid)
        assert task["status"] == "DONE"
        assert task["finished_at"], "终态任务没有盖 finished_at"
        plan = json.loads(task["plan_json"])
        assert plan["steps"], "计划没有落库"
        assert result["status"] == "DONE"
        res = json.loads(task["result_json"])
        assert res["answer"] == "报销制度如下…"

        # 事件链: 每一步迁移都留下审计
        transitions = [(e["from_status"], e["to_status"]) for e in repo.list_events(tid)]
        assert ("PENDING", "PLANNING") in transitions
        assert ("PLANNING", "PLANNED") in transitions
        assert ("PLANNED", "EXECUTING") in transitions
        assert ("EXECUTING", "VERIFYING") in transitions
        assert ("VERIFYING", "DONE") in transitions

        # 图收到了任务上下文: thread_id=task_id, state 带 task_id/status
        assert graph_calls, "图没有被调用"
        assert graph_calls[0]["config"]["configurable"]["thread_id"] == tid
        assert graph_calls[0]["state"]["task_id"] == tid
        assert graph_calls[0]["state"]["status"] == "EXECUTING"

    def test_terminal_task_is_skipped(self, runner_env, monkeypatch):
        """N4: 终态幂等。"""
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        tid = _mk_task(repo)

        async def _fail_graph(state, config):
            raise AssertionError("终态任务不应该再进图")

        monkeypatch.setattr(runner_mod, "_run_graph", _fail_graph)
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="CANCELLED")
        result = asyncio.run(runner_mod.execute_task(tid))
        assert result["skipped"] == "already_terminal"


class TestApprovalWaiting:
    def test_task_parks_on_waiting_approval_then_completes(self, runner_env, monkeypatch):
        """N2: P0 主线的无人值守闭环 —— 派单 → 高风险动作 → 等审批 →
        批准 → 恢复 → DONE。"""
        import app.tasks.runner as runner_mod
        from app.actions.bus import ActionBus, ActionRequest

        repo = runner_env["repo"]
        tid = _mk_task(repo, created_by="u1")

        exec_calls: list[str] = []

        async def _fake_graph(state, config):
            # 员工在图里发了一个不可逆动作: 无审批 → 总线落 PENDING_APPROVAL
            bus = ActionBus(executor=lambda t, a: exec_calls.append(t) or "unused")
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
            return {"messages": [AIMessage(content="已提交审批")]}

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)
        # 打桩执行器: 批准恢复时真正执行
        # ⭐ 切片 2 (2d): server 配置来自**包**（不再是 extensions 表）
        import app.packs.toolbinding as binding_mod
        import app.retrieval.mcp_client as mcp_mod

        monkeypatch.setattr(
            binding_mod, "server_binding",
            lambda pack, server_id: type(
                "Binding", (), {"server_id": server_id, "config": {}, "error": ""}
            )(),
        )
        monkeypatch.setattr(
            mcp_mod, "make_server_executor",
            lambda config: (lambda t, a: exec_calls.append(f"resume:{t}") or "TKT-1"),
        )

        first = asyncio.run(runner_mod.execute_task(tid))
        assert first["status"] == "WAITING_APPROVAL", first
        assert first.get("waiting_approval") is True
        assert exec_calls == [], "未批动作被执行了"
        assert repo.get_task(tid)["status"] == "WAITING_APPROVAL"

        # 审批人批准(与发起人 u1 不同人) → 恢复
        from app.actions.resume import resume_after_decision

        action = [a for a in repo.list_actions(tid) if a["status"] == "PENDING_APPROVAL"][0]
        approval_id = repo.find_pending_approval_by_action(action["id"])["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=True)
        result = resume_after_decision(tid)

        assert result["final"]["status"] == "DONE", result
        assert exec_calls == ["resume:create_ticket"], exec_calls
        assert repo.get_task(tid)["status"] == "DONE"

    def test_finalize_from_waiting_approval_converges(self, runner_env, monkeypatch):
        """N5: 挂起态下全部动作已处理 → finalize 直接收敛。"""
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        tid = _mk_task(repo)
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
        repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")
        repo.compare_and_set_status(
            tid, from_status="EXECUTING", to_status="WAITING_APPROVAL",
            actor="system", reason="等待审批",
        )

        result = runner_mod.finalize_task(tid, answer="ok")
        assert result["status"] == "DONE", result
        transitions = [(e["from_status"], e["to_status"]) for e in repo.list_events(tid)]
        assert ("WAITING_APPROVAL", "EXECUTING") in transitions


class TestFailurePath:
    def test_graph_failure_fails_the_task(self, runner_env, monkeypatch):
        """N3: 图崩 → 任务 FAILED + 错误落库 + 队列释放。"""
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        queue = runner_env["queue"]
        tid = _mk_task(repo)
        # 直接把原任务放进队列(与 queue.scan_due 的正确形态一致)
        import sqlite3

        from app.config import settings as cfg

        conn = sqlite3.connect(cfg.SQLITE_PATH)
        try:
            conn.execute(
                "INSERT INTO task_queue (task_id, dedup_key, payload_hash, "
                "queue_status, enqueued_at) VALUES (?, NULL, 'x', 'QUEUED', 'now')",
                (tid,),
            )
            conn.commit()
        finally:
            conn.close()

        async def _boom(state, config):
            raise RuntimeError("LLM 超时")

        monkeypatch.setattr(runner_mod, "_run_graph", _boom)
        result = asyncio.run(runner_mod.execute_task(tid))
        assert result["status"] == "FAILED"
        assert "LLM 超时" in result["error"]
        task = repo.get_task(tid)
        assert task["status"] == "FAILED"
        assert "LLM 超时" in task["result_json"]
        assert queue.list_queued() == [], "崩溃任务没有释放队列条目"


class TestExpiredApprovalSweep:
    def _park_two_actions(self, repo, tid):
        from app.actions.bus import ActionBus, ActionRequest

        bus = ActionBus(executor=lambda t, a: "unused")
        ids = []
        for amount in (100, 200):
            out = bus.invoke(
                ActionRequest(
                    task_id=tid,
                    tool_name="create_ticket",
                    args={"amount": amount},
                    server_id="ext_hr",
                    declared_risk="DESTRUCTIVE",
                    requested_by="u1",
                    task_status="WAITING_APPROVAL",
                )
            )
            assert out.needs_approval
            ids.append(out.action_id)
        return ids

    def _task_to_waiting(self, repo, tid):
        from app.tasks.state_machine import TaskStatus

        repo.compare_and_set_status(tid, from_status=TaskStatus.PENDING.value,
                                    to_status=TaskStatus.PLANNING.value)
        repo.compare_and_set_status(tid, from_status=TaskStatus.PLANNING.value,
                                    to_status=TaskStatus.PLANNED.value)
        repo.compare_and_set_status(tid, from_status=TaskStatus.PLANNED.value,
                                    to_status=TaskStatus.EXECUTING.value)

    def test_one_expired_of_two_keeps_waiting(self, runner_env):
        """部分审批过期: 过期的置 expired, 但任务保持挂起(另一个还在等)。"""
        import app.tasks.runner as runner_mod
        from app.tasks import state_machine as sm

        repo = runner_env["repo"]
        tid = _mk_task(repo)
        self._task_to_waiting(repo, tid)
        (aid1, _aid2) = self._park_two_actions(repo, tid)
        approval_id = repo.find_pending_approval_by_action(aid1)["id"]
        repo.set_approval_expiry(approval_id, "2020-01-01T00:00:00+00:00")

        settled = runner_mod.sweep_expired_approvals()
        assert settled == [], "还有别的审批单在等, 任务不该被收敛"
        assert repo.get_approval(approval_id)["status"] == "expired"
        assert repo.get_task(tid)["status"] == sm.TaskStatus.WAITING_APPROVAL.value

    def test_last_expired_approval_settles_the_task(self, runner_env):
        """全部审批过期 → 任务 CANCELLED(可新建子任务重做)。

        语义决策: 计划 §4 说"过期回 PLANNED 重新规划", 但
        WAITING_APPROVAL→PLANNED 不在转移表里 —— 两处冲突。过期 = 这条
        审批之路被封, 与被拒同类走 CANCELLED(合法迁移), 而不是悄悄滚回
        PLANNED 让 worker 再跑一轮没人批的动作。
        """
        import app.tasks.runner as runner_mod
        from app.tasks import state_machine as sm

        repo = runner_env["repo"]
        tid = _mk_task(repo)
        self._task_to_waiting(repo, tid)
        (aid1, aid2) = self._park_two_actions(repo, tid)
        for aid in (aid1, aid2):
            approval_id = repo.find_pending_approval_by_action(aid)["id"]
            repo.set_approval_expiry(approval_id, "2020-01-01T00:00:00+00:00")

        settled = runner_mod.sweep_expired_approvals()
        assert len(settled) == 1
        assert repo.get_task(tid)["status"] == sm.TaskStatus.CANCELLED.value
        task = repo.get_task(tid)
        assert "审批超时" in task["result_json"]


class TestScanDrain:
    def test_run_due_tasks_executes_queued(self, runner_env, monkeypatch):
        """巡检 = scan_due + 串行执行: 到期任务在无人值守下完成。"""
        import app.tasks.runner as runner_mod

        repo = runner_env["repo"]
        tid = _mk_task(repo)
        repo.mark_due(tid, "2026-01-01T00:00:00+00:00")

        async def _fake_graph(state, config):
            return {"messages": [AIMessage(content="ok")]}

        monkeypatch.setattr(runner_mod, "_run_graph", _fake_graph)
        result = asyncio.run(runner_mod.run_due_tasks())
        assert result["enqueued"] == 1
        assert result["executed"] and result["executed"][0]["status"] == "DONE"
        assert repo.get_task(tid)["status"] == "DONE"
        # 下一轮: 无到期、无队列、无过期审批
        again = asyncio.run(runner_mod.run_due_tasks())
        assert (again["enqueued"], again["executed"], again["expired_approvals"]) == (0, [], 0)
