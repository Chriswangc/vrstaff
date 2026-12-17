"""守卫: enqueue 的 SELECT-then-INSERT 并发窗口必须收敛为 dedup 信号。

================================================================
背景 (2026-10-25, 审计实测)
================================================================
    enqueue() 先 SELECT dedup_key 再 INSERT, 两步之间是并发窗口:
    "至少一次"语义的 webhook 重试**恰恰会并发到达** —— 两个投递同时
    通过 SELECT, 后 INSERT 者撞 dedup_key 唯一索引。

    修复前: 裸 sqlite3.IntegrityError 直接抛给调用方 = HTTP 500,
    且输家已经 repo.create_task 了一行**孤儿任务**(永远 PENDING 的幽灵)。

    修复后: 竞态失败 = dedup 信号 (与 scan_due 同款处置) ——
      · 载荷一致 → 返回赢家的任务 (deduped=True);
      · 载荷不同 → QueueConflict (上游 event_id 被复用, 必须报出);
      · 两种情况下输家的孤儿任务都 CAS 成 CANCELLED (审计可查)。

================================================================
怎么确定性复现竞态
================================================================
    真并发不可测(时序不定)。这里把窗口**摆进来**: monkeypatch
    repo.create_task, 在"输家的 SELECT 已经错过、INSERT 还没执行"的
    那一刻把赢家的队例行插进去 —— 与真实交错逐比特等价, 且每次必现。
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _queue():
    from app.agent.tasks import queue as q

    q.ensure_schema()
    return q


def _plant_winner_during_create_task(monkeypatch, dedup_key: str, payload_hash: str) -> str:
    """在输家的 SELECT 与 INSERT 之间植入赢家的队例行。

    返回赢家 task_id。真实交错: 输家 SELECT(miss) → 赢家 INSERT(落库)
    → 输家 create_task → 输家 INSERT(撞唯一索引)。
    ⚠️ dedup_key 必须由调用方传入 —— 它必须与输家 enqueue 用的 key 一致,
      否则赢家行不构成冲突, 竞态根本没有发生 (夹具自己失明的教训)。
    """
    q = _queue()
    winner_task_id = "task_winner_race"

    real_create_task = q.repo.create_task

    def create_task_with_winner(*args, **kwargs):
        conn = q._conn()
        try:
            conn.execute(
                "INSERT INTO task_queue (task_id, dedup_key, payload_hash, "
                "queue_status, enqueued_at) VALUES (?, ?, ?, 'QUEUED', ?)",
                (winner_task_id, dedup_key, payload_hash, q._now()),
            )
            conn.commit()
        finally:
            conn.close()
        return real_create_task(*args, **kwargs)

    monkeypatch.setattr(q.repo, "create_task", create_task_with_winner)
    return winner_task_id


class TestEnqueueRaceWindow:
    def test_race_same_payload_returns_winner_task(self, tmp_db_path, monkeypatch):
        """载荷一致: 竞态输家返回赢家的任务 (deduped), 而不是 500。"""
        q = _queue()
        winner_phash = q._payload_hash(
            title="同步入职", goal="g", employee_id="hr_assistant"
        )
        winner_id = _plant_winner_during_create_task(monkeypatch, "race-key-1", winner_phash)

        result = q.enqueue(
            title="同步入职", goal="g", employee_id="hr_assistant",
            source="webhook", dedup_key="race-key-1",
        )
        assert result.deduped is True
        assert result.task_id == winner_id

        rows = q.list_queued()
        queued_ids = {r["task_id"] for r in rows}
        assert winner_id in queued_ids

    def test_race_loser_task_is_cancelled(self, tmp_db_path, monkeypatch):
        """⭐ 输家 create_task 出来的孤儿任务必须 CAS 成 CANCELLED。"""
        from app.agent.tasks.state_machine import TaskStatus

        q = _queue()
        winner_phash = q._payload_hash(
            title="同步入职", goal="g", employee_id="hr_assistant"
        )
        _plant_winner_during_create_task(monkeypatch, "race-key-2", winner_phash)

        result = q.enqueue(
            title="同步入职", goal="g", employee_id="hr_assistant",
            source="webhook", dedup_key="race-key-2",
        )
        # result.task_id 是赢家; 输家是这次 create_task 真建的那个。
        # 找它: tasks 表里 source=webhook 且不是赢家的最近一行。
        conn = q._conn()
        try:
            rows = conn.execute(
                "SELECT task_id, status FROM tasks WHERE source = 'webhook' "
                "ORDER BY created_at DESC"
            ).fetchall()
        finally:
            conn.close()
        statuses = dict(rows)
        losers = [
            tid for tid, st in statuses.items()
            if tid != result.task_id
        ]
        assert losers, "输家任务没被创建? 竞态没有真的发生"
        for tid in losers:
            assert statuses[tid] == TaskStatus.CANCELLED.value, (
                f"输家任务 {tid} 应为 CANCELLED, 实际 {statuses[tid]} —— "
                "孤儿任务会变成永远 PENDING 的幽灵"
            )

    def test_race_different_payload_raises_conflict(self, tmp_db_path, monkeypatch):
        """载荷不同: 竞态输家必须报 QueueConflict (与先查后改路径同语义)。"""
        from app.agent.tasks.queue import QueueConflict

        q = _queue()
        _plant_winner_during_create_task(monkeypatch, "race-key-3", "winner-phash-different")

        with pytest.raises(QueueConflict):
            q.enqueue(
                title="另一个意图", goal="g2", employee_id="finance",
                source="webhook", dedup_key="race-key-3",
            )
