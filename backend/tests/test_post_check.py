"""
================================================================
测试: S4 · 三处校验之三 —— 执行后复核（post_check）+ 动作总线集成
================================================================
覆盖验收项：
  · verdict 四值：ok / mismatch / unverified / skipped；
  · mismatch ⇒ 追加 `verification: failed` 并把任务升级 FAILED（仅合法迁移）；
  · 复核事件落 `ops.verification_events`（record=True + action_row_id）：
    record_verification_event / list_verifications / latest_verification；
  · `reconcile_verifications` 补跑「已 EXECUTED 但缺复核事件」的动作，幂等；
  · `escalate_task` 只做合法迁移（PENDING / DONE / 不存在 都不动）；
  · ActionBus 集成：成功 ⇒ outcome.verification=ok + 事件落库；
    mismatch ⇒ outcome.verification=mismatch + 任务 FAILED + 事件落库；
    领域闸拒绝/联锁 ⇒ 不执行执行器、不写复核事件；
  · `GET /api/tasks/{id}/verifications`（直接调处理函数）：404 / 正常返回。
================================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def pack():
    from app.packs.loader import assert_valid_pack, load_pack
    from app.packs.runtime import get_active_pack

    try:
        return assert_valid_pack(load_pack(get_active_pack().root))
    except Exception:
        return get_active_pack()


def _json(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _make_task(*, status: str = "EXECUTING") -> str:
    from app.agent.tasks import repo

    return repo.create_task(
        title="复核测试任务",
        goal="验证执行后复核",
        employee_id="maintenance_engineer",
        source="test",
        created_by="tester",
        status=status,
    )


def _task_status(task_id: str) -> str:
    from app.agent.tasks import repo

    return (repo.get_task(task_id) or {}).get("status") or ""


def _insert_work_order(status: str = "open") -> int:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        cur = conn.execute(
            "INSERT INTO work_order.work_orders"
            "(device_ref, asset_no, type, priority, status, description, created_at) "
            "VALUES ('M-1001', 'EQ-0001', 'corrective', 'high', ?, '复核测试工单', now()) "
            "RETURNING id",
            (status,),
        )
        row = cur.fetchone()
        conn.commit()
        return int(row[0])
    finally:
        conn.close()


def _insert_alarm(status: str = "active") -> int:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        cur = conn.execute(
            "INSERT INTO scada.alarms"
            "(alarm_time, device_key, point_code, alarm_code, severity, message, status) "
            "VALUES (now(), 'M-1001', 'EQ-0001-TEMP', 'OVER_TEMP', 'critical', "
            "'复核测试报警', ?) RETURNING id",
            (status,),
        )
        row = cur.fetchone()
        conn.commit()
        return int(row[0])
    finally:
        conn.close()


def _set_state(asset_no: str, state: str) -> None:
    from app.data import state as state_mod

    state_mod.set_device_state(asset_no, state, last_command_id="test")


# ============================================================
# 1. run_post_check 的四种 verdict
# ============================================================


class TestRunPostCheckVerdicts:
    def test_ok_when_actual_matches_expected_equipment_state(self, pack):
        from app.agent.validation import post_check

        _set_state("EQ-PC-OK", "maintenance")
        out = post_check.run_post_check(
            "shutdown_for_maintenance",
            params={"asset_no": "EQ-PC-OK"},
            pack=pack,
            record=False,
        )
        assert out["verdict"] == post_check.VERDICT_OK
        assert out["expected"] == {"equipment.state": "maintenance"}
        assert out["actual"] == {"equipment.state": "maintenance"}
        assert out["event_id"] is None, "record=False 不应写复核事件"

    def test_mismatch_when_actual_differs(self, pack):
        from app.agent.validation import post_check

        _set_state("EQ-PC-BAD", "running")
        out = post_check.run_post_check(
            "shutdown_for_maintenance",
            params={"asset_no": "EQ-PC-BAD"},
            pack=pack,
            record=False,
        )
        assert out["verdict"] == post_check.VERDICT_MISMATCH
        assert out["expected"] == {"equipment.state": "maintenance"}
        assert out["actual"] == {"equipment.state": "running"}
        assert out["reason"] == post_check.VERIFICATION_FAILED_TAG

    def test_unverified_when_actual_state_is_missing(self, pack):
        from app.agent.validation import post_check

        out = post_check.run_post_check(
            "shutdown_for_maintenance",
            params={"asset_no": "EQ-PC-NO-ROW"},
            pack=pack,
            record=False,
        )
        assert out["verdict"] == post_check.VERDICT_UNVERIFIED
        assert out["actual"] == {"equipment.state": None}
        assert out["reason"] == "", "unverified 不冒充失败也不冒充通过"

    def test_work_order_scope_reads_real_status(self, pack):
        from app.agent.validation import post_check

        wid_open = _insert_work_order("open")
        out_open = post_check.run_post_check(
            "create_work_order", params={"work_order_id": wid_open}, pack=pack, record=False
        )
        assert out_open["verdict"] == post_check.VERDICT_OK
        assert out_open["actual"] == {"work_order.state": "open"}

        wid_pending = _insert_work_order("in_progress")
        out_pending = post_check.run_post_check(
            "close_work_order", params={"work_order_id": wid_pending}, pack=pack, record=False
        )
        assert out_pending["verdict"] == post_check.VERDICT_MISMATCH
        assert out_pending["actual"] == {"work_order.state": "in_progress"}

    def test_alarm_scope_reads_real_status(self, pack):
        from app.agent.validation import post_check

        # 复核是**只读比对**（不替动作假装已生效）：状态已是 acknowledged ⇒ ok
        aid = _insert_alarm("acknowledged")
        out = post_check.run_post_check(
            "acknowledge_alarm", params={"alarm_id": aid}, pack=pack, record=False
        )
        assert out["verdict"] == post_check.VERDICT_OK
        assert out["actual"] == {"alarm.state": "acknowledged"}

        # 实际状态还是 active ⇒ mismatch
        aid2 = _insert_alarm("active")
        out2 = post_check.run_post_check(
            "acknowledge_alarm", params={"alarm_id": aid2}, pack=pack, record=False
        )
        assert out2["verdict"] == post_check.VERDICT_MISMATCH
        assert out2["actual"] == {"alarm.state": "active"}

    def test_work_order_id_can_come_from_result_payload(self, pack):
        from app.agent.validation import post_check

        wid = _insert_work_order("open")
        out = post_check.run_post_check(
            "create_work_order",
            result_text=json.dumps({"work_order_id": wid}),
            pack=pack,
            record=False,
        )
        assert out["verdict"] == post_check.VERDICT_OK

    def test_unknown_contract_action_is_skipped(self, pack):
        from app.agent.validation import post_check

        out = post_check.run_post_check("not_a_declared_action", pack=pack, record=False)
        assert out["verdict"] == post_check.VERDICT_SKIPPED
        assert out["event_id"] is None

    def test_action_without_state_effect_is_skipped(self, pack):
        from app.agent.validation import post_check

        fake_action = SimpleNamespace(id="noop_action", scope="equipment", effects={"note": "x"})
        fake_contract = SimpleNamespace(action=lambda aid: fake_action if aid == "noop_action" else None)
        out = post_check.run_post_check(
            "noop_action", contract=fake_contract, pack=pack, record=False
        )
        assert out["verdict"] == post_check.VERDICT_SKIPPED
        assert out["expected"] == {"note": "x"}


# ============================================================
# 2. 复核事件落库 / 查询
# ============================================================


class TestVerificationEvents:
    def test_record_and_query_by_task_and_action(self):
        from app.agent.validation import post_check

        task_id = _make_task()
        first = post_check.record_verification_event(
            task_id=task_id,
            action_id="101",
            expected={"equipment.state": "maintenance"},
            actual={"equipment.state": "maintenance"},
            verdict=post_check.VERDICT_OK,
        )
        second = post_check.record_verification_event(
            task_id=task_id,
            action_id="102",
            expected={"work_order.state": "open"},
            actual={"work_order.state": "in_progress"},
            verdict=post_check.VERDICT_MISMATCH,
        )
        assert first > 0 and second > first

        rows = post_check.list_verifications(task_id=task_id)
        assert [r["id"] for r in rows] == [second, first], "按 id 倒序"
        assert rows[0]["verdict"] == post_check.VERDICT_MISMATCH
        assert rows[0]["action_id"] == "102"
        assert _json(rows[0]["expected"]) == {"work_order.state": "open"}
        assert rows[0]["at"]

        only_first = post_check.list_verifications(task_id=task_id, action_id="101")
        assert len(only_first) == 1 and only_first[0]["id"] == first
        assert post_check.list_verifications(task_id="task_other") == []

        latest = post_check.latest_verification(102)
        assert latest is not None and latest["id"] == second
        assert post_check.latest_verification(999999) is None

    def test_recorded_by_run_post_check_when_record_enabled(self, pack):
        from app.agent.validation import post_check

        task_id = _make_task()
        _set_state("EQ-PC-REC", "maintenance")
        out = post_check.run_post_check(
            "shutdown_for_maintenance",
            action_row_id=555,
            task_id=task_id,
            params={"asset_no": "EQ-PC-REC"},
            pack=pack,
            record=True,
        )
        assert out["verdict"] == post_check.VERDICT_OK
        assert out["event_id"]
        rows = post_check.list_verifications(task_id=task_id)
        assert len(rows) == 1
        assert rows[0]["id"] == out["event_id"]
        assert rows[0]["action_id"] == "555"
        assert rows[0]["verdict"] == post_check.VERDICT_OK

    def test_mismatch_recorded_makes_task_failed(self, pack):
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")
        _set_state("EQ-PC-MIS", "running")
        out = post_check.run_post_check(
            "shutdown_for_maintenance",
            action_row_id=777,
            task_id=task_id,
            params={"asset_no": "EQ-PC-MIS"},
            pack=pack,
            record=True,
        )
        assert out["verdict"] == post_check.VERDICT_MISMATCH
        assert out["event_id"]
        assert _task_status(task_id) == "FAILED"


# ============================================================
# 3. 任务升级只做合法迁移
# ============================================================


class TestEscalateTask:
    def test_executing_task_escalates_to_failed(self):
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")
        assert post_check.escalate_task(task_id, "verification: failed") is True
        assert _task_status(task_id) == "FAILED"

    def test_pending_task_is_not_escalated(self):
        from app.agent.validation import post_check

        task_id = _make_task(status="PENDING")
        assert post_check.escalate_task(task_id, "verification: failed") is False
        assert _task_status(task_id) == "PENDING", "PENDING → FAILED 不是合法迁移"

    def test_verifying_and_waiting_approval_escalate(self):
        from app.agent.validation import post_check

        for status in ("VERIFYING", "WAITING_APPROVAL"):
            task_id = _make_task(status=status)
            assert post_check.escalate_task(task_id, "verification: failed") is True
            assert _task_status(task_id) == "FAILED"

    def test_terminal_and_missing_tasks_are_not_escalated(self):
        from app.agent.validation import post_check

        done_id = _make_task(status="DONE")
        assert post_check.escalate_task(done_id, "x") is False
        assert _task_status(done_id) == "DONE"
        assert post_check.escalate_task("task_does_not_exist", "x") is False


# ============================================================
# 4. 崩溃恢复对账（reconcile_verifications）
# ============================================================


def _insert_executed_action(
    task_id: str, *, tool_name: str, args: dict, result_text: str = "ok", key: str
) -> int:
    from app.agent.tasks import repo

    return repo.insert_action(
        task_id=task_id,
        tool_name=tool_name,
        idempotency_key=key,
        risk_level="WRITE",
        args_json=json.dumps(args, ensure_ascii=False),
        result_json=json.dumps({"text": result_text}, ensure_ascii=False),
        status="EXECUTED",
    )


class TestReconcileVerifications:
    def test_backfills_missing_event_and_is_idempotent(self, pack):
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")
        _set_state("EQ-PC-RECON", "maintenance")
        action_row = _insert_executed_action(
            task_id,
            tool_name="mcp_work_order_ops_shutdown_for_maintenance",
            args={"asset_no": "EQ-PC-RECON"},
            key="recon-key-1",
        )

        first = post_check.reconcile_verifications(task_id=task_id, pack=pack)
        assert first["checked"] == 1
        assert first["ok"] == 1
        rows = post_check.list_verifications(task_id=task_id)
        assert len(rows) == 1
        assert rows[0]["action_id"] == str(action_row)
        assert rows[0]["verdict"] == post_check.VERDICT_OK
        assert _task_status(task_id) == "EXECUTING"

        second = post_check.reconcile_verifications(task_id=task_id, pack=pack)
        assert second["checked"] == 0, "已有复核事件的动作不应重跑"
        assert len(post_check.list_verifications(task_id=task_id)) == 1

    def test_reconcile_mismatch_escalates_task(self, pack):
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")
        _set_state("EQ-PC-RECON-BAD", "running")
        _insert_executed_action(
            task_id,
            tool_name="mcp_work_order_ops_shutdown_for_maintenance",
            args={"asset_no": "EQ-PC-RECON-BAD"},
            key="recon-key-bad",
        )
        summary = post_check.reconcile_verifications(task_id=task_id, pack=pack)
        assert summary["checked"] == 1
        assert summary["mismatch"] == 1
        assert _task_status(task_id) == "FAILED"

    def test_reconcile_unknown_tool_records_skipped(self, pack):
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")
        row = _insert_executed_action(
            task_id, tool_name="mcp_unknown_server_totally_unknown", args={}, key="recon-key-unk"
        )
        summary = post_check.reconcile_verifications(task_id=task_id, pack=pack)
        assert summary["checked"] == 1
        assert summary["skipped"] == 1
        rows = post_check.list_verifications(task_id=task_id)
        assert len(rows) == 1
        assert rows[0]["action_id"] == str(row)
        assert rows[0]["verdict"] == post_check.VERDICT_SKIPPED

    def test_reconcile_scoped_to_task_id(self, pack):
        from app.agent.validation import post_check

        t1 = _make_task(status="EXECUTING")
        t2 = _make_task(status="EXECUTING")
        _set_state("EQ-PC-SCOPE-1", "maintenance")
        _set_state("EQ-PC-SCOPE-2", "maintenance")
        _insert_executed_action(
            t1,
            tool_name="mcp_work_order_ops_shutdown_for_maintenance",
            args={"asset_no": "EQ-PC-SCOPE-1"},
            key="recon-scope-1",
        )
        _insert_executed_action(
            t2,
            tool_name="mcp_work_order_ops_shutdown_for_maintenance",
            args={"asset_no": "EQ-PC-SCOPE-2"},
            key="recon-scope-2",
        )
        summary = post_check.reconcile_verifications(task_id=t1, pack=pack)
        assert summary["checked"] == 1
        assert len(post_check.list_verifications(task_id=t1)) == 1
        assert post_check.list_verifications(task_id=t2) == []


# ============================================================
# 5. ActionBus 集成（可注入 gate 替身，复核走真实契约/状态）
# ============================================================


def _bus_with_gate(gate, executor=None):
    from app.agent.actions.bus import ActionBus

    calls: list[tuple[str, dict]] = []

    def _exec(tool_name: str, args: dict) -> str:
        calls.append((tool_name, dict(args)))
        if executor is not None:
            return executor(tool_name, args)
        return "ok"

    bus = ActionBus(executor=_exec, gate=gate)
    return bus, calls


class TestActionBusPostCheckIntegration:
    def test_ok_path_records_event_and_attaches_verdict(self, pack):
        from app.agent.actions.bus import ActionRequest
        from app.agent.validation.action_gate import GateDecision, STATUS_OK
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")

        def _executor(tool_name: str, args: dict) -> str:
            _set_state(args["asset_no"], "maintenance")
            return json.dumps({"asset_no": args["asset_no"], "state": "maintenance"})

        bus, calls = _bus_with_gate(
            lambda action_id, args: GateDecision(
                allowed=True, status=STATUS_OK, action_id=action_id
            ),
            executor=_executor,
        )
        req = ActionRequest(
            task_id=task_id,
            tool_name="shutdown_for_maintenance",
            args={"asset_no": "EQ-PC-BUS-OK"},
            step_index=0,
            declared_risk="WRITE",
            requested_by="u1",
            task_status="EXECUTING",
            action_id="shutdown_for_maintenance",
            permission="equipment:operate",
            permissions=("equipment:operate",),
        )
        outcome = bus.invoke(req)
        assert outcome.status == "EXECUTED"
        assert outcome.executed is True
        assert outcome.verification == "ok"
        assert outcome.error is None
        assert len(calls) == 1
        assert _task_status(task_id) == "EXECUTING"

        rows = post_check.list_verifications(task_id=task_id)
        assert len(rows) == 1
        assert rows[0]["action_id"] == str(outcome.action_id)
        assert rows[0]["verdict"] == post_check.VERDICT_OK
        assert _json(rows[0]["expected"]) == {"equipment.state": "maintenance"}

    def test_mismatch_path_marks_task_failed_and_records_event(self, pack):
        from app.agent.actions.bus import ActionRequest
        from app.agent.validation.action_gate import GateDecision, STATUS_OK
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")
        _set_state("EQ-PC-BUS-BAD", "running")

        bus, _ = _bus_with_gate(
            lambda action_id, args: GateDecision(
                allowed=True, status=STATUS_OK, action_id=action_id
            ),
            executor=lambda tool_name, args: "executed-but-state-unchanged",
        )
        req = ActionRequest(
            task_id=task_id,
            tool_name="shutdown_for_maintenance",
            args={"asset_no": "EQ-PC-BUS-BAD"},
            step_index=0,
            declared_risk="WRITE",
            requested_by="u1",
            task_status="EXECUTING",
            action_id="shutdown_for_maintenance",
            permission="equipment:operate",
            permissions=("equipment:operate",),
        )
        outcome = bus.invoke(req)
        assert outcome.status == "EXECUTED"
        assert outcome.verification == "mismatch"
        assert outcome.error and post_check.VERIFICATION_FAILED_TAG in outcome.error
        assert _task_status(task_id) == "FAILED"

        rows = post_check.list_verifications(task_id=task_id)
        assert len(rows) == 1
        assert rows[0]["verdict"] == post_check.VERDICT_MISMATCH
        assert _json(rows[0]["actual"]) == {"equipment.state": "running"}

    def test_domain_gate_denied_skips_execution_and_verification(self):
        from app.agent.actions.bus import ActionRequest
        from app.agent.validation.action_gate import GateDecision, STATUS_DENIED
        from app.agent.validation import post_check

        task_id = _make_task(status="EXECUTING")
        bus, calls = _bus_with_gate(
            lambda action_id, args: GateDecision(
                allowed=False,
                status=STATUS_DENIED,
                reason="domain:over_temp_shutdown (约束 over_temp_shutdown, 证据 EQ-SOP-001 §1.2)",
                action_id=action_id,
                violated=("over_temp_shutdown",),
            )
        )
        req = ActionRequest(
            task_id=task_id,
            tool_name="set_load",
            args={"asset_no": "EQ-PC-BUS-DENY"},
            step_index=0,
            declared_risk="WRITE",
            requested_by="u1",
            task_status="EXECUTING",
            action_id="set_load",
            permission="equipment:operate",
            permissions=("equipment:operate",),
        )
        outcome = bus.invoke(req)
        assert outcome.status == "DENIED"
        assert outcome.executed is False
        assert "domain:over_temp_shutdown" in outcome.reason
        assert calls == [], "领域闸拒绝后绝不能再调执行器"
        assert outcome.verification == ""
        assert post_check.list_verifications(task_id=task_id) == []
        assert _task_status(task_id) == "EXECUTING", "拒绝不是复核不符，不应升级任务"

    def test_interlock_status_is_distinct_from_denied(self):
        from app.agent.actions.bus import STATUS_INTERLOCKED, ActionRequest
        from app.agent.validation.action_gate import GateDecision, STATUS_INTERLOCKED as IL

        task_id = _make_task(status="EXECUTING")
        bus, calls = _bus_with_gate(
            lambda action_id, args: GateDecision(
                allowed=False,
                status=IL,
                reason="interlock:over_temperature_lockout temperature_c=191.85>180",
                action_id=action_id,
                violated=("over_temperature_lockout",),
            )
        )
        req = ActionRequest(
            task_id=task_id,
            tool_name="set_load",
            args={"asset_no": "EQ-PC-BUS-IL"},
            step_index=0,
            declared_risk="WRITE",
            requested_by="u1",
            task_status="EXECUTING",
            action_id="set_load",
            permission="equipment:operate",
            permissions=("equipment:operate",),
        )
        outcome = bus.invoke(req)
        assert STATUS_INTERLOCKED == "INTERLOCKED"
        assert outcome.status == STATUS_INTERLOCKED
        assert outcome.executed is False
        assert calls == []


# ============================================================
# 6. API：GET /api/tasks/{task_id}/verifications
# ============================================================


class TestTaskVerificationsEndpoint:
    def test_missing_task_returns_404(self):
        from fastapi import HTTPException

        from app.modules.tasks import router as tasks_api

        with pytest.raises(HTTPException) as exc:
            tasks_api.get_task_verifications("task_missing_xyz", user=None)
        assert exc.value.status_code == 404

    def test_returns_events_newest_first(self):
        from app.agent.validation import post_check
        from app.modules.tasks import router as tasks_api

        task_id = _make_task(status="EXECUTING")
        first = post_check.record_verification_event(
            task_id=task_id,
            action_id="1",
            expected={"equipment.state": "maintenance"},
            actual={"equipment.state": "maintenance"},
            verdict="ok",
        )
        second = post_check.record_verification_event(
            task_id=task_id,
            action_id="2",
            expected={"equipment.state": "maintenance"},
            actual={"equipment.state": "running"},
            verdict="mismatch",
        )
        payload = tasks_api.get_task_verifications(task_id, user=None)
        assert payload["total"] == 2
        assert [v["id"] for v in payload["verifications"]] == [second, first]
        assert payload["verifications"][0]["verdict"] == "mismatch"
        assert payload["verifications"][1]["verdict"] == "ok"

    def test_empty_task_returns_zero_total(self):
        from app.modules.tasks import router as tasks_api

        task_id = _make_task(status="PENDING")
        payload = tasks_api.get_task_verifications(task_id, user=None)
        assert payload == {"verifications": [], "total": 0}
