"""
================================================================
模块名: tests/actions/test_action_sink.py
作用: 动作事件 sink 的守卫测试(前端重构 P3)
级别: L0 单元测试
对应: app/agent/actions/bus.py 的 _SINK / action_sink / _emit
================================================================

⭐ 这个文件守的是一道承重墙上开的**观察者**口子。总线是所有副作用的
   唯一收口点(幂等 + 双闸 + 审计), 任何在它身上加的东西都必须证明
   "没装这个功能时行为逐字节一致"。

   历史教训(上一轮重构验证报告): **"全绿的测试 ≠ 链路是通的"**。
   上一轮 3 个 blocker 全部出在层与层的接缝上。所以这里除了测 sink 自身,
   还要测它与总线既有不变量的关系(幂等、双闸、审计行数)。

⚠️⚠️ 本文件**刻意不在模块顶层 import app.***。

   conftest._reset_app_modules 在每个测试前后清空 sys.modules 里的 app.*,
   而隔离是靠**环境变量**注入的（切片 5.5 起是 PG_DSN 指向测试库 +
   UPLOAD_DIR 指向临时目录）—— 新 import 的 app.config 会重新读环境变量。
   若在模块顶层 import, 绑定的是**重置前**那套模块图 —— 于是
   bus.py 里模块级的 `from app.agent.tasks import repo` 指向一个还没被换库的
   旧实例, 报 "no such table: task_actions"。

   这不是"测试写得笨", 是 conftest 守卫的设计约束: **app.* 一律在
   fixture/函数体内 import**(见 tests/actions/test_idempotency.py::_bus)。
"""

from __future__ import annotations

import pytest


@pytest.fixture()
def h(tmp_db_path):
    """最小可用总线: 假执行器 + 已推进到 EXECUTING 的任务。"""
    from types import SimpleNamespace

    # ⚠️ 必须在 fixture 体内 import(理由见文件头)
    from app.agent.actions import bus as bus_mod
    from app.agent.actions.bus import (
        ActionBus,
        ActionContext,
        ActionRequest,
        action_scope,
        action_sink,
    )
    from app.agent.tasks import repo as repo_mod

    calls: list[tuple[str, dict]] = []

    def executor(tool: str, args: dict) -> str:
        calls.append((tool, args))
        return f"ok:{tool}"

    repo_mod.ensure_schema()
    # ⚠️ create_task 返回的是 task_id **字符串**, 不是行 dict
    task_id = repo_mod.create_task(
        title="sink 探针", employee_id="it_support", goal="", source="manual"
    )
    for src, dst in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"), ("PLANNED", "EXECUTING")):
        repo_mod.compare_and_set_status(
            task_id, from_status=src, to_status=dst, actor="test", reason="setup"
        )

    def _stub_gate(action_id: str, args: dict):
        from app.agent.validation.action_gate import GateDecision

        return GateDecision(allowed=True, status="OK", reason="stub", action_id=action_id)

    return SimpleNamespace(
        bus=ActionBus(executor=executor, gate=_stub_gate),
        bus_mod=bus_mod,
        ActionRequest=ActionRequest,
        action_scope=action_scope,
        action_sink=action_sink,
        ctx=ActionContext(task_id=task_id, requested_by="tester"),
        task_id=task_id,
        calls=calls,
        repo=repo_mod,
    )


def _invoke(h, *, tool="probe_tool", args=None, risk="READ", **extra):
    extra.setdefault("action_id", tool)
    with h.action_scope(h.ctx):
        return h.bus.invoke(
            h.ActionRequest(
                task_id=h.ctx.task_id,
                tool_name=tool,
                args=args or {},
                declared_risk=risk,
                requested_by="tester",
                **extra,
            )
        )


# =================================================================
# 守卫 1 —— 没有 sink 时, 行为与没装这个功能完全一致
# =================================================================


class TestNoSinkMeansNoChange:
    def test_default_sink_is_none(self, h):
        assert h.bus_mod._SINK.get() is None

    def test_action_still_executes_without_sink(self, h):
        out = _invoke(h, risk="READ")
        assert out.status == "EXECUTED"
        assert out.executed is True
        assert len(h.calls) == 1

    def test_audit_row_still_written_without_sink(self, h):
        _invoke(h, risk="READ")
        assert len(h.repo.list_actions(h.task_id)) == 1

    def test_approval_still_parks_without_sink(self, h):
        out = _invoke(h, tool="finance_pay", risk="EXTERNAL")
        assert out.status == "PENDING_APPROVAL"
        assert out.needs_approval is True


# =================================================================
# 守卫 2 —— sink 抛异常绝不能改变动作结局
# =================================================================


class TestSinkFailureIsContained:
    @staticmethod
    def _boom(_ev: dict) -> None:
        raise RuntimeError("观察者炸了")

    def test_raising_sink_does_not_break_execution(self, h):
        with h.action_sink(self._boom):
            out = _invoke(h, risk="READ")
        assert out.status == "EXECUTED"
        assert out.executed is True
        assert len(h.calls) == 1, "执行器必须真跑了"

    def test_raising_sink_still_persists_audit_row(self, h):
        with h.action_sink(self._boom):
            _invoke(h, risk="READ")
        assert len(h.repo.list_actions(h.task_id)) == 1

    def test_raising_sink_does_not_undo_approval_parking(self, h):
        """⭐ 最危险的一种: 观察者炸了, 但动作已经停在等人批。

        若 sink 异常打断了 _record 后半段(建审批单 / 任务 CAS), 就会出现
        "动作等人批、审批中心里却没有它" —— 那种漏接**不报错**, 只能靠人发现。
        """
        with h.action_sink(self._boom):
            out = _invoke(h, tool="finance_pay", risk="EXTERNAL")
        assert out.status == "PENDING_APPROVAL"
        approvals = h.repo.list_approvals(status="pending")
        assert [a["task_id"] for a in approvals] == [h.task_id], \
            "审批单必须已建, 否则前端永远等不到人批"
        assert h.repo.get_task(h.task_id)["status"] == "WAITING_APPROVAL"

    def test_failure_is_logged_not_raised(self, h, caplog):
        with caplog.at_level("WARNING", logger="app.agent.actions.bus"):
            with h.action_sink(self._boom):
                _invoke(h, risk="READ")
        assert any("sink" in r.message for r in caplog.records)


