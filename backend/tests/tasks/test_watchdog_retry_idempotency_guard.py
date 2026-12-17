"""
============================================================
守卫: 看门狗重试血缘的**跨任务幂等**（批次 B0-2）
============================================================

问题（AI 应用工程师 差距表②-9 / 增量规约 V2-5「幂等键必须跨重试血缘稳定」）:
  幂等键原本含 task_id ⇒ 看门狗判杀卡死任务后新建的**重试子任务**是新
  task_id ⇒ 父任务**已经执行过**的 WRITE / EXTERNAL 动作会被子任务**再执行
  一次** ⇒ "判杀 + 重试"造出重复工单 / 重复提交。

修法: 让**整条重试血缘共享同一个幂等命名空间**（取血缘根任务 id）⇒
  子任务的同名同参动作命中父任务那一行 ⇒ 重放 ⇒ 不重复动手脚。

守的不变量:
  I1  ⭐ 开关**关闭**时行为与现状**逐字一致**: 父任务做过的动作, 重试子任务
      **仍会再做一次**（这是现状, 本批不许悄悄改掉它）。
  I2  ⭐ 开关**打开**时: 重试子任务**不再重复执行**父任务的 WRITE 动作,
      而是**重放**父任务那一行的存储结果。
  I3  READ 动作**不跨血缘去重**（读没有副作用; 去重反而会让子任务拿不到新数据）。
  I4  血缘是**整条链**共享一个命名空间（孙任务也不重复执行）。
  I5  同一 task_id 的重复动作仍然被拒（既有语义不变）。

⚠️ 开关纪律: 每个用例都用 `settings_store.set_switch` 写开关
  （**不直接写库** —— `is_switch_enabled` 有 5s TTL 缓存, 直接写库会读到
  旧值 ⇒ 假绿), 且 autouse fixture 每个用例先 `reset_for_tests()`。
============================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app import settings_store
    from app.agent.tasks import repo

    repo.ensure_schema()
    settings_store.reset_for_tests()
    yield
    settings_store.invalidate_switch_cache()


class _Recorder:
    """记录被调了几次的假执行器。"""

    def __init__(self, result="ok"):
        self.calls: list[tuple[str, dict]] = []
        self.result = result

    def __call__(self, tool_name, args):
        self.calls.append((tool_name, dict(args)))
        return self.result


def _task(*, source="manual", parent_task_id=None):
    from app.agent.tasks import repo

    return repo.create_task(
        title="报销差旅",
        goal="提交差旅报销",
        employee_id="hr_assistant",
        source=source,
        created_by="u1",
        parent_task_id=parent_task_id,
    )


def _req(task_id, **over):
    from app.agent.actions.bus import ActionRequest

    kw = {
        "task_id": task_id,
        "step_index": 0,
        "server_id": "ext_hr",
        "tool_name": "create_ticket",
        "args": {"amount": 100},
        "declared_risk": "WRITE",
        "action_id": "create_ticket",
        "requested_by": "u1",
        "task_status": "EXECUTING",
    }
    kw.update(over)
    return ActionRequest(**kw)


def _stub_gate(action_id, args):
    from app.agent.validation.action_gate import GateDecision

    return GateDecision(allowed=True, status="OK", reason="stub", action_id=str(action_id))


def _bus(recorder):
    from app.agent.actions.bus import ActionBus

    return ActionBus(executor=recorder, gate=_stub_gate)


# ---------------------------------------------------------------- I1
def test_watchdog_switch_off_keeps_cross_task_execution_unchanged():
    """I1: 开关关闭 ⇒ 父任务做过的动作, 重试子任务**仍然再做一次**。

    ⭐ 这是「开关关闭时行为与现状逐字一致」的**行为级**证据: 不是比对日志,
       是比对**执行器被调了几次**。
    """
    from app import settings_store

    settings_store.set_switch("super_agent.watchdog", False)
    parent = _task()
    child = _task(source="watchdog_retry", parent_task_id=parent)

    rec = _Recorder()
    bus = _bus(rec)
    bus.invoke(_req(parent))
    out = bus.invoke(_req(child))

    assert len(rec.calls) == 2, (
        f"开关关闭时执行器被调了 {len(rec.calls)} 次 —— "
        "开关关闭的行为必须与现状逐字一致(现状是子任务会再做一次)"
    )
    assert out.executed is True
    assert out.replayed is False


# ---------------------------------------------------------------- I2
def test_watchdog_retry_child_does_not_reexecute_parent_write_action():
    """I2: 开关打开 ⇒ 重试子任务**不重复执行**父任务的 WRITE 动作, 而是重放。"""
    from app import settings_store
    from app.agent.tasks import repo

    settings_store.set_switch("super_agent.watchdog", True)
    parent = _task()
    child = _task(source="watchdog_retry", parent_task_id=parent)

    rec = _Recorder(result="工单已建 #42")
    bus = _bus(rec)
    first = bus.invoke(_req(parent))
    second = bus.invoke(_req(child))

    assert len(rec.calls) == 1, (
        f"执行器被调了 {len(rec.calls)} 次 —— 重试子任务又动手了(重复副作用)"
    )
    assert first.executed is True
    assert second.executed is False, "重放不等于执行"
    assert second.replayed is True
    assert second.result == "工单已建 #42", "重放必须返回**存储的结果**, 不是空串"
    # 一个副作用 ⇒ 一行审计: 子任务不另起一行(行挂在父任务名下)
    assert len(repo.list_actions(child)) == 0, "重放不该再造一行审计"
    assert len(repo.list_actions(parent)) == 1


# ---------------------------------------------------------------- I3
def test_read_actions_are_not_deduplicated_across_lineage():
    """I3: READ 动作**不跨血缘去重**（读没有副作用, 去重会让子任务读不到新数据）。"""
    from app import settings_store

    settings_store.set_switch("super_agent.watchdog", True)
    parent = _task()
    child = _task(source="watchdog_retry", parent_task_id=parent)

    rec = _Recorder(result="员工档案已读")
    bus = _bus(rec)
    bus.invoke(_req(parent, declared_risk="READ"))
    out = bus.invoke(_req(child, declared_risk="READ"))

    assert len(rec.calls) == 2, (
        f"READ 被跨血缘去重了(执行器只调了 {len(rec.calls)} 次) —— "
        "只读动作不该被幂等命名空间牵连"
    )
    assert out.executed is True
    assert out.replayed is False


# ---------------------------------------------------------------- I4
def test_whole_retry_chain_shares_one_idempotency_namespace():
    """I4: 血缘是**整条链**共享一个命名空间 —— 孙任务也不重复执行。"""
    from app import settings_store

    settings_store.set_switch("super_agent.watchdog", True)
    parent = _task()
    child = _task(source="watchdog_retry", parent_task_id=parent)
    grandchild = _task(source="watchdog_retry", parent_task_id=child)

    rec = _Recorder(result="工单已建 #42")
    bus = _bus(rec)
    bus.invoke(_req(parent))
    bus.invoke(_req(child))
    out = bus.invoke(_req(grandchild))

    assert len(rec.calls) == 1, (
        f"孙任务又执行了一次(执行器共被调 {len(rec.calls)} 次) —— "
        "命名空间必须沿整条血缘共享, 不能只共享一层"
    )
    assert out.replayed is True


# ---------------------------------------------------------------- I5
def test_same_task_idempotency_is_unchanged_when_lineage_scope_is_on():
    """I5: 同一 task_id 的重复动作仍然被拒, 且**键仍按它自己的 task_id 算**。

    ⭐ 后半句是本条的**承重**部分: 血缘改动只该影响"有血缘的任务" ⇒
      普通任务(没有 parent)的幂等键必须**一字不变** —— 否则审计里
      "这条动作属于谁"就说不清了。
    """
    from app import settings_store
    from app.agent.actions.bus import idempotency_key_for
    from app.agent.tasks import repo

    settings_store.set_switch("super_agent.watchdog", True)
    tid = _task()

    rec = _Recorder()
    bus = _bus(rec)
    first = bus.invoke(_req(tid))
    second = bus.invoke(_req(tid))

    assert len(rec.calls) == 1, "同一 task_id 的重复动作被执行了两次"
    assert first.executed is True
    assert second.executed is False
    assert second.replayed is True

    rows = repo.list_actions(tid)
    assert len(rows) == 1
    assert rows[0]["idempotency_key"] == idempotency_key_for(
        task_id=tid, step_index=0, tool_name="create_ticket", args={"amount": 100}
    ), (
        "无血缘任务的幂等键不再按它自己的 task_id 计算 —— "
        "血缘机制不许改普通任务的键"
    )
