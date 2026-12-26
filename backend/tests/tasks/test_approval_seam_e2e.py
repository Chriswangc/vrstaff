"""
================================================================
模块名: tests/tasks/test_approval_seam_e2e.py
作用: 审批往返的**端到端接缝**测试(bus → SSE → 批准 → 重放 → 收敛)
级别: L0 集成测试
对应: 前端重构 P3 + 计划 §6.4
================================================================

⭐ 这个文件是为一条历史教训而存在的:

   上一轮重构验证报告的原话是 **"全绿的测试不等于链路是通的"** ——
   员工检索签名错、审批恢复缺失、queue 路由遮蔽, 三层的单测**各自全绿**,
   坏在**层与层的接缝**上。

   所以这里刻意**不按层写单测**, 而是把一条真实链路从头走到尾:
     建任务 → run → 触发 EXTERNAL 动作 → 落 PENDING_APPROVAL
       → 观察者(ActionBus sink)收到能翻译成 approval_required 的事件
       → POST 批准 → 动作重放真执行 → 任务收敛 DONE
       → 名册的 status / stats 随之更新
   任何一环断了就红。

⚠️ 与 conftest 的模块重置赛跑(见 test_action_sink.py 的说明):
   app.* 一律在 fixture / 函数体内 import。
"""

from __future__ import annotations

import pytest


def _stub_gate(action_id, args):
    """领域校验闸替身：本文件只验审批接缝，不验领域规则。"""
    from app.agent.validation.action_gate import GateDecision

    return GateDecision(allowed=True, status="OK", reason="stub", action_id=str(action_id))


def _stub_resume_domain_gate(monkeypatch):
    """审批恢复用 resume 自建的 ActionBus（无注入 gate）⇒ 给领域闸打桩。"""
    from app.agent.actions.bus import ActionBus

    monkeypatch.setattr(ActionBus, "_domain_gate", lambda self, action_id, args: _stub_gate(str(action_id), args))


@pytest.fixture()
def seam(tmp_db_path):
    """建一个 EXECUTING 的任务 + 挂在总线上的观察者队列。"""
    from types import SimpleNamespace

    from app.agent.actions.bus import (
        ActionBus,
        ActionContext,
        action_scope,
        action_sink,
    )
    from app.agent.tasks import repo

    executed: list[tuple[str, dict]] = []

    def executor(tool: str, args: dict) -> str:
        executed.append((tool, args))
        return f"ok:{tool}"

    repo.ensure_schema()
    task_id = repo.create_task(
        title="接缝探针", employee_id="finance", goal="付款", source="manual"
    )
    for src, dst in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"), ("PLANNED", "EXECUTING")):
        repo.compare_and_set_status(
            task_id, from_status=src, to_status=dst, actor="test", reason="setup"
        )

    # ⭐ 切片 3：执行体换成了 harness ⇒ 任务必须带一份**已全部通过**的计划，
    #   否则收敛时 `plan_outcome(plan) != "passed"` ⇒ 任务被判 FAILED
    #   （这正是旧运行器时代没有的约束：那时 finalize 不看计划）。
    from app.agent.tasks.harness import Plan, Step

    repo.set_plan(
        task_id,
        Plan(
            steps=(
                Step(
                    index=1,
                    title="发起对外动作",
                    acceptance="动作落 PENDING_APPROVAL",
                    status="passed",
                    summary="已发起",
                ),
            )
        ).to_dict(),
    )

    events: list[dict] = []
    bus = ActionBus(executor=executor, gate=_stub_gate)
    ctx = ActionContext(task_id=task_id, requested_by="dispatcher")

    return SimpleNamespace(
        bus=bus, ctx=ctx, task_id=task_id, events=events, executed=executed,
        repo=repo, action_scope=action_scope, action_sink=action_sink,
    )


