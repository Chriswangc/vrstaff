"""
================================================================
测试: 任务级看门狗（watchdog.py 纯函数判据 + 巡检执行层）
================================================================
Super-agent 架构对齐 批次 2 的守卫（specs/super-agent-alignment-spec.md §3）。

守的不变量:
  W1  判据纯函数逐条: 新鲜事件 none / 停滞 kill / 重试超限 dead_letter /
      终态与非 EXECUTING 不碰 / 脏时间戳按停滞处理(站失败方向)。
  W2  状态机不被看门狗凿洞: 处置只走 EXECUTING→FAILED 与
      PENDING→CANCELLED 两条**转移表合法迁移**; 终态永不迁出。
  W3  重试语义 = 子任务(parent_task_id 谱系 + source=watchdog_retry +
      mark_due), 不是发明非法迁移; 失败链上限内才建, 超限死信不建。
  W4  进程内 _INFLIGHT_TASKS 里的任务跳过 —— 正在跑 ≠ 卡死。
  W5  逃生舱: super_agent.watchdog 关闭时 sweep 零行为(与未上线逐字一致)。
  W6  投机任务超时取消挂同一轮扫描: [投机] 前缀 + 超 TTL → CANCELLED;
      非投机 PENDING 不碰; super_agent.speculative 关闭时不扫投机。
  W7  验红证明: 判据的 stall 阈值判断被变异时守卫必须变红 ——
      用「停滞恰好等于阈值边界」双向夹逼代替改产品代码的变异脚本。
================================================================
"""

import os
import sys
from datetime import UTC, datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agent.tasks.watchdog import (  # noqa: E402
    ACTOR,
    SPECULATIVE_TITLE_PREFIX,
    evaluate_watchdog,
    failure_chain_len,
    sweep_expired_speculative,
    sweep_stalled_tasks,
)

NOW = datetime.now(UTC)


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


def _mk_task(repo, *, status="EXECUTING", title="t", parent=None, source="manual"):
    tid = repo.create_task(
        title=title,
        goal="g",
        employee_id="it_support",
        source=source,
        parent_task_id=parent,
    )
    if status != "PENDING":
        repo.compare_and_set_status(
            tid, from_status="PENDING", to_status="PLANNING", actor="t", reason="t"
        )
        repo.compare_and_set_status(
            tid, from_status="PLANNING", to_status="PLANNED", actor="t", reason="t"
        )
        repo.compare_and_set_status(
            tid, from_status="PLANNED", to_status="EXECUTING", actor="t", reason="t"
        )
    if status == "FAILED":
        repo.compare_and_set_status(
            tid, from_status="EXECUTING", to_status="FAILED", actor="t", reason="t"
        )
    if status == "DONE":
        repo.compare_and_set_status(
            tid, from_status="EXECUTING", to_status="VERIFYING", actor="t", reason="t"
        )
        repo.compare_and_set_status(
            tid, from_status="VERIFYING", to_status="DONE", actor="t", reason="t"
        )
    return tid


def _age_events(repo, task_id, seconds):
    """把该任务全部事件的时间戳拨回 seconds 前(制造"停滞")。"""
    # ⚠️ 切片 5.3: 任务域已迁到 PG ⇒ 这里不能再连 SQLite 文件,
    #   必须走适配层(dbx.connect())连**同一个库**, 否则改的是另一个世界的数据。
    from app.storage import dbx

    old = (NOW - timedelta(seconds=seconds)).isoformat()
    conn = dbx.connect()
    try:
        conn.execute("UPDATE task_events SET created_at = ? WHERE task_id = ?", (old, task_id))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- W1 判据
def test_fresh_event_is_none():
    task = {"task_id": "a", "status": "EXECUTING", "title": "t", "created_at": NOW.isoformat()}
    v = evaluate_watchdog(task, last_event_at=NOW.isoformat(), failure_chain_len=0, now=NOW)
    assert v.action == "none"


def test_stalled_event_kills():
    task = {"task_id": "a", "status": "EXECUTING", "title": "t", "created_at": NOW.isoformat()}
    v = evaluate_watchdog(
        task,
        last_event_at=(NOW - timedelta(seconds=901)).isoformat(),
        failure_chain_len=0,
        now=NOW,
    )
    assert v.action == "kill"
    assert "停滞" in v.reason


def test_no_events_at_all_is_stalled():
    task = {"task_id": "a", "status": "EXECUTING", "title": "t", "created_at": NOW.isoformat()}
    v = evaluate_watchdog(task, last_event_at=None, failure_chain_len=0, now=NOW)
    assert v.action == "kill"


