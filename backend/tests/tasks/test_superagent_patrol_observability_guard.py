"""
============================================================
守卫: 巡检状态的**可观测性**（批次 B0-1）
============================================================

问题（AI 应用工程师 差距表②-1 / 增量规约 V2-1）:
  四个 super-agent 开关的**共同前置**就是「巡检在跑」—— watchdog 扫描 /
  Trigger 二筛 / 投机执行全在巡检轮（`app/agent/tasks/runner.py:run_due_tasks`）
  里触发。⇒ 管理页把开关全打开而巡检没跑, 面板给的是**假承诺**。

修法: 观测端点的快照里回传**巡检维度**:
  · 巡检是否在跑（配置开 **且** 协程活着）
  · 上次巡检时间
  · 上次巡检有没有产出

守的不变量:
  P1  ⭐ 开关**全关**时, 巡检轮**不落任何心跳**（零写入）——
      本批纪律: 开关关闭时行为与现状逐字一致, 多一行写入就是多一行差异。
  P2  开关打开后, 巡检轮落心跳 ⇒ 快照能读出**上次巡检时间**。
  P3  快照如实报告「上次巡检**有没有产出**」（有产出 True / 空转 False）。
  P4  「巡检是否在跑」必须**同时**看配置与协程 ⇒ 只看一半会说谎。
  P5  有机制开着但巡检没跑 ⇒ 快照必须给出**阻塞原因**（前置未满足）。

⚠️ 开关纪律: 每个用例都用 `settings_store.set_switch` 写开关
  （**不直接写库** —— `is_switch_enabled` 有 5s TTL 缓存, 直接写库会读到
  旧值 ⇒ 假绿), 且 autouse fixture 每个用例先 `reset_for_tests()`。
============================================================
"""

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app import settings_store
    from app.agent.tasks import queue as task_queue
    from app.agent.tasks import repo

    repo.ensure_schema()
    task_queue.ensure_schema()
    settings_store.reset_for_tests()
    yield
    settings_store.invalidate_switch_cache()


def _run_patrol_round():
    """真跑一轮巡检（run_due_tasks）。

    ⚠️ 切片 3：巡检的实现从 `app/agent/tasks/runner.py`（单步执行路径，已删除）
      迁到 `app/agent/tasks/harness_patrol.py`（语义不变，执行换成 harness 多步）。
    """
    from app.agent.tasks import harness_patrol

    return asyncio.run(harness_patrol.run_due_tasks())


def _heartbeat_rows():
    """app_settings 表里的内部键行（巡检心跳应该只有一条）。

    ⚠️ 切片 5.3：app_settings 已随 settings_store 迁到 PG ⇒ 这里必须走
       适配层读**同一个库**；再连 SQLite 文件会读到"另一个世界的空表"。
    """
    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute("SELECT key FROM app_settings WHERE key LIKE 'internal.%'").fetchall()
    finally:
        conn.close()
    return [r[0] for r in rows]


# ---------------------------------------------------------------- P1
def test_all_switches_off_means_no_patrol_heartbeat_written():
    """P1: 开关全关 ⇒ 跑一轮巡检**不落心跳**（零写入）。"""
    from app import settings_store

    # ⭐ 开关清单**从配置取**（唯一定义处 `SUPER_AGENT_SWITCH_KEYS`）——
    #   手抄一份名单会随开关退役悄悄过期（切片 1 摘了 speculative、
    #   切片 3 摘了 trigger ⇒ 手抄的名单里那两个键已经是**零读者**了）。
    from app.config import settings as cfg
    from app.agent.tasks import patrol

    for key in cfg.SUPER_AGENT_SWITCH_KEYS:
        settings_store.set_switch(key, False)

    _run_patrol_round()

    assert _heartbeat_rows() == [], (
        f"开关全关时落下了内部键行: {_heartbeat_rows()} —— "
        "开关关闭必须与现状逐字一致(零写入)"
    )
    assert patrol.status()["last_patrol_at"] is None


# ---------------------------------------------------------------- P2
def test_patrol_round_with_switch_on_records_last_patrol_at():
    """P2: 开关打开 ⇒ 巡检轮落心跳 ⇒ 快照读得到上次巡检时间。"""
    from app import settings_store
    from app.agent.tasks import patrol

    settings_store.set_switch("super_agent.watchdog", True)

    _run_patrol_round()

    status = patrol.status()
    assert status["last_patrol_at"], "巡检跑过了却读不到上次巡检时间"
    assert status["last_patrol_at"] is not None