def _pay(seam, **extra):
    """发一次 EXTERNAL 档动作。"""
    from app.agent.actions.bus import ActionRequest

    with seam.action_scope(seam.ctx):
        return seam.bus.invoke(
            ActionRequest(
                task_id=seam.ctx.task_id,
                tool_name="finance_pay",
                args={"amount": 100, "to": "vendor-1"},
                # ⚠️ server_id 不能留空: 重放时 resume._replay 靠它解析执行器
                #   (mcp_client.make_server_executor), 空字符串解析不到执行器 → 动作落 FAILED。
                #   这是正确行为: 没有 server 绑定的动作本就不可能重放。
                server_id="finance_server",
                declared_risk="EXTERNAL",
                action_id="finance_pay",
                requested_by="dispatcher",
                **extra,
            )
        )


class TestApprovalRoundTrip:
    def test_01_task_runs_to_waiting_approval(self, seam):
        """第 1 环: 触发高风险动作 → 任务停进 WAITING_APPROVAL。"""
        out = _pay(seam)
        assert out.status == "PENDING_APPROVAL"
        assert seam.repo.get_task(seam.task_id)["status"] == "WAITING_APPROVAL"
        assert seam.executed == [], "未获批前执行器绝不能被调用"

    def test_02_observer_receives_translatable_event(self, seam):
        """第 2 环: 观察者收到的载荷能被 chat._action_sse_events 翻成
        approval_required —— 这正是"层与层接缝"最容易断的地方。

        断在这里的症状很隐蔽: 动作确实停了、审批单也确实建了, 但前端
        永远等不到"需要你批"的提示, 用户以为系统卡住了。
        """
        from app.modules.chat.router import _action_sse_events

        with seam.action_sink(seam.events.append):
            _pay(seam)

        assert len(seam.events) == 1, "高风险动作必须通知观察者, 否则前端无从感知"
        sse_events = _action_sse_events(seam.events[0], "conv-1", seam.task_id)
        types = [e["type"] for e in sse_events]
        assert "approval_required" in types, f"未翻出 approval_required, 实得 {types}"
        assert "action" in types, "非 READ 档应同时发一条完整 action 事件"

        approval = next(e for e in sse_events if e["type"] == "approval_required")
        assert approval["risk_level"] == "EXTERNAL"
        assert approval["tool_name"] == "finance_pay"
        assert approval["task_id"] == seam.task_id
        assert approval["conversation_id"] == "conv-1"

    def test_03_approval_row_exists_and_carries_expiry(self, seam):
        """第 3 环: 审批单已自动建好, 且带 expires_at。

        ⚠️ 前端要靠 expires_at 显示"审批会过期", 缺了它用户不知道
        自己有一道时间窗口。
        """
        with seam.action_sink(seam.events.append):
            _pay(seam)

        approvals = seam.repo.list_approvals(status="pending")
        assert len(approvals) == 1
        assert approvals[0]["task_id"] == seam.task_id
        assert approvals[0]["expires_at"], "审批单必须带过期时间"

    def test_04_approve_replays_and_converges_to_done(self, seam, monkeypatch):
        """第 4 环: 批准 → 动作真执行 → 任务收敛。

        这一环曾经整条缺失过(approve 只改审批表, 什么都不会发生),
        而当时**每一层的单测都是绿的**。

        ⚠️ 重放走的不是本测试那个 bus: resume._replay 会按 server_id
           **自建一个 ActionBus** 并用 mcp_client.make_server_executor 真达。
           所以这里必须打桩扩展源解析, 否则断的是"stub 没打到",
           而不是"恢复链路断了" —— 两者的表现完全不一样, 排查方向也不一样。
           (打桩方式同 app/agent/actions/resume.py 的 __main__ 自检)。
        """
        # ⭐ 切片 2 (2d): server 配置来自**包**（不再是 extensions 表）
        import app.agent.tools.toolbinding as binding_mod
        import app.agent.tools.mcp_client as mcp_mod
        from app.agent.tasks import repo as repo_mod

        _stub_resume_domain_gate(monkeypatch)
        replayed: list[str] = []
        monkeypatch.setattr(
            binding_mod, "server_binding",
            lambda pack, server_id: type(
                "Binding", (), {"server_id": server_id, "config": {}, "error": ""}
            )(),
        )
        monkeypatch.setattr(
            mcp_mod, "make_server_executor",
            lambda cfg: (lambda tool, args: replayed.append(tool) or "ok"),
        )

        with seam.action_sink(seam.events.append):
            _pay(seam)
        approval_id = repo_mod.list_approvals(status="pending")[0]["id"]
        # 走真实的定案入口, 而不是手改状态
        repo_mod.decide_approval(
            approval_id, approve=True, decided_by="approver", note="同意"
        )
        from app.agent.actions.resume import resume_after_decision

        with seam.action_sink(seam.events.append):
            result = resume_after_decision(seam.task_id, actor="approver")

        assert replayed == ["finance_pay"], f"批准后执行器未被调用: {replayed}"
        assert result["final"].get("status") == "DONE", f"任务未收敛 DONE: {result['final']}"

        actions = seam.repo.list_actions(seam.task_id)
        assert any(a["status"] == "EXECUTED" for a in actions), "审计行应转为 EXECUTED"
        assert any(a["approved_by"] == "approver" for a in actions), "审批人须回写"

    def test_04b_replay_is_invisible_to_the_stream_sink(self, seam, monkeypatch):
        """【边界记录】批准后的重放**不会**通过流的 sink 回传。

        这不是 bug, 而是给定方案(决策 #8: 审批请求入流, 结果走轮询)的
        自然结果， 原因有两个, 都应该被写成不变量:

        1. **时序**: 动作停在 PENDING_APPROVAL 时那条 chat 流就结束了。
           重放发生在另一次请求(审批定案)里, 那时流已经不存在了。
        2. **路径**: 重放的完成是为已存在的动作行改状态
           (bus._resume_after_approval 里的 repo.finish_action), **不走 _record**,
           而事件 sink 是挂在 _record 上的。

        因此前端靠轮询 GET /api/approvals 与 GET /api/tasks/{id} 感知结果 ——
        这正是决策 #8 的契路, 不是缺失。

        本测试把这条边界写成可执行的断言: 以后若有人让重放也发事件,
        这里会红 —— 那时必须同时说明前端该怎么收到它。
        """
        # ⭐ 切片 2 (2d): server 配置来自**包**（不再是 extensions 表）
        import app.agent.tools.toolbinding as binding_mod
        import app.agent.tools.mcp_client as mcp_mod
        from app.agent.tasks import repo as repo_mod

        _stub_resume_domain_gate(monkeypatch)
        monkeypatch.setattr(
            binding_mod, "server_binding",
            lambda pack, server_id: type(
                "Binding", (), {"server_id": server_id, "config": {}, "error": ""}
            )(),
        )
        monkeypatch.setattr(mcp_mod, "make_server_executor", lambda cfg: (lambda t, a: "ok"))

        with seam.action_sink(seam.events.append):
            _pay(seam)
        approval_id = repo_mod.list_approvals(status="pending")[0]["id"]
        repo_mod.decide_approval(approval_id, approve=True, decided_by="approver")
        from app.agent.actions.resume import resume_after_decision

        before = len(seam.events)
        with seam.action_sink(seam.events.append):
            resume_after_decision(seam.task_id, actor="approver")

        # 重放本身确实发生了(动作行已转 EXECUTED)
        assert any(a["status"] == "EXECUTED" for a in seam.repo.list_actions(seam.task_id))
        # 但它没有产生任何观察事件
        assert len(seam.events) == before, (
            "重放产生了流事件 —— 若确属有意为之加, "
            "请同步更新决策 #8 与前端的收活方式"
        )

    def test_05_roster_status_follows_task_lifecycle(self, seam):
        """第 5 环: 任务存在时, 名册的忙闲与统计跟着变。

        这是 UI 上"员工忙碌灯"的数据来源。若名册不跟着变, 用户会看到
        一排永远"空闲"的员工, 而他们明明手上有活。
        """
        from app.modules.tasks.router import _agent_task_stats

        # fixture 建的任务本身就是非终态 → 此刻就该计入 active
        stats = _agent_task_stats()
        assert "finance" in stats, "有非终态任务时名册必须有该员工的统计"
        assert stats["finance"]["active"] == 1

        # 任务落到终态后, active 必须归零(否则忙碌灯永远亮着)
        # ⚠️ fixture 把任务停在 EXECUTING, 这里就从 EXECUTING 走 ——
        #   从错的 from_status 发 CAS 会静默返回 False(合法但状态不匹配),
        #   任务永远停在原地步, 断言也看不出差异。
        # ⚠️ 迁移表里没有 EXECUTING → DONE, 必须经过 VERIFYING。
        #   直接写 DONE 会被 repo 拒绝(非法迁移抛 ValueError) ——
        #   这正是状态机的价值: 不允许跳过验收直接声称完成。
        assert seam.repo.compare_and_set_status(
            seam.task_id, from_status="EXECUTING", to_status="VERIFYING", actor="test", reason="verify"
        )
        ok = seam.repo.compare_and_set_status(
            seam.task_id,
            from_status="VERIFYING",
            to_status="DONE",
            actor="test",
            reason="seam test cleanup",
        )
        assert ok, "CAS 未生效 —— from_status 写错了?"
        assert _agent_task_stats()["finance"]["active"] == 0