def test_failure_chain_at_limit_is_dead_letter():
    task = {"task_id": "a", "status": "EXECUTING", "title": "t", "created_at": NOW.isoformat()}
    v = evaluate_watchdog(
        task,
        last_event_at=(NOW - timedelta(seconds=901)).isoformat(),
        failure_chain_len=2,
        now=NOW,
        max_failures=3,
    )
    assert v.action == "dead_letter"
    assert "上限" in v.reason


def test_terminal_and_non_executing_untouched():
    for status in ("DONE", "FAILED", "CANCELLED", "PENDING", "PLANNED", "WAITING_APPROVAL"):
        task = {"task_id": "a", "status": status, "title": "t", "created_at": NOW.isoformat()}
        v = evaluate_watchdog(
            task,
            last_event_at=(NOW - timedelta(seconds=99999)).isoformat(),
            failure_chain_len=9,
            now=NOW,
        )
        assert v.action == "none", status


def test_garbage_timestamp_counts_as_stalled():
    """解析不了的时间戳按停滞处理: 宁可误杀脏数据也不让任务永久卡死。"""
    task = {"task_id": "a", "status": "EXECUTING", "title": "t", "created_at": NOW.isoformat()}
    v = evaluate_watchdog(task, last_event_at="not-a-date", failure_chain_len=0, now=NOW)
    assert v.action == "kill"


# ---------------------------------------------------------------- W7 边界夹逼
def test_stall_threshold_boundary_both_sides():
    """停滞阈值边界双向夹逼(验红证明的替代形态): 恰好等于阈值不算停滞,
    超过 1 秒才算 —— 阈值语义被变异(如 >= 改成 >)时两条至少红一条。"""
    task = {"task_id": "a", "status": "EXECUTING", "title": "t", "created_at": NOW.isoformat()}
    at_threshold = evaluate_watchdog(
        task,
        last_event_at=(NOW - timedelta(seconds=900)).isoformat(),
        failure_chain_len=0,
        now=NOW,
        stall_seconds=900,
    )
    assert at_threshold.action == "none"
    past_threshold = evaluate_watchdog(
        task,
        last_event_at=(NOW - timedelta(seconds=901)).isoformat(),
        failure_chain_len=0,
        now=NOW,
        stall_seconds=900,
    )
    assert past_threshold.action == "kill"


# ---------------------------------------------------------------- W2/W3 执行层
def test_sweep_kills_stalled_and_spawns_retry_child():
    from app import settings_store
    from app.agent.tasks import repo

    settings_store.set_switch("super_agent.watchdog", True)
    tid = _mk_task(repo, status="EXECUTING")
    _age_events(repo, tid, 3600)

    result = sweep_stalled_tasks(now=NOW)
    assert result["checked"] >= 1
    assert len(result["retried"]) == 1
    assert result["dead_lettered"] == []

    assert (repo.get_task(tid)["status"]) == "FAILED"
    events = repo.list_events(tid)
    assert events[-1]["actor"] == ACTOR
    assert "停滞" in events[-1]["reason"]

    child_id = result["retried"][0]["child_task_id"]
    child = repo.get_task(child_id)
    assert child["parent_task_id"] == tid
    assert child["source"] == "watchdog_retry"
    assert child["status"] == "PENDING"
    assert child["due_at"] is not None, "重试子任务必须 mark_due, 否则 scan_due 永远收不走"


def test_sweep_dead_letters_at_chain_limit():
    from app import settings_store
    from app.agent.tasks import repo

    settings_store.set_switch("super_agent.watchdog", True)
    # 三代失败谱系: 祖父 FAILED → 父 FAILED → 子 EXECUTING(停滞)
    grand = _mk_task(repo, status="FAILED", title="g0")
    parent = _mk_task(repo, status="FAILED", title="g1", parent=grand, source="watchdog_retry")
    tid = _mk_task(repo, status="EXECUTING", title="g2", parent=parent, source="watchdog_retry")
    assert failure_chain_len(tid) == 2
    _age_events(repo, tid, 3600)

    result = sweep_stalled_tasks(now=NOW)
    assert result["dead_lettered"] == [{"task_id": tid}]
    assert result["retried"] == []
    # 死信也是 FAILED 终态, 但不再建子任务
    assert (repo.get_task(tid)["status"]) == "FAILED"


def test_failure_chain_walks_parent_line():
    from app import settings_store
    from app.agent.tasks import repo

    settings_store.set_switch("super_agent.watchdog", True)
    grand = _mk_task(repo, status="FAILED", title="c0")
    parent = _mk_task(repo, status="FAILED", title="c1", parent=grand, source="watchdog_retry")
    child = _mk_task(repo, status="EXECUTING", title="c2", parent=parent, source="watchdog_retry")
    assert failure_chain_len(child) == 2
    # 链上有活任务就断: 链头是 FAILED 才计数
    assert failure_chain_len(grand) == 1


