"""
================================================================
测试: 动作总线 —— 幂等重放 + 双闸 + 审计
================================================================
Slice 5 of the "企业智能员工" refactor。

ActionBus.invoke() 是计划 §2.3 规定的**唯一副作用收口点**。它的职责只有三件:
  1. 幂等: 同一 (task, step, tool, args) 只真正执行一次
  2. 放行: 同时问状态机(该状态下能不能动)与风险闸门(这个人批没批)
  3. 留痕: 无论执行与否, task_actions 都留一行

关键设计: **总线不认识 MCP**。执行器是一个注入进来的 callable, 所以本文件
可以用一个记录调用次数的假执行器验证"到底执行没执行", 而不是去 mock 一个
MCP 服务器。这也顺带保证 Slice 5b 把 mcp_client 接进来时, 总线里不会出现
任何传输层细节。

本文件守的不变量:

  B1  幂等重放: 同键第二次调用**不得再次执行**。返回存储结果, 不是重跑。
      这是"审批后网络重试"与"定时任务重复触发"的安全前提。
  B2  并发同键只落一行。靠 task_actions.idempotency_key 的 UNIQUE 索引,
      第二次插入撞唯一约束 → 退回读已有行, 而不是报给调用方。
  B3  高风险无审批 → 落 PENDING_APPROVAL 且**不执行**, 状态必须是
      needs_approval —— 不是 denied(那是拒绝, 语义不同), 也不是执行。
  B4  自审批被拒。审批人 == 发起人 时不得执行。
  B5  终态任务一律不执行, 但**仍要留痕** —— 没留痕就查不出它试过。
  B6  执行器抛异常 → 落 FAILED 且**不向上抛**。沿用项目降级哲学: 单个动作
      失败不该让整条任务链路炸掉, 但必须可观测。
  B7  幂等键必须**含 args**。否则两个不同参数的动作会互相顶掉对方的重放。
  B8  每次 invoke 恰好留一行 task_actions —— 放行与拒绝都要留。
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


class _Recorder:
    """记录被调了几次、参数是什么的假执行器。"""

    def __init__(self, result="ok", boom=None):
        self.calls = []
        self.result = result
        self.boom = boom

    def __call__(self, tool_name, args):
        self.calls.append((tool_name, dict(args)))
        if self.boom is not None:
            raise self.boom
        return self.result


def _stub_gate(action_id, args):
    """领域校验闸替身：本文件只验总线的幂等/双闸/审计，不验领域规则。"""
    from app.agent.validation.action_gate import GateDecision

    return GateDecision(allowed=True, status="OK", reason="stub", action_id=action_id)


def _bus(recorder):
    from app.agent.actions.bus import ActionBus

    return ActionBus(executor=recorder, gate=_stub_gate)


def _task(tmp_db_path, **over):
    from app.agent.tasks import repo

    repo.ensure_schema()
    kw = {
        "title": "报销差旅",
        "goal": "提交 8 月差旅报销",
        "employee_id": "hr_assistant",
        "source": "manual",
        "created_by": "u1",
    }
    kw.update(over)
    return repo.create_task(**kw)


def _req(task_id, **over):
    from app.agent.actions.bus import ActionRequest

    kw = {
        "task_id": task_id,
        "step_index": 0,
        "server_id": "ext_hr",
        "tool_name": "create_ticket",
        "args": {"amount": 100},
        "declared_risk": "READ",
        "action_id": "create_ticket",
        "requested_by": "u1",
        "task_status": "EXECUTING",
    }
    kw.update(over)
    return ActionRequest(**kw)


# ============================================================
# B1 / B7 —— 幂等重放
# ============================================================


class TestIdempotentReplay:
    def test_same_key_executes_once(self, tmp_db_path):
        """B1: 同键第二次不执行, 执行器只被调一次。"""
        tid = _task(tmp_db_path)
        rec = _Recorder(result="created-42")
        bus = _bus(rec)

        first = bus.invoke(_req(tid))
        second = bus.invoke(_req(tid))

        assert len(rec.calls) == 1, f"执行器被调了 {len(rec.calls)} 次 —— 幂等失效"
        assert first.executed is True
        assert second.executed is False
        assert second.replayed is True
        assert second.result == "created-42", "重放必须返回**存储的结果**, 而不是重跑"

    def test_different_args_are_different_actions(self, tmp_db_path):
        """B7: 幂等键含 args。两个不同参数的动作不能互相顶掉。"""
        tid = _task(tmp_db_path)
        rec = _Recorder()
        bus = _bus(rec)

        bus.invoke(_req(tid, args={"amount": 100}))
        bus.invoke(_req(tid, args={"amount": 200}))

        assert len(rec.calls) == 2, "不同 args 被当成同一个动作了 —— 幂等键漏了参数"

    def test_different_step_is_different_action(self, tmp_db_path):
        tid = _task(tmp_db_path)
        rec = _Recorder()
        bus = _bus(rec)

        bus.invoke(_req(tid, step_index=0))
        bus.invoke(_req(tid, step_index=1))

        assert len(rec.calls) == 2, "不同 step 被当成同一个动作了"

    def test_key_is_stable_across_arg_ordering(self, tmp_db_path):
        """args 的键序不同不该算两个动作 —— 否则重试会因 JSON 序列化顺序而失效。"""
        tid = _task(tmp_db_path)
        rec = _Recorder()
        bus = _bus(rec)

        bus.invoke(_req(tid, args={"a": 1, "b": 2}))
        bus.invoke(_req(tid, args={"b": 2, "a": 1}))

        assert len(rec.calls) == 1, "仅键序不同的 args 触发了二次执行"

    def test_pending_approval_row_is_not_re_executed(self, tmp_db_path):
        """落在 PENDING_APPROVAL 的动作, 重放时也不能执行 —— 它还没批。"""
        tid = _task(tmp_db_path)
        rec = _Recorder()
        bus = _bus(rec)

        a = bus.invoke(_req(tid, declared_risk="DESTRUCTIVE"))
        b = bus.invoke(_req(tid, declared_risk="DESTRUCTIVE"))

        assert rec.calls == []
        assert a.needs_approval is True
        assert b.needs_approval is True
        assert b.executed is False


# ============================================================
# B2 —— 并发同键只落一行
# ============================================================


class TestConcurrentSameKey:
    def test_unique_index_backs_the_guarantee(self, tmp_db_path):
        """B2 的可执行定义: 同键两次 invoke 后库里只有一行。"""
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        rec = _Recorder()
        bus = _bus(rec)

        bus.invoke(_req(tid))
        bus.invoke(_req(tid))

        assert len(repo.list_actions(tid)) == 1, "同键落了两行 —— UNIQUE 索引没起作用"

    def test_insert_collision_does_not_raise_to_caller(self, tmp_db_path, monkeypatch):
        """撞唯一约束时总线要**吞掉** IntegrityError 并退回读已有行。

        理由: IntegrityError 是"已经有人做过了"的正常信号, 不是异常情况。
        抛给调用方会让"审批后重试"变成一次任务失败。

        竞态用「先查得到 → 再查不到 → 插入时已被占」模拟: 真实场景是两次
        invoke 交错, 第二个在 find 之后、insert 之前看到空, 却在 insert 时
        撞上第一个刚写下的行。
        """
        from app.agent.actions.bus import idempotency_key_for
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        bus = _bus(_Recorder())
        req = _req(tid)

        # 别人先写下了同键的一行
        repo.insert_action(
            task_id=tid,
            tool_name=req.tool_name,
            idempotency_key=idempotency_key_for(
                task_id=req.task_id,
                step_index=req.step_index,
                tool_name=req.tool_name,
                args=req.args,
            ),
            risk_level="READ",
            status="EXECUTED",
        )

        # 让总线"查不到" —— 模拟陈旧读
        real_find = repo.find_action_by_key
        calls = {"n": 0}

        def _stale(key):
            calls["n"] += 1
            return None if calls["n"] == 1 else real_find(key)

        monkeypatch.setattr(repo, "find_action_by_key", _stale)

        out = bus.invoke(req)
        assert out.executed is False
        assert out.replayed is True, "撞唯一约束后应退回读已有行, 而不是把 IntegrityError 抛出去"


# ============================================================
# B3 / B4 —— 双闸
# ============================================================


class TestDoubleGate:
    def test_high_risk_without_approval_waits(self, tmp_db_path):
        """B3: 落 PENDING_APPROVAL + needs_approval, 且不执行。"""
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        rec = _Recorder()
        out = _bus(rec).invoke(_req(tid, declared_risk="DESTRUCTIVE"))

        assert out.needs_approval is True
        assert out.executed is False
        assert rec.calls == [], "未审批的不可逆动作竟然执行了"
        assert repo.list_actions(tid)[0]["status"] == "PENDING_APPROVAL"

    def test_external_without_approval_waits(self, tmp_db_path):
        tid = _task(tmp_db_path)
        rec = _Recorder()
        out = _bus(rec).invoke(_req(tid, declared_risk="EXTERNAL"))
        assert out.needs_approval is True
        assert rec.calls == []

    def test_approved_high_risk_executes(self, tmp_db_path):
        tid = _task(tmp_db_path)
        rec = _Recorder()
        out = _bus(rec).invoke(_req(tid, declared_risk="DESTRUCTIVE", approved_by="boss"))
        assert out.executed is True
        assert len(rec.calls) == 1

    def test_self_approval_is_denied(self, tmp_db_path):
        """B4"""
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        rec = _Recorder()
        out = _bus(rec).invoke(
            _req(tid, declared_risk="DESTRUCTIVE", approved_by="u1")  # requested_by 也是 u1
        )
        assert out.executed is False
        assert out.needs_approval is False, "自审批不是'等待审批', 是被拒"
        assert rec.calls == []
        assert repo.list_actions(tid)[0]["status"] == "REJECTED"

    def test_undeclared_risk_is_waits_not_executes(self, tmp_db_path):
        """缺省最严: 没写 risk 的新 MCP 工具第一个动作就得等审批。"""
        tid = _task(tmp_db_path)
        rec = _Recorder()
        out = _bus(rec).invoke(_req(tid, declared_risk=None))
        assert out.needs_approval is True
        assert rec.calls == []

    def test_terminal_task_never_executes_but_is_audited(self, tmp_db_path):
        """B5: 终态不执行, 但必须留痕。"""
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
        repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
        repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")
        repo.compare_and_set_status(tid, from_status="EXECUTING", to_status="VERIFYING")
        repo.compare_and_set_status(tid, from_status="VERIFYING", to_status="DONE")

        rec = _Recorder()
        out = _bus(rec).invoke(_req(tid, task_status="DONE", declared_risk="READ"))
        assert out.executed is False
        assert rec.calls == []
        assert len(repo.list_actions(tid)) == 1, "终态的尝试没留痕 —— 事后查不出它试过"

    def test_waiting_approval_status_blocks_even_with_approval_flag(self, tmp_db_path):
        """任务停在 WAITING_APPROVAL 时, 状态机比 risk 闸更严格。"""
        tid = _task(tmp_db_path)
        rec = _Recorder()
        out = _bus(rec).invoke(
            _req(
                tid, task_status="WAITING_APPROVAL", declared_risk="DESTRUCTIVE", approved_by="boss"
            )
        )
        assert out.executed is False
        assert rec.calls == []


# ============================================================
# B6 —— 失败语义
# ============================================================


class TestExecutorFailure:
    def test_exception_is_recorded_not_raised(self, tmp_db_path):
        """B6: 动作失败不该炸掉整条任务链, 但必须留下 error。"""
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        rec = _Recorder(boom=RuntimeError("mcp server 不可达"))
        out = _bus(rec).invoke(_req(tid))

        assert out.status == "FAILED"
        assert "mcp server 不可达" in (out.error or "")
        row = repo.list_actions(tid)[0]
        assert row["status"] == "FAILED"
        assert "mcp server 不可达" in (row["error"] or "")

    def test_failed_action_is_not_retried_by_replay(self, tmp_db_path):
        """失败的动作重放时**不自动重跑**。

        理由: 自动重试一个可能已部分生效的动作(比如"创建工单"请求已到
        服务端但响应丢了)会造成重复副作用。是否重跑由调用方显式决定。
        """
        tid = _task(tmp_db_path)
        rec = _Recorder(boom=RuntimeError("boom"))
        bus = _bus(rec)

        first = bus.invoke(_req(tid))
        second = bus.invoke(_req(tid))

        assert len(rec.calls) == 1
        assert first.status == "FAILED"
        assert second.replayed is True
        assert second.status == "FAILED"

    def test_read_action_executes_under_executing(self, tmp_db_path):
        """正向: 低风险动作在 EXECUTING 下正常执行并留痕。"""
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        rec = _Recorder(result="员工档案已读")
        out = _bus(rec).invoke(_req(tid, declared_risk="READ"))

        assert out.executed is True
        assert out.status == "EXECUTED"
        assert out.result == "员工档案已读"
        assert len(repo.list_actions(tid)) == 1


# ============================================================
# B8 —— 审计完整性
# ============================================================


class TestAuditCompleteness:
    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            ({"declared_risk": "READ"}, "EXECUTED"),
            ({"declared_risk": "DESTRUCTIVE"}, "PENDING_APPROVAL"),
            ({"declared_risk": "DESTRUCTIVE", "approved_by": "u1"}, "REJECTED"),
            ({"task_status": "DONE", "declared_risk": "READ"}, "DENIED"),
        ],
    )
    def test_every_outcome_leaves_exactly_one_row(self, tmp_db_path, kwargs, expected):
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        _bus(_Recorder()).invoke(_req(tid, **kwargs))

        rows = repo.list_actions(tid)
        assert len(rows) == 1, f"期望恰好一条审计, 实际 {len(rows)}"
        assert rows[0]["status"] == expected

    def test_row_carries_the_server_and_tool(self, tmp_db_path):
        from app.agent.tasks import repo

        tid = _task(tmp_db_path)
        _bus(_Recorder()).invoke(_req(tid, declared_risk="WRITE"))
        row = repo.list_actions(tid)[0]
        assert row["server_id"] == "ext_hr"
        assert row["tool_name"] == "create_ticket"
        assert row["risk_level"] == "WRITE"
        assert row["approved_by"] is None or row["approved_by"] == "boss"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))