# ---------------------------------------------------------------- P3
def test_patrol_round_reports_produced_truthfully(monkeypatch):
    """P3: 上次巡检**有没有产出**要如实报告（有产出 True / 空转 False）。"""
    from app import settings_store
    from app.agent.tasks import harness_run, patrol

    settings_store.set_switch("super_agent.watchdog", True)

    # ⚠️ 执行器替身: 真执行会跑 LLM + 检索 + MCP 子进程 ⇒ 单测变集成测试。
    #   这里只验「巡检轮的产出**记账**」, 不验任务的执行内容。
    #   ⭐ 切片 3：巡检调的是 `harness_run.run_task`（**同步**，被 to_thread 包着）
    #     ⇒ 替身也必须是同步的（异步替身会返回 coroutine，巡检会把它当结果收下）。
    def _fake_run(task_id, **_kwargs):
        return {"task_id": task_id, "status": "DONE"}

    monkeypatch.setattr(harness_run, "run_task", _fake_run)

    # 第一轮: 没有任何到期任务 ⇒ 这一轮**没有产出**
    _run_patrol_round()
    assert patrol.status()["last_patrol_produced"] is False, (
        "空转的一轮被报成有产出 —— 面板会一直显示「在干活」"
    )

    # 第二轮: 有个到期任务被入队并执行 ⇒ 这一轮**有产出**
    from app.agent.tasks import repo

    tid = repo.create_task(
        title="到期的活", goal="g", employee_id="it_support", source="manual", created_by="u1"
    )
    repo.mark_due(tid, repo._now())
    result = _run_patrol_round()
    assert result["enqueued"] >= 1, "前置条件不满足: 这一轮本该入队一个到期任务"
    assert patrol.status()["last_patrol_produced"] is True, (
        "这一轮明明入队并执行了任务, 却报成没产出"
    )


def test_patrol_round_wires_reconcile_verifications(monkeypatch):
    """A2 接线: 巡检轮必须调用执行后复核对账（补跑崩溃遗留的复核事件）。"""
    from app.agent.validation import post_check

    calls: list[int] = []

    def _fake_reconcile(*args, **kwargs):
        calls.append(1)
        return {"checked": 0}

    monkeypatch.setattr(post_check, "reconcile_verifications", _fake_reconcile)
    result = _run_patrol_round()

    assert calls, "巡检轮没有调用 post_check.reconcile_verifications（A2 接线缺失）"
    assert "reconciled" in result, f"巡检轮结果未汇报对账摘要: {sorted(result)}"


# ---------------------------------------------------------------- P4
def test_patrol_running_requires_both_scheduler_and_loop_alive():
    """P4: 「巡检在跑」必须**同时**看配置与协程 ⇒ 只看一半会说谎。"""
    from app import settings_store
    from app.config import settings as cfg
    from app.agent.tasks import patrol

    settings_store.set_switch("super_agent.watchdog", True)

    # 协程活着, 但**调度器没开** ⇒ 巡检并没有真在跑
    original = cfg.TASK_SCHEDULER_ENABLED
    cfg.TASK_SCHEDULER_ENABLED = False
    try:
        patrol.mark_loop_alive()
        status = patrol.status()
    finally:
        cfg.TASK_SCHEDULER_ENABLED = original
        patrol.mark_loop_stopped()

    assert status["loop_alive"] is True, "协程明明活着"
    assert status["running"] is False, "调度器没开却说巡检在跑 —— 面板会给出假承诺"


# ---------------------------------------------------------------- P5
def test_patrol_snapshot_reports_blocker_when_switch_on_but_not_running():
    """P5: 有机制开着但巡检没跑 ⇒ 快照必须说清「前置未满足」。"""
    from app import settings_store
    from app.config import settings as cfg
    from app.agent.tasks import patrol

    settings_store.set_switch("super_agent.watchdog", True)

    original = cfg.TASK_SCHEDULER_ENABLED
    cfg.TASK_SCHEDULER_ENABLED = False
    try:
        status = patrol.status()
    finally:
        cfg.TASK_SCHEDULER_ENABLED = original

    assert status["running"] is False
    assert status["switches_on"] == ["super_agent.watchdog"], "已开启的机制必须被列出来"
    assert status["blockers"], (
        "机制开着而巡检没跑, 快照却没给阻塞原因 —— 面板无从提示「前置未满足」"
    )
