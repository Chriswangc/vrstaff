"""
============================================================
守卫: 「开关全开 ≠ 看得见在跑」的**巡检链条**(批次 B3)
============================================================

问题(AI 应用工程师 差距表②-1 / §5.1):
  `TASK_SCHEDULER_ENABLED` 默认 False ⇒ 巡检协程不起 ⇒ 投机任务建出来
  之后**永远停在 PENDING**, 面板上却可能显示"投机在跑"。
  ⇒ 这条链条必须被钉成可执行断言, 而不是文档里的一句话。

链条(逐环):
  判据命中 → 建任务(PENDING) → mark_due(即刻到期)
           → 巡检轮 scan_due() 入队 → claim_next() 领走
           → execute_task() 推进状态(PENDING→PLANNING→…)

守的不变量:
  C1  ⭐ 投机任务建出来 = PENDING **且已到期**(due_at 有值)
      ⇒ "下一轮巡检就能取走"的前置成立
  C2  ⭐ 巡检跑一轮 ⇒ 投机任务**被取走**(队列行变成 CLAIMED)
      且巡检心跳落盘 ⇒ 面板能说"它在跑"
  C3  ⭐ 巡检没跑 ⇒ 投机任务停在 PENDING、队列里没有它、
      快照明确报"巡检没在跑"(blockers 非空) —— 不给假承诺
  C4  ⭐ 四个 super_agent 开关默认**全关**, TASK_SCHEDULER_ENABLED
      默认值**不改**(本批一个都不打开)

⚠️ 开关纪律: 用 `settings_store.set_switch` 写开关(不直接写库 ——
  `is_switch_enabled` 有 5s TTL 缓存, 直接写库会读到旧值 ⇒ 假绿)。
"""

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app import settings_store
    from app.tasks import queue as task_queue
    from app.tasks import repo, trigger_inbox

    repo.ensure_schema()
    task_queue.ensure_schema()
    trigger_inbox.ensure_schema()
    settings_store.reset_for_tests()
    yield
    settings_store.invalidate_switch_cache()


def _make_speculative_task(message: str = "打印服务器连不上, 报错 timeout") -> str:
    """真走判据建一条投机任务(开关必须开着)。"""
    from app import settings_store
    from app.agents import speculative

    settings_store.set_switch("super_agent.speculative", True)
    task_id = speculative.maybe_create_speculative_task(
        intent="troubleshoot",
        message=message,
        conversation_id="c-b3",
        created_by="u1",
    )
    assert task_id is not None, "判据命中却没建出任务 —— 前置坏了"
    return task_id


# ---------------------------------------------------------------- C1
def test_speculative_task_is_pending_and_due():
    """C1: 投机任务建出来 = PENDING 且已到期(下一轮巡检就能取走)。"""
    from app.tasks import repo

    task_id = _make_speculative_task()
    task = repo.get_task(task_id)
    assert task is not None
    assert task["status"] == "PENDING", f"投机任务不该一建好就非 PENDING: {task}"
    assert task["due_at"], "投机任务必须即刻到期(mark_due), 否则巡检永远取不走它"
    assert task["source"] == "speculative"


# ---------------------------------------------------------------- C2
def test_patrol_round_picks_up_speculative_task(monkeypatch):
    """C2: 巡检跑一轮 ⇒ 投机任务被取走, 且心跳落盘(面板能说'它在跑')。"""
    from app.tasks import patrol, runner
    from app.tasks import queue as task_queue

    task_id = _make_speculative_task()

    # ⚠️ 执行器替身: 真执行要跑图(LLM + 检索 + MCP 子进程) ⇒ 单测变集成测试。
    #   这里只验「巡检轮把任务取走了」这一环。
    claimed: list[str] = []

    async def _fake_execute(tid):
        claimed.append(tid)
        return {"task_id": tid, "status": "DONE"}

    monkeypatch.setattr(runner, "execute_task", _fake_execute)

    asyncio.run(runner.run_due_tasks())

    assert claimed == [task_id], f"巡检轮没有取走投机任务: {claimed}"
    queued = task_queue.list_queued(queue_status="CLAIMED")
    assert any(row["task_id"] == task_id for row in queued), (
        "队列里没有这条投机任务的 CLAIMED 行 —— 巡检没真正取走它"
    )
    status = patrol.status()
    assert status["last_patrol_at"], "巡检跑过了却读不到上次巡检时间"
    assert status["last_patrol_produced"] is True, "这一轮明明取走了任务, 却报成没产出"


# ---------------------------------------------------------------- C3
def test_without_patrol_task_stays_pending_and_snapshot_says_so(monkeypatch):
    """C3: 巡检没跑 ⇒ 任务停在 PENDING、队列里没有它、快照明说'巡检没在跑'。"""
    from app import settings_store
    from app.config import settings as cfg
    from app.tasks import patrol, repo
    from app.tasks import queue as task_queue

    task_id = _make_speculative_task()

    # 配置层没开 ⇒ 巡检协程不会起(模拟"没重启后端/没配 .env")
    original = cfg.TASK_SCHEDULER_ENABLED
    cfg.TASK_SCHEDULER_ENABLED = False
    try:
        status = patrol.status()
        assert status["scheduler_enabled"] is False
        assert status["running"] is False, "调度器没开却说巡检在跑 —— 面板给的是假承诺"
        assert status["blockers"], "机制开着而巡检没跑, 快照却没给阻塞原因"
    finally:
        cfg.TASK_SCHEDULER_ENABLED = original

    # 没有巡检 ⇒ 没有任何人取走它
    task = repo.get_task(task_id)
    assert task is not None and task["status"] == "PENDING", (
        f"巡检没跑, 投机任务却不在 PENDING: {task}"
    )
    assert not any(
        row["task_id"] == task_id for row in task_queue.list_queued(queue_status="QUEUED")
    ), "巡检没跑, 队列里却已有这条投机任务 —— 有人在别处入队了"
    # 开关确实是开着的(否则阻塞原因不该出现)
    assert settings_store.is_switch_enabled("super_agent.speculative") is True


# ---------------------------------------------------------------- C4
def test_switch_and_scheduler_defaults_unchanged():
    """C4: 四个开关默认全关; TASK_SCHEDULER_ENABLED 默认值不变。"""
    from app import settings_store
    from app.config import settings as cfg

    for key in (
        "super_agent.watchdog",
        "super_agent.trigger",
        "super_agent.speculative",
        "super_agent.context_budget",
    ):
        assert settings_store.is_switch_enabled(key) is False, f"{key} 的默认值被改了"
    assert cfg.SUPER_AGENT_SWITCH_DEFAULTS == {
        "super_agent.watchdog": False,
        "super_agent.trigger": False,
        "super_agent.speculative": False,
        "super_agent.context_budget": False,
    }
    assert cfg.TASK_SCHEDULER_ENABLED is False, "TASK_SCHEDULER_ENABLED 的默认值被改了"
