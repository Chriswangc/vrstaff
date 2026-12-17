"""
================================================================
测试: 动作账本的 executed_at 必须**说实话**（批次 8-F · D-10）
================================================================

守的不变量:
  **"这条动作到底执行过没有"** —— 审计账本必须在这一格上如实反映。

背景 (2026-10-29 批次 8-F 浏览器级走查实测):
  浏览器级用例断言"批之前动作真的没执行", 读回动作账本时发现 ——
  一条状态是 PENDING_APPROVAL(等人批)的动作, `executed_at` **有值**。

  根因: `repo.insert_action` 无条件写 `executed_at = now()`。

  后果有两层:
    ① **审计说谎**: "这件事到底发生没发生"正是审批闸存在的理由,
       而账本恰恰在**还没批**的时候就给了一个假的执行时间。
       事后查账的人看到"执行时间: 17:55", 会以为动作已经动过了。
    ② **死代码**: 本文件同源的 `list_actions_by_employee` 里那段
       `COALESCE(a.executed_at, a.created_at)` 与它的注释
       ("未执行的(PENDING_APPROVAL 那些)executed_at 为空, 排到最后")
       **就是为这个不变量写的** —— executed_at 永远非空 ⇒
       那段 COALESCE 从来没起过作用。

  ⚠️ 与 D-9(文档口径漂移)同族, 但更严重: 那次是**注释**与代码分家,
     这次是**注释说了对的、代码做错了的** —— 而"对的那句"正是被实现的
     那句, 所以它一直在被代码悄悄推翻。

本文件守的不变量:
  E1  待审批的动作 executed_at 为空(它没跑过执行器)
  E2  被状态闸/风险闸拦下的动作 executed_at 也为空(它没跑过执行器)
  E3  低风险动作(入库即 EXECUTED)executed_at **非空**
  E4  审批通过后真正执行的动作 executed_at 非空(finish_action 补的)
  E5  **反向不变式**: 任何"没到过执行器"的状态都不带执行时间
  E6  排序口径: 未执行的动作排最后(那段 COALESCE 真的生效了)
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _repo(tmp_db_path):
    from app.agent.tasks import repo

    repo.ensure_schema()
    return repo


def _task(repo, employee_id="hr_assistant", created_by="u1"):
    return repo.create_task(
        title="执行时间口径探针",
        employee_id=employee_id,
        source="manual",
        created_by=created_by,
    )


def _stub_gate(action_id, args):
    """领域校验闸替身：本文件只验 executed_at 账本事实，不验领域规则。"""
    from app.agent.validation.action_gate import GateDecision

    return GateDecision(allowed=True, status="OK", reason="stub", action_id=str(action_id))


def _invoke(
    repo,
    task_id,
    *,
    risk,
    args,
    tool="probe_tool",
    server="ext_probe",
    task_status="EXECUTING",
    approved_by=None,
):
    """走一次动作总线, 返回 outcome。"""
    from app.agent.actions.bus import ActionBus, ActionRequest

    bus = ActionBus(executor=lambda t, a: "OK-1", gate=_stub_gate)
    out = bus.invoke(
        ActionRequest(
            task_id=task_id,
            tool_name=tool,
            args=args,
            server_id=server,
            declared_risk=risk,
            action_id="probe_action",
            requested_by="u1",
            task_status=task_status,
            approved_by=approved_by,
        )
    )
    return out


# ============================================================
# E1 / E5: 没到过执行器的状态, 一律不带执行时间
# ============================================================


def test_pending_approval_action_has_no_executed_at(tmp_db_path):
    """E1: 待审批的动作**没有**执行时间 —— 它还没跑过执行器。"""
    repo = _repo(tmp_db_path)
    tid = _task(repo)
    out = _invoke(repo, tid, risk="DESTRUCTIVE", args={"amount": 100})
    assert out.needs_approval is True

    row = repo.get_action(out.action_id)
    assert row["status"] == "PENDING_APPROVAL"
    assert row["executed_at"] is None, (
        "待审批的动作带着执行时间 —— 账本在'这件事发生没发生'这一格上说谎"
    )


def test_denied_action_has_no_executed_at(tmp_db_path):
    """E2: 被状态闸拦下的动作(DENIED)也没跑过执行器 ⇒ 没有执行时间。"""
    repo = _repo(tmp_db_path)
    tid = _task(repo)
    # 任务已终态 ⇒ 总线的状态闸直接 DENIED(它压根没进执行器)
    out = _invoke(repo, tid, risk="READ", args={"amount": 1}, task_status="DONE")
    assert out.status == "DENIED"

    row = repo.get_action(out.action_id)
    assert row["executed_at"] is None, "被拦下的动作不该带执行时间 —— 它根本没跑"


def test_rejected_action_has_no_executed_at(tmp_db_path):
    """E2b: 被风险闸(自审批)拦下的动作也没跑过执行器 ⇒ 没有执行时间。"""
    repo = _repo(tmp_db_path)
    tid = _task(repo)
    # 审批人 == 发起人 ⇒ 风险闸判自审批 ⇒ REJECTED(没进执行器)
    out = _invoke(
        repo,
        tid,
        risk="DESTRUCTIVE",
        args={"amount": 5},
        approved_by="u1",
    )
    assert out.status == "REJECTED"

    row = repo.get_action(out.action_id)
    assert row["executed_at"] is None, "被拒的动作不该带执行时间 —— 它根本没跑"


def test_rejected_action_has_no_executed_at_after_the_approval_is_rejected(tmp_db_path):
    """E2c: 走完整的"拒绝"路径 ⇒ 动作落 REJECTED 且**没有**执行时间。

    ⭐ 这是 D-10 的另一半: `finish_action` 以前无条件盖执行时间,
    于是"被拒的动作"在账本里看起来执行过 —— 而"它没执行"
    恰恰是拒绝这条路径要证明的事。
    """
    from app.agent.actions.resume import resume_after_decision

    repo = _repo(tmp_db_path)
    tid = _task(repo)
    out = _invoke(repo, tid, risk="DESTRUCTIVE", args={"amount": 11})
    assert out.needs_approval is True

    approval_id = repo.find_pending_approval_by_action(out.action_id)["id"]
    repo.decide_approval(approval_id, decided_by="boss", approve=False, note="不批")

    resume_after_decision(tid, actor="tester")

    row = repo.get_action(out.action_id)
    assert row["status"] == "REJECTED"
    assert row["executed_at"] is None, "被拒的动作不该有执行时间 —— 它根本没跑"


def test_no_action_row_claims_execution_without_reaching_the_executor(tmp_db_path):
    """E5: 反向不变式 —— 任何"没到过执行器"的状态都不带执行时间。

    ⭐ 这条是本文件最本质的一条: 它不关心具体是哪个状态, 只关心
      "账本说的执行时间"与"动作真的跑过"必须一致。
    """
    repo = _repo(tmp_db_path)
    tid = _task(repo)

    # 三种"没跑过执行器"的状态各来一条
    denied = _invoke(repo, tid, risk="READ", args={"n": 1}, task_status="DONE")
    assert denied.status == "DENIED"
    pending = _invoke(repo, tid, risk="DESTRUCTIVE", args={"n": 2}, tool="probe_tool2")
    assert pending.needs_approval is True
    rejected = _invoke(
        repo,
        tid,
        risk="DESTRUCTIVE",
        args={"n": 3},
        tool="probe_tool3",
        approved_by="u1",
    )
    assert rejected.status == "REJECTED"

    for row in repo.list_actions(tid):
        assert row["executed_at"] is None, (
            f"状态 {row['status']} 的动作带着执行时间 {row['executed_at']!r} —— "
            "它没跑过执行器, 账本却说有执行时间"
        )


# ============================================================
# E3 / E4: 真的跑过的动作, 必须有执行时间
# ============================================================


def test_low_risk_action_is_executed_at_insert_and_has_executed_at(tmp_db_path):
    """E3: 低风险动作是**入库即 EXECUTED**(不走 finish_action) ⇒ 必须自带执行时间。

    ⭐ 这条是"别把 executed_at 一律清空"的护栏: 清空了它,
      低风险动作的执行时间就永远没了 —— 那是把一个谎换成另一个谎。
    """
    repo = _repo(tmp_db_path)
    tid = _task(repo)
    out = _invoke(repo, tid, risk="READ", args={"n": 9})
    assert out.status == "EXECUTED"

    row = repo.get_action(out.action_id)
    assert row["status"] == "EXECUTED"
    assert row["executed_at"], "入库即执行的动作必须有执行时间"


def test_approved_action_gets_executed_at_after_it_really_runs(tmp_db_path):
    """E4: 审批通过后真正执行 ⇒ 执行时间由 finish_action 补上。"""
    from app.agent.actions.bus import ActionBus, ActionRequest

    repo = _repo(tmp_db_path)
    tid = _task(repo)

    seen: list[str] = []
    bus = ActionBus(executor=lambda t, a: seen.append(t) or "OK-2", gate=_stub_gate)
    out = bus.invoke(
        ActionRequest(
            task_id=tid,
            tool_name="probe_tool",
            args={"amount": 7},
            server_id="ext_probe",
            declared_risk="DESTRUCTIVE",
            action_id="probe_action",
            requested_by="u1",
            task_status="EXECUTING",
        )
    )
    assert out.needs_approval is True
    action_id = out.action_id

    approval_id = repo.find_pending_approval_by_action(action_id)["id"]
    repo.decide_approval(approval_id, decided_by="boss", approve=True)

    # 重放 ⇒ 走审批恢复分支 ⇒ 真的执行
    bus.invoke(
        ActionRequest(
            task_id=tid,
            tool_name="probe_tool",
            args={"amount": 7},
            server_id="ext_probe",
            declared_risk="DESTRUCTIVE",
            action_id="probe_action",
            requested_by="u1",
            approved_by="boss",
            task_status="EXECUTING",
        )
    )
    assert seen, "审批通过后动作没有真的执行"

    row = repo.get_action(action_id)
    assert row["status"] == "EXECUTED"
    assert row["executed_at"], "真的执行过的动作必须有执行时间"


# ============================================================
# E6: 排序口径 —— 未执行的动作排最后
# ============================================================


def test_unexecuted_actions_sort_last_in_the_employee_action_list(tmp_db_path):
    """E6: `list_actions_by_employee` 的 COALESCE 排序**真的**生效。

    ⭐ 这条守的是 `list_actions_by_employee` 注释里那句话:
      "未执行的(PENDING_APPROVAL 那些)executed_at 为空, 排到最后" ——
      它以前是**死代码**(executed_at 永远非空), 现在才真的按它说的做。
    """
    repo = _repo(tmp_db_path)
    tid = _task(repo, employee_id="probe_employee")

    # 先造"没跑过"的, 再造"跑过"的 —— 后者的 executed_at 更晚 ⇒ 排前面
    pending = _invoke(repo, tid, risk="DESTRUCTIVE", args={"n": 1}, tool="probe_a")
    assert pending.needs_approval is True
    done = _invoke(repo, tid, risk="READ", args={"n": 2}, tool="probe_b")
    assert done.status == "EXECUTED"

    rows = repo.list_actions_by_employee("probe_employee")
    ids = [r["id"] for r in rows]
    assert done.action_id in ids and pending.action_id in ids
    assert ids.index(done.action_id) < ids.index(pending.action_id), (
        "没执行的动作没有排到最后 —— 那段 COALESCE 排序没生效"
    )
