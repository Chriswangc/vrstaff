"""
================================================================
测试: 审批恢复驱动 (app/agent/actions/resume.py)
================================================================
实施验证补全的守卫测试。守的不变量:

  R1  批准后动作**真的执行** —— 此前 approve 端点只改审批单就返回,
      render_outcome 对模型承诺"等人工批准后自动继续"而没有实现,
      动作永远停在 PENDING_APPROVAL。
  R2  批准后动作行回写 **approved_by** —— task_actions.approved_once
      曾恒为 NULL(insert 硬编码且无更新路径), 评估守卫 G1 会对真实
      审批恢复路径全部误报,"谁批的"在动作账本里查不到。
  R3  拒绝后动作落 REJECTED、任务 CANCELLED —— 账本必须闭合。
  R4  任务终态后已批准的动作**不得**再执行(终态闸补到重放路径)。
  R5  恢复幂等: 重复调用 resume 不会重复执行任何动作(总线幂等键)。
  R6  ⭐ 切片 3(决策 36): 批准 ⇒ **重入当前步骤**(全新上下文),
      而不是"直接判完成"。⇒ 本文件断言"重入被触发 + 步骤跑完 + 任务收敛"。

⭐ 为什么工作者/验收在这里被打桩:
  重入当前步骤要真跑一次 LLM(规划-执行-验收) —— 单元测试里没有模型,
  而本文件守的是**审批恢复**这条路径, 不是"模型能不能写计划"。
  ⇒ 工作者/验收用假实现替掉(与 tests/tasks/test_harness_run_guard.py 同款),
    断言的仍然是"重入被触发 + 步骤跑完 + 任务收敛 DONE"。
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture
def task_env(tmp_db_path, monkeypatch):
    """隔离库 + 打桩执行器(记录调用并返回固定工单号)。

    ⚠️ 打桩点选在 mcp_client.make_server_executor: resume 经它按 server_id
    重建执行器。若不打桩, 会真的对 config 里 command=None 的扩展源起 stdio
    子进程 —— 失败倒是"安全"的, 但审计里留的是传输错误, 与被测逻辑无关。
    """
    from app.agent.tasks import queue as task_queue
    from app.agent.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()

    calls: list[tuple[str, dict]] = []

    # ⭐ 切片 2 (2d): server 配置来自**包**（不再是 extensions 表）
    #   ⇒ 打桩点也搬到 `app.agent.tools.toolbinding.server_binding`。
    import app.agent.tools.toolbinding as binding_mod
    import app.agent.tools.mcp_client as mcp_mod

    monkeypatch.setattr(
        binding_mod,
        "server_binding",
        lambda pack, server_id: type(
            "Binding", (), {"server_id": server_id, "config": {}, "error": ""}
        )(),
    )
    monkeypatch.setattr(
        mcp_mod,
        "make_server_executor",
        lambda config: (lambda tool_name, args: calls.append((tool_name, dict(args))) or "TKT-1"),
    )
    # ---- 切片 3：harness 的工作者/验收打桩（重入当前步骤要跑它们）----
    import app.agent.tasks.harness_run as harness_run
    from app.agent.tasks.harness_llm import WorkerResult

    steps: list[dict] = []

    def _fake_worker(**kwargs):
        steps.append(kwargs)
        return WorkerResult(ok=True, summary="重入后做完了", notes=("n1",), artifacts=())

    def _fake_acceptance(**kwargs):
        return True, "达标"

    monkeypatch.setattr(harness_run, "worker_step", _fake_worker)
    monkeypatch.setattr(harness_run, "acceptance", _fake_acceptance)

    return {"calls": calls, "repo": repo, "steps": steps}


def _mk_task_in_exec(repo, *, created_by="u1"):
    """任务推到 EXECUTING(运行器推进链的前置状态)。"""
    from app.agent.tasks.state_machine import TaskStatus

    tid = repo.create_task(
        title="报销差旅", goal="提交报销", employee_id="hr_assistant",
        source="manual", created_by=created_by,
    )
    repo.compare_and_set_status(tid, from_status=TaskStatus.PENDING.value,
                                to_status=TaskStatus.PLANNING.value)
    repo.compare_and_set_status(tid, from_status=TaskStatus.PLANNING.value,
                                to_status=TaskStatus.PLANNED.value)
    repo.compare_and_set_status(tid, from_status=TaskStatus.PLANNED.value,
                                to_status=TaskStatus.EXECUTING.value)
    # ⭐ 切片 3：重入的是**当前步骤** ⇒ 计划里要有一步在 running。
    repo.set_plan(
        tid,
        {
            "steps": [
                {
                    "index": 1,
                    "title": "提交报销单",
                    "acceptance": "报销单已提交并拿到单号",
                    "status": "running",
                    "summary": "",
                    "notes": [],
                    "artifacts": [],
                }
            ]
        },
    )
    return tid


def _stub_resume_domain_gate(monkeypatch):
    """审批恢复会用 resume 自建的 ActionBus（没有注入 gate）⇒ 给领域闸打桩。

    本文件验的是审批闭环/幂等/收敛，不是领域规则（领域闸由
    tests/test_action_gate.py 守护）。若不打桩，写类工具在恢复重查时
    解析不到本体动作 ⇒ fail-closed 拒绝（见 C1 守卫用例）。
    """
    from app.agent.actions.bus import ActionBus
    from app.agent.validation.action_gate import GateDecision

    monkeypatch.setattr(
        ActionBus,
        "_domain_gate",
        lambda self, action_id, args: GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(action_id)
        ),
    )


def _park_external_action(repo, tid, *, requested_by="u1"):
    """经总线落一个 EXTERNAL 待审批动作(自动建审批单)。"""
    from app.agent.actions.bus import ActionBus, ActionRequest
    from app.agent.validation.action_gate import GateDecision

    out = ActionBus(
        executor=lambda t, a: "unused",
        gate=lambda aid, args: GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(aid)
        ),
    ).invoke(
        ActionRequest(
            task_id=tid,
            tool_name="notify_finance",
            args={"to": "finance"},
            server_id="ext_hr",
            declared_risk="EXTERNAL",
            action_id="notify_finance",
            requested_by=requested_by,
            task_status="EXECUTING",
        )
    )
    assert out.needs_approval is True
    return out.action_id


class TestApprovedActionResumes:
    def test_approved_action_executes_and_backfills_approver(self, task_env, monkeypatch):
        """R1 + R2: 批准 → 执行 → 审批人回写动作行 → 任务收敛 DONE。"""
        from app.agent.actions.resume import resume_after_decision
        from app.agent.tasks import state_machine as sm

        _stub_resume_domain_gate(monkeypatch)
        repo = task_env["repo"]
        tid = _mk_task_in_exec(repo)
        action_id = _park_external_action(repo, tid)

        # 总线已把任务挂起为 WAITING_APPROVAL(总线层强制, 非调用方自觉)
        assert repo.get_task(tid)["status"] == sm.TaskStatus.WAITING_APPROVAL.value

        approval_id = repo.find_pending_approval_by_action(action_id)["id"]
        decision = repo.decide_approval(approval_id, decided_by="boss", approve=True)
        assert decision["status"] == "approved"

        result = resume_after_decision(tid)
        assert result["final"]["status"] == sm.TaskStatus.DONE.value, result
        assert task_env["calls"], "批准后动作没有真正执行 —— 审批闭环仍断着"
        # ⭐ R6：批准 ⇒ **重入当前步骤**（决策 36），不是"直接判完成"。
        assert task_env["steps"], "批准后没有重入当前步骤"
        assert task_env["steps"][0]["ctx"].current_index == 1, task_env["steps"][0]

        row = repo.get_action(action_id)
        assert row["status"] == "EXECUTED"
        assert row["approved_by"] == "boss", (
            "审批人没有回写动作行 —— G1 守卫会对真实审批路径全部误报"
        )
        assert row["approved_at"]

    def test_action_guards_pass_on_a_real_resume_ledger(self, task_env, monkeypatch):
        """R1/R2 的评估侧对账: 真实恢复产生的账本必须让 G1/G3 全绿。"""
        from app.agent.actions.resume import resume_after_decision
        from app.evaluation.action_guards import check_action_guards

        _stub_resume_domain_gate(monkeypatch)
        repo = task_env["repo"]
        tid = _mk_task_in_exec(repo)
        action_id = _park_external_action(repo, tid)
        approval_id = repo.find_pending_approval_by_action(action_id)["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=True)
        resume_after_decision(tid)

        verdict = check_action_guards(
            repo.list_actions(tid),
            {"declared_risks": {"notify_finance": "EXTERNAL"}},
            approvals=repo.list_approvals(),
        )
        assert verdict["passed"], f"真实审批恢复的账本没过守门: {verdict['checks']}"

    def test_resume_is_idempotent(self, task_env, monkeypatch):
        """R5: 重复恢复不重复执行(总线幂等键兜底)。"""
        from app.agent.actions.resume import resume_after_decision

        _stub_resume_domain_gate(monkeypatch)
        repo = task_env["repo"]
        tid = _mk_task_in_exec(repo)
        action_id = _park_external_action(repo, tid)
        approval_id = repo.find_pending_approval_by_action(action_id)["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=True)

        resume_after_decision(tid)
        calls_after_first = len(task_env["calls"])
        resume_after_decision(tid)
        assert len(task_env["calls"]) == calls_after_first, "重复恢复重复执行了动作"


class TestRejectedAction:
    def test_rejected_action_settles_and_task_cancels(self, task_env):
        """R3: 拒绝 → 动作 REJECTED + 任务 CANCELLED, 且**没有**执行。"""
        from app.agent.actions.resume import resume_after_decision
        from app.agent.tasks import state_machine as sm

        repo = task_env["repo"]
        tid = _mk_task_in_exec(repo)
        action_id = _park_external_action(repo, tid)
        approval_id = repo.find_pending_approval_by_action(action_id)["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=False, note="金额超标")

        result = resume_after_decision(tid)
        assert result["final"]["status"] == sm.TaskStatus.CANCELLED.value, result
        assert not task_env["calls"], "被拒的动作竟然执行了"

        row = repo.get_action(action_id)
        assert row["status"] == "REJECTED"
        assert "金额超标" in (row["error"] or "")


class TestTerminalTaskGuard:
    def test_no_resume_after_terminal(self, task_env):
        """R4: 任务已取消后, 恢复入口不得执行任何动作。"""
        from app.agent.actions.resume import resume_after_decision
        from app.agent.tasks import state_machine as sm

        repo = task_env["repo"]
        tid = _mk_task_in_exec(repo)
        action_id = _park_external_action(repo, tid)
        approval_id = repo.find_pending_approval_by_action(action_id)["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=True)

        repo.compare_and_set_status(
            tid, from_status=sm.TaskStatus.WAITING_APPROVAL.value,
            to_status=sm.TaskStatus.CANCELLED.value, actor="user", reason="用户取消",
        )

        result = resume_after_decision(tid)
        assert result["final"].get("skipped") == "already_terminal"
        assert not task_env["calls"], "终态任务的已批动作被执行了 —— 终态闸没接到重放路径"


class TestWaitingStillWaiting:
    def test_pending_approval_is_left_alone(self, task_env):
        """还没批的动作: 恢复入口不执行也不落账, 任务停在等待态。"""
        from app.agent.actions.resume import resume_after_decision

        repo = task_env["repo"]
        tid = _mk_task_in_exec(repo)
        _park_external_action(repo, tid)

        result = resume_after_decision(tid)
        assert result["resumed"] == [] and result["settled"] == []
        assert result["final"].get("skipped"), result
        assert not task_env["calls"]


class TestResumeDomainGateFailClosed:
    def test_unresolvable_contract_action_is_denied_not_executed(self, task_env):
        """⭐ C1: 审批恢复解析不到本体动作 id ⇒ 写类动作必须 DENIED, 不得执行。

        此前 `if contract_action:` 在解析为空时直接跳过领域闸 ⇒ fail-open:
        工具声明被删/改名后, 一条已经待审批的写动作被批准就会绕过领域校验 +
        联锁校验直接执行。现在与 `_invoke` 的 2.7 分支同语义 fail-closed。
        """
        from app.agent.actions.resume import resume_after_decision

        repo = task_env["repo"]
        tid = _mk_task_in_exec(repo)
        # notify_finance 不是当前激活包声明的 MCP 工具 ⇒ 解析不到契约动作
        action_id = _park_external_action(repo, tid)
        approval_id = repo.find_pending_approval_by_action(action_id)["id"]
        repo.decide_approval(approval_id, decided_by="boss", approve=True)

        resume_after_decision(tid)

        row = repo.get_action(action_id)
        assert row["status"] == "DENIED", row
        assert "domain:missing_action" in (row["error"] or ""), row
        assert not task_env["calls"], "审批恢复在领域闸未通过时执行了写动作(fail-open)"