class TestRiskTierRouting:
    """风险档决定事件形态 —— 与前端 store 的分支一一对应。"""

    def test_read_tier_becomes_tool_call_only(self, seam):
        from app.agent.actions.bus import ActionRequest
        from app.modules.chat.router import _action_sse_events

        with seam.action_sink(seam.events.append):
            with seam.action_scope(seam.ctx):
                seam.bus.invoke(
                    ActionRequest(
                        task_id=seam.ctx.task_id,
                        tool_name="finance_query",
                        args={},
                        declared_risk="READ",
                        action_id="finance_query",
                        requested_by="dispatcher",
                    )
                )

        sse_events = _action_sse_events(seam.events[0], "c1", seam.task_id)
        assert [e["type"] for e in sse_events] == ["tool_call"]
        # ⭐ READ 档绝不能带 args —— 只读动作占绝大多数, 带参数会撑爆流
        assert "args" not in sse_events[0] and "args_preview" not in sse_events[0]

    def test_write_tier_becomes_action_without_approval(self, seam):
        from app.agent.actions.bus import ActionRequest
        from app.modules.chat.router import _action_sse_events

        with seam.action_sink(seam.events.append):
            with seam.action_scope(seam.ctx):
                seam.bus.invoke(
                    ActionRequest(
                        task_id=seam.ctx.task_id,
                        tool_name="finance_note",
                        args={"memo": "已核对"},
                        declared_risk="WRITE",
                        action_id="finance_note",
                        requested_by="dispatcher",
                    )
                )

        sse_events = _action_sse_events(seam.events[0], "c1", seam.task_id)
        assert [e["type"] for e in sse_events] == ["action"], "WRITE 自动执行, 不需要审批"
        assert sse_events[0]["args_preview"] == '{"memo": "已核对"}'

    def test_args_preview_is_truncated_and_masked(self, seam):
        """⭐ args 会被脱敏: SSE 是推给浏览器的, 未经脱敏等于把 PII 写进前端日志。"""
        from app.agent.actions.bus import ActionRequest
        from app.modules.chat.router import _action_sse_events

        secret = "13800138000"
        with seam.action_sink(seam.events.append):
            with seam.action_scope(seam.ctx):
                seam.bus.invoke(
                    ActionRequest(
                        task_id=seam.ctx.task_id,
                        tool_name="finance_pay",
                        args={"phone": secret, "pad": "x" * 400},
                        declared_risk="WRITE",
                        action_id="finance_note",
                        requested_by="dispatcher",
                    )
                )

        preview = _action_sse_events(seam.events[0], "c1", seam.task_id)[0]["args_preview"]
        assert secret not in preview, "手机号原样下发了 —— 脱敏失效"
        assert len(preview) <= 200, f"未截断, 长度 {len(preview)}"
