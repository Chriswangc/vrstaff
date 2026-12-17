"""
=============================================================
守卫: harness 编排器（决策 30/32/34/35/36）
=============================================================

⭐ 这条守卫守的是**编排层的判据**（LLM 侧另有 `test_harness_llm_guard.py`）：

  1. 规划不合法（重试一次后仍不合法）⇒ 任务 **FAILED**，原因写明问题；
  2. 某步验收不通过 ⇒ **带理由重做一次**；再不通过 ⇒ 该步失败、任务 FAILED，
     失败原因里**带验收理由**（决策 34）；
  3. 动作停进待审批 ⇒ 任务停在 **WAITING_APPROVAL**（不是失败、不是 DONE）；
  4. **续跑**：EXECUTING 的任务从库里**未完成的步骤**接着跑（决策 35）——
     已通过的步骤**不重跑**；
  5. 全部步骤通过 ⇒ 任务 **DONE**，最终答案落库，且**过了一遍合规层**。

⚠️ 判据必须能**变红**才算有效守卫：
  探针 `scripts/dev/probe_harness_run_red.py` 对产品代码做真实变异 ⇒ 必须红。
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agent.tasks.harness_llm import WorkerResult  # noqa: E402


@pytest.fixture
def task_env(tmp_db_path):
    from app.agent.tasks import queue as task_queue
    from app.agent.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()
    return {"repo": repo, "queue": task_queue}


def _mk_task(repo, **over):
    kw = {
        "title": "提交报销",
        "goal": "提交 8 月差旅报销",
        "employee_id": "hr_assistant",
        "source": "manual",
        "created_by": "u1",
    }
    kw.update(over)
    return repo.create_task(**kw)


def _plan_json(steps: int = 1) -> str:
    return json.dumps(
        {
            "steps": [
                {"index": i + 1, "title": f"第 {i + 1} 步", "acceptance": f"第 {i + 1} 步做完了"}
                for i in range(steps)
            ]
        },
        ensure_ascii=False,
    )


def _patch(monkeypatch, *, plan_json=None, worker=None, accept=None):
    """把编排器的三个 LLM 角色换成脚本。"""
    import app.agent.tasks.harness_run as run_mod

    calls: dict = {"init": 0, "worker": [], "accept": []}

    def _init(**kwargs):
        calls["init"] += 1
        if plan_json is None:
            return None, ["计划不合法（脚本）"]
        from app.agent.tasks.harness import validate_plan

        plan, problems = validate_plan(json.loads(plan_json))
        return plan, problems

    def _worker(**kwargs):
        calls["worker"].append(kwargs)
        if worker is None:
            return WorkerResult(ok=True, summary="做完了", notes=("n1",), artifacts=("a1",))
        return worker(kwargs)

    def _accept(**kwargs):
        calls["accept"].append(kwargs)
        if accept is None:
            return True, "都齐了"
        return accept(kwargs)

    monkeypatch.setattr(run_mod, "initializer", _init)
    monkeypatch.setattr(run_mod, "worker_step", _worker)
    monkeypatch.setattr(run_mod, "acceptance", _accept)
    return calls


class TestHappyPath:
    def test_pending_task_runs_to_done(self, task_env, monkeypatch):
        repo = task_env["repo"]
        tid = _mk_task(repo)
        _patch(monkeypatch, plan_json=_plan_json(2))

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["status"] == "DONE", out

        task = repo.get_task(tid)
        assert task["status"] == "DONE"
        assert task["finished_at"], "终态任务没有盖 finished_at"
        plan = json.loads(task["plan_json"])
        assert len(plan["steps"]) == 2
        assert all(s["status"] == "passed" for s in plan["steps"]), plan
        res = json.loads(task["result_json"])
        assert res["answer"], "最终答案没有落库"

        transitions = [(e["from_status"], e["to_status"]) for e in repo.list_events(tid)]
        for pair in (
            ("PENDING", "PLANNING"),
            ("PLANNING", "PLANNED"),
            ("PLANNED", "EXECUTING"),
            ("EXECUTING", "VERIFYING"),
            ("VERIFYING", "DONE"),
        ):
            assert pair in transitions, f"缺少状态迁移 {pair}: {transitions}"

    def test_terminal_task_is_skipped(self, task_env, monkeypatch):
        repo = task_env["repo"]
        tid = _mk_task(repo)
        calls = _patch(monkeypatch, plan_json=_plan_json(1))
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="CANCELLED")

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["skipped"] == "already_terminal"
        assert not calls["worker"], "终态任务不该再跑工作者"


class TestPlanFailure:
    def test_invalid_plan_fails_the_task(self, task_env, monkeypatch):
        repo = task_env["repo"]
        tid = _mk_task(repo)
        _patch(monkeypatch, plan_json=None)

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["status"] == "FAILED", out
        task = repo.get_task(tid)
        assert task["status"] == "FAILED"
        res = json.loads(task["result_json"])
        assert "计划不合法" in res["verdict"], res


class TestAcceptanceRetry:
    def test_first_failure_retries_then_fails(self, task_env, monkeypatch):
        """验收不通过 ⇒ 带理由重做一次；再不通过 ⇒ 任务 FAILED（原因带验收理由）。"""
        repo = task_env["repo"]
        tid = _mk_task(repo)
        seen_reasons: list[str] = []

        def _accept(kwargs):
            seen_reasons.append(kwargs["criteria"])
            return False, "少了发票"

        calls = _patch(monkeypatch, plan_json=_plan_json(1), accept=_accept)

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["status"] == "FAILED", out
        assert len(calls["worker"]) == 2, "没有带理由重做一次"
        # ⭐ 重做时**理由必须带回去**（决策 34）
        assert calls["worker"][1]["retry_reason"], "重做时没带验收理由"
        task = repo.get_task(tid)
        res = json.loads(task["result_json"])
        assert "少了发票" in res["verdict"], res

    def test_second_attempt_passing_succeeds(self, task_env, monkeypatch):
        """第一次不通过、重做后通过 ⇒ 任务 DONE。"""
        repo = task_env["repo"]
        tid = _mk_task(repo)
        verdicts = [(False, "少了发票"), (True, "补齐了")]

        def _accept(kwargs):
            return verdicts.pop(0)

        calls = _patch(monkeypatch, plan_json=_plan_json(1), accept=_accept)

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["status"] == "DONE", out
        assert len(calls["worker"]) == 2


class TestApprovalPause:
    def test_paused_step_leaves_the_task_waiting(self, task_env, monkeypatch):
        """动作停进待审批 ⇒ 任务停在 WAITING_APPROVAL（不是失败、不是 DONE）。"""
        repo = task_env["repo"]
        tid = _mk_task(repo)

        def _worker(kwargs):
            # ⭐ 真实链路里是**总线**把任务挂成 WAITING_APPROVAL（动作停进待审批）
            repo.compare_and_set_status(
                tid, from_status="EXECUTING", to_status="WAITING_APPROVAL"
            )
            return WorkerResult(ok=False, reason="等审批", kind="waiting_approval", paused=True)

        _patch(monkeypatch, plan_json=_plan_json(1), worker=_worker)
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
        repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")
        repo.set_plan(
            tid,
            {
                "steps": [
                    {
                        "index": 1,
                        "title": "第 1 步",
                        "acceptance": "做完",
                        "status": "running",
                        "summary": "",
                        "notes": [],
                        "artifacts": [],
                    }
                ]
            },
        )

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["status"] == "WAITING_APPROVAL", out
        assert out.get("waiting_approval") is True, out
        task = repo.get_task(tid)
        assert task["status"] == "WAITING_APPROVAL"


class TestResume:
    def test_executing_task_resumes_at_the_first_unfinished_step(self, task_env, monkeypatch):
        """⭐ 续跑：EXECUTING 的任务从**未完成**的步骤接着跑（决策 35）。"""
        repo = task_env["repo"]
        tid = _mk_task(repo)
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
        repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")
        repo.set_plan(
            tid,
            {
                "steps": [
                    {
                        "index": 1,
                        "title": "第 1 步",
                        "acceptance": "做完",
                        "status": "passed",
                        "summary": "早做完了",
                        "notes": ["n1"],
                        "artifacts": [],
                    },
                    {
                        "index": 2,
                        "title": "第 2 步",
                        "acceptance": "做完",
                        "status": "pending",
                        "summary": "",
                        "notes": [],
                        "artifacts": [],
                    },
                ]
            },
        )
        calls = _patch(monkeypatch, plan_json=_plan_json(2))

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["status"] == "DONE", out
        assert len(calls["worker"]) == 1, "已通过的步骤被重跑了"
        # ⭐ 重入的那一步的上下文里**带着前面步骤的笔记**（跨步记忆）
        ctx = calls["worker"][0]["ctx"]
        assert ctx.current_index == 2
        assert "n1" in ctx.notes


class TestPlanOutcomeGuard:
    def test_verifying_with_unfinished_steps_cannot_be_done(self, task_env, monkeypatch):
        """VERIFYING 但计划还没全通过 ⇒ 不许判 DONE（决策 34）。"""
        repo = task_env["repo"]
        tid = _mk_task(repo)
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
        repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")
        repo.compare_and_set_status(tid, from_status="EXECUTING", to_status="VERIFYING")
        repo.set_plan(
            tid,
            {
                "steps": [
                    {
                        "index": 1,
                        "title": "第 1 步",
                        "acceptance": "做完",
                        "status": "pending",
                        "summary": "",
                        "notes": [],
                        "artifacts": [],
                    }
                ]
            },
        )
        _patch(monkeypatch, plan_json=_plan_json(1))

        from app.agent.tasks.harness_run import run_task

        out = run_task(tid)
        assert out["status"] == "FAILED", out
        task = repo.get_task(tid)
        assert task["status"] == "FAILED"


class TestUnexpectedFailure:
    def test_worker_crash_fails_the_task(self, task_env, monkeypatch):
        """⭐ 工作者抛异常 ⇒ 任务收敛 **FAILED**（不许永远停在 EXECUTING）。

        症状对照：界面上的「执行中」若永远不会动，用户只会以为「还在跑」。
        """
        import app.agent.tasks.harness_run as run_mod

        repo = task_env["repo"]
        tid = _mk_task(repo)

        def _boom(**kwargs):
            raise RuntimeError("模型炸了")

        monkeypatch.setattr(run_mod, "worker_step", _boom)
        calls = _patch(monkeypatch, plan_json=_plan_json(1))
        # ⭐ _patch 会把 worker_step 换回脚本 ⇒ 再打一次桩
        monkeypatch.setattr(run_mod, "worker_step", _boom)

        out = run_mod.run_task(tid)
        assert out["status"] == "FAILED", out
        task = repo.get_task(tid)
        assert task["status"] == "FAILED", task["status"]
        assert task["finished_at"], "失败的任务没有盖 finished_at"
        assert not calls["worker"]


def test_plan_helper_reads_plan_json(task_env):
    """`_plan_of` 读库里的计划（坏 JSON ⇒ 空计划，不炸）。"""
    # ⚠️ 在函数体内 import：conftest 会在每个用例前**重置 app 模块** ⇒
    #   模块级 import 拿到的是**另一个** Plan 类 ⇒ isinstance 恒 False。
    from app.agent.tasks.harness import Plan as _Plan
    from app.agent.tasks.harness_run import _plan_of

    plan = _plan_of({"plan_json": json.dumps({"steps": [{"index": 1, "title": "t", "acceptance": "a"}]})})
    assert isinstance(plan, _Plan)
    assert plan.steps[0].title == "t"
    assert _plan_of({"plan_json": "坏 JSON"}).steps == ()
    assert _plan_of({}).steps == ()


def test_plan_object_roundtrip():
    """Step/Plan 的落库形态能原样还原（决策 31/35）。"""
    from app.agent.tasks.harness import Plan as _Plan
    from app.agent.tasks.harness import Step as _Step

    plan = _Plan(steps=(_Step(1, "t", "a", status="passed", summary="s", notes=("n",)),))
    again = _Plan.from_dict(plan.to_dict())
    assert again.steps[0].summary == "s"
    assert again.steps[0].notes == ("n",)