# =================================================================
# 守卫 3 —— 载荷必须带齐前端要用的字段
# =================================================================


class TestSinkPayload:
    def test_payload_has_frontend_fields(self, h):
        seen: list[dict] = []
        with h.action_sink(seen.append):
            out = _invoke(h, tool="hr_create_ticket", args={"x": 1}, risk="WRITE")

        assert len(seen) == 1
        ev = seen[0]
        for key in (
            "task_id", "action_id", "tool_name", "server_id",
            "risk_level", "status", "idempotency_key",
        ):
            assert key in ev, f"载荷缺少 {key}"
        assert ev["task_id"] == h.task_id
        assert ev["tool_name"] == "hr_create_ticket"
        assert ev["risk_level"] == "WRITE"
        assert ev["status"] == "EXECUTED"
        assert ev["action_id"] == out.action_id

    def test_pending_approval_is_announced(self, h):
        """需审批的动作必须通知 —— 前端据此弹"等人工确认"。"""
        seen: list[dict] = []
        with h.action_sink(seen.append):
            _invoke(h, tool="finance_pay", risk="EXTERNAL")
        assert len(seen) == 1
        assert seen[0]["status"] == "PENDING_APPROVAL"
        assert seen[0]["risk_level"] == "EXTERNAL"

    def test_self_approval_is_announced_as_rejected(self, h):
        """自审批在**纯函数层**被拦(REJECTED), 也必须通知。

        不通知的话前端会一直转圈等一个永远不会到来的结果。
        """
        seen: list[dict] = []
        with h.action_sink(seen.append):
            _invoke(h, tool="x", risk="DESTRUCTIVE", approved_by="tester")
        assert [e["status"] for e in seen] == ["REJECTED"]

    def test_denied_by_state_machine_is_announced(self, h):
        """状态机拦下(任务已终态)同样要通知。

        ⚠️ 判据是 **ActionRequest.task_status**, 不是"库里有没有这个 task_id"
           —— 总线信任调用方声明的任务状态(ActionRequest.task_status 默认
           EXECUTING)。想触发状态机拒绝, 正确的做法是声明一个终态。
        """
        seen: list[dict] = []
        with h.action_sink(seen.append):
            h.bus.invoke(
                h.ActionRequest(
                    task_id=h.task_id,
                    tool_name="x",
                    args={},
                    declared_risk="READ",
                    requested_by="tester",
                    task_status="DONE",
                )
            )
        assert [e["status"] for e in seen] == ["DENIED"]


# =================================================================
# 守卫 4 —— 不重复通知 + 不破坏既有不变量
# =================================================================


class TestIdempotencyStillHolds:
    def test_replay_does_not_emit_again(self, h):
        """⭐ 重放不得重复发事件: 否则前端会对同一个幂等键收到两条,
        动作账本里也会出现重复行, 用户会以为动作执行了两次。"""
        seen: list[dict] = []
        with h.action_sink(seen.append):
            first = _invoke(h, tool="probe", args={"k": "v"}, risk="READ")
            second = _invoke(h, tool="probe", args={"k": "v"}, risk="READ")

        assert first.status == "EXECUTED"
        assert second.replayed is True
        assert second.executed is False
        assert len(seen) == 1, f"重放不应再发事件, 实收 {len(seen)} 条"
        assert len(h.repo.list_actions(h.task_id)) == 1, "审计行也不该重复"

    def test_scope_is_restored_after_context(self, h):
        assert h.bus_mod._SINK.get() is None
        with h.action_sink(lambda _e: None):
            assert h.bus_mod._SINK.get() is not None
        assert h.bus_mod._SINK.get() is None, "退出后必须复原, 否则会串到别的请求"

    def test_nested_sinks_unwind_correctly(self, h):
        with h.action_sink(lambda _e: None):
            with h.action_sink(lambda _e: pytest.fail("内层已退出, 不该再收到事件")):
                pass
            assert h.bus_mod._SINK.get() is not None
        assert h.bus_mod._SINK.get() is None


# =================================================================
# 附: AST 强制点
# -----------------------------------------------------------------
# 本文件**不**重复跑 tests/actions/test_bypass_guard.py 与
# test_exit_point_guard.py —— pytest 本来就会收集它们, 再包一层既冗余又
# 脆弱(它们是 class 式的, 反射调用会静默漏掉用例)。
#
# 真正的不变量是: **本文件与 bus.py 的 sink 都不引用
# call_mcp_tool / list_mcp_tools, 也不 import 裸 mcp SDK。**
# 这由那两个守卫文件在整个套件里强制 —— 违反时它们会红。
# 改完 bus.py 的 sink 之后, 必须看到下面两条仍然全绿:
#     pytest tests/actions/test_bypass_guard.py tests/actions/test_exit_point_guard.py