def test_inflight_tasks_are_skipped():
    from app import settings_store

    # ⭐ 切片 3：并发护栏集合从旧的 `runner` 迁到 `harness_run`
    #   （旧单步执行路径已删除 ⇒ 看门狗必须看**同一份**护栏，
    #    看另一份就等于看不见正在跑的任务 ⇒ 会误判卡死）。
    from app.agent.tasks import harness_run, repo

    settings_store.set_switch("super_agent.watchdog", True)
    tid = _mk_task(repo, status="EXECUTING")
    _age_events(repo, tid, 3600)
    harness_run._INFLIGHT_TASKS.add(tid)
    try:
        result = sweep_stalled_tasks(now=NOW)
    finally:
        harness_run._INFLIGHT_TASKS.discard(tid)
    assert result["checked"] == 0
    assert (repo.get_task(tid)["status"]) == "EXECUTING", "正在跑的任务不许被杀"


def test_terminal_never_revived():
    from app import settings_store
    from app.agent.tasks import repo

    settings_store.set_switch("super_agent.watchdog", True)
    tid = _mk_task(repo, status="DONE")
    # 终态任务即便"事件老旧"也不被任何处置碰
    result = sweep_stalled_tasks(now=NOW)
    assert (repo.get_task(tid)["status"]) == "DONE"
    assert all(r["task_id"] != tid for r in result["retried"] + result["dead_lettered"])


# ---------------------------------------------------------------- W5 逃生舱
def test_switch_off_means_zero_behavior():
    from app import settings_store
    from app.agent.tasks import repo

    assert settings_store.is_switch_enabled("super_agent.watchdog") is False
    tid = _mk_task(repo, status="EXECUTING")
    _age_events(repo, tid, 3600)

    result = sweep_stalled_tasks(now=NOW)
    assert result == {"checked": 0, "retried": [], "dead_lettered": [], "expired_speculative": []}
    assert (repo.get_task(tid)["status"]) == "EXECUTING", "开关关闭时行为必须与未上线一致"


# ---------------------------------------------------------------- W6 投机超时
def test_speculative_expired_cancelled_via_watchdog_scan():
    from app import settings_store
    from app.agent.tasks import repo

    settings_store.set_switch("super_agent.speculative", True)
    old_tid = repo.create_task(
        title=f"{SPECULATIVE_TITLE_PREFIX} 复现打印乱码",
        goal="g",
        employee_id="it_support",
        source="speculative",
    )
    fresh_tid = repo.create_task(
        title=f"{SPECULATIVE_TITLE_PREFIX} 新鲜投机",
        goal="g",
        employee_id="it_support",
        source="speculative",
    )
    normal_tid = _mk_task(repo, status="PENDING", title="普通任务")
    # 把旧投机拨回 25 小时前
    from app.storage import dbx

    old = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
    conn = dbx.connect()
    try:
        conn.execute("UPDATE tasks SET created_at = ? WHERE task_id = ?", (old, old_tid))
        conn.commit()
    finally:
        conn.close()

    expired = sweep_expired_speculative()
    assert old_tid in expired
    assert fresh_tid not in expired
    assert normal_tid not in expired
    assert (repo.get_task(old_tid)["status"]) == "CANCELLED"
    assert (repo.get_task(fresh_tid)["status"]) == "PENDING"
    assert (repo.get_task(normal_tid)["status"]) == "PENDING"


def test_speculative_sweep_off_by_default():
    """⚠️ 本用例随 `super_agent.speculative` 开关一起退役（切片 1，2026-12-06）。

    为什么删：它守的是**逃生舱**（开关关 ⇒ 不扫投机任务）。
    投机执行机制随旧编排退役，开关也被摘除 ⇒ 逃生舱**不存在了**，
    而清扫逻辑保留（无投机任务时是空转）⇒
    "开关关时不扫"这条性质已无处可守（规约决策 70：守卫随功能同生共死）。

    保留的性质由 `test_speculative_expired_cancelled_via_watchdog_scan` 守：
    超时的投机任务仍会被取消（存量数据不随代码删除而消失）。
    """
    from app.agent.tasks import repo

    tid = repo.create_task(
        title=f"{SPECULATIVE_TITLE_PREFIX} 旧投机",
        goal="g",
        employee_id="it_support",
        source="speculative",
    )
    from app.storage import dbx

    old = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
    conn = dbx.connect()
    try:
        conn.execute("UPDATE tasks SET created_at = ? WHERE task_id = ?", (old, tid))
        conn.commit()
    finally:
        conn.close()
    # 开关已不存在 ⇒ 清扫不再被闸住（但只影响**超时**的投机任务）。
    expired = sweep_expired_speculative()
    assert tid in expired, "摘掉开关后，超时的存量投机任务仍应被清理"
    assert (repo.get_task(tid)["status"]) == "CANCELLED"
