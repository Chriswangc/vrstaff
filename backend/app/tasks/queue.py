"""
================================================================
模块名: app/tasks/queue.py
作用: 任务队列 / worker 认领 / 定时巡检入队 (P2)
级别: 数字员工重构 P2
对应 SPEC: 重构计划 §2.5 触发面
对应测试: tests/tasks/test_queue.py

设计思路:
  1. ⭐⭐ 本模块的重点不是"能把任务跑起来", 而是**去重**。三个触发面天然
     会重复投递同一个意图:
       - webhook 被上游重试(至少一次语义, 不是恰好一次)
       - 定时巡检每轮都会把"到期的待办"重新扫一遍
       - 人工在 UI 上手滑点了两次提交
     不去重的后果是"同一个业务意图建出 N 个任务, 每个都会真的发动作" ——
     而 ActionBus 的幂等键只覆盖"同一 task_id 内的同一动作", **救不了跨
     任务的重复**。两层防重是必须的。

  2. ⭐ dedup_key 在任务完成后**刻意不清除** (2026-10-25 文档对齐: 此前这里
     写的是"完成后释放", 与实现不符 —— release() 只改 queue_status,
     从不清 dedup_key):
     → 至少一次语义下, webhook 的重试可能在任务**完成之后**才到达。
       若那时清了 key, 迟到的重试会建出**第二个任务**并把动作再执行一遍
       —— 而 ActionBus 的幂等键不跨任务, 救不了它。永久保留 key,
       迟到重试只会命中 dedup 返回同一个任务, 无副作用。
     → 代价由调用方承担: **周期性**意图必须自带**周期标识**
       (如 schedule:weekly:2026W01, 巡检自带的 due:{task_id}:{due_at}
       同理) 进 key —— key 永不清除, 静态 key 的第二轮会被去重掉,
       表现是第一个周期正常、之后再也不产生任何任务, 且没有任何报错。

  3. 为什么 worker **串行**消费(一次一个)?
     → 计划 §4 明确"用一次一个任务串行消费, 宁可慢不要竞态"。SQLite 是单写者,
       真正的并发会让"认领"这一步本身变成竞态条件。串行把这个复杂度直接消掉。

  4. 为什么认领用 UPDATE ... WHERE status='QUEUED'?
     → 与 compare_and_set_status 同一个套路: 让**数据库**仲裁, 而不是
       "先查后改"。两个 worker 同时查到同一条时, 只有一个的 rowcount 为 1。

  5. 为什么载荷冲突要**报出来**而不是静默去重?
     → 同 key 不同载荷是上游或配置的 bug。静默返回旧任务会让上游以为投递
       成功, 而系统里跑的是另一个意图 —— 两边都绿灯, 最难查的一类谎报。

LangChain/LangGraph 抽象映射:
  - 本模块是纯持久化 + 纯函数, 不感知 LangGraph
  - claim_next() 的返回值交给上层的任务运行器(未来 slice)去驱动图

运行方式:
  python -m app.tasks.queue   (自检: 去重/认领/巡检幂等)
================================================================
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import settings
from app.tasks import repo
from app.tasks.state_machine import TaskStatus

QUEUE_TABLE = """
CREATE TABLE IF NOT EXISTS task_queue (
    task_id TEXT PRIMARY KEY,
    dedup_key TEXT,
    payload_hash TEXT NOT NULL DEFAULT '',
    queue_status TEXT NOT NULL DEFAULT 'QUEUED',
    outcome TEXT DEFAULT '',
    claimed_at TEXT,
    enqueued_at TEXT NOT NULL
)
"""

QUEUE_INDEXES = (
    # 认领要走 WHERE queue_status='QUEUED' ORDER BY enqueued_at
    "CREATE INDEX IF NOT EXISTS idx_queue_status ON task_queue(queue_status, enqueued_at)",
    # 去重要走 WHERE dedup_key=?
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_queue_dedup ON task_queue(dedup_key)",
)

# 任务终态后 dedup_key 刻意**保留**(at-least-once 迟到重试防重, 见设计思路 2)
QUEUE_COLS = "task_id, dedup_key, payload_hash, queue_status, outcome, claimed_at, enqueued_at"


class QueueConflict(Exception):
    """同 dedup_key 但载荷不同 —— 上游或配置的 bug, 显式报出。"""


@dataclass(frozen=True)
class EnqueueResult:
    task_id: str
    dedup_key: str
    #: True = 命中已有任务(dedup 生效); False = 本次新建
    deduped: bool
    #: True = 命中但载荷不同 —— 调用方必须知道
    dedup_conflict: bool = False


def _conn() -> sqlite3.Connection:
    """路径在**调用时**解析(同 repo._conn 的理由: 测试隔离守卫改的是
    当前 settings 对象, 导入期取快照就改不到了)。"""
    return sqlite3.connect(settings.SQLITE_PATH)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _payload_hash(*, title: str, goal: str, employee_id: str, acceptance_criteria: str = "") -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "title": title,
                "goal": goal,
                "employee_id": employee_id,
                "acceptance_criteria": acceptance_criteria,
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()[:16]


def ensure_schema() -> None:
    """建 task_queue 表 + 索引。**同时确保 tasks 表存在**。

    ⚠️ 必须连带建 tasks: enqueue 内部会调 repo.create_task, 若调用方只建了
    队列表, 就会撞 "no such table: tasks" —— 而那与"任务域没初始化"是两
    件不同的事, 报错会把人引向错误方向。
    """
    repo.ensure_schema()
    conn = _conn()
    try:
        conn.execute(QUEUE_TABLE)
        for ddl in QUEUE_INDEXES:
            conn.execute(ddl)
        conn.commit()
    finally:
        conn.close()


def enqueue(
    *,
    title: str,
    employee_id: str,
    source: str,
    goal: str = "",
    acceptance_criteria: str = "",
    dedup_key: str | None = None,
    created_by: str = "system",
) -> EnqueueResult:
    """入队。给定 dedup_key 时**至多产生一个**任务(见设计思路 1)。

    Raises:
        QueueConflict: 同 key 不同载荷。**不**新建任务, 也不静默返回旧任务。
    """
    ensure_schema()
    phash = _payload_hash(
        title=title, goal=goal, employee_id=employee_id,
        acceptance_criteria=acceptance_criteria,
    )

    if dedup_key:
        conn = _conn()
        try:
            row = conn.execute(
                f"SELECT {QUEUE_COLS} FROM task_queue WHERE dedup_key = ?", (dedup_key,)  # noqa: S608
            ).fetchone()
        finally:
            conn.close()
        if row is not None:
            existing = _row_to_dict(row)
            if existing["payload_hash"] != phash:
                raise QueueConflict(
                    f"dedup_key={dedup_key!r} 已存在但载荷不同 "
                    f"(已有 title={_peek_title(existing['task_id'])!r})。"
                    "同 key 不同载荷说明上游把 event_id 复用了, 或配置写错"
                )
            return EnqueueResult(
                task_id=existing["task_id"], dedup_key=dedup_key, deduped=True
            )

    task_id = repo.create_task(
        title=title,
        goal=goal,
        acceptance_criteria=acceptance_criteria,
        employee_id=employee_id,
        source=source,
        created_by=created_by,
    )
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO task_queue (task_id, dedup_key, payload_hash, queue_status, "
            "enqueued_at) VALUES (?, ?, ?, 'QUEUED', ?)",
            (task_id, dedup_key, phash, _now()),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        # ⭐ SELECT-then-INSERT 的并发窗口 (2026-10-25 补): 两个并发投递
        #   同时通过了上面的 SELECT, 后 INSERT 者撞 dedup_key 唯一索引。
        #   此前这里把裸 IntegrityError 抛给调用方 = HTTP 500, 而"至少一次"
        #   语义的 webhook 重试恰恰就会并发到达 —— 竞态是常态不是异常。
        #   处置与 scan_due 同款: 竞态失败 = dedup 信号, 不是错误。
        #   ⚠️ 输家已经 create_task 了一行孤儿任务 —— 它代表的事件已被
        #     赢家的任务承接, 留着就是一个永远 PENDING 的幽灵;
        #     PENDING→CANCELLED 是合法迁移 (state_machine), 取消它并在
        #     事件里写明原因, 审计可查。
        conn.rollback()
        winner_row = conn.execute(
            f"SELECT {QUEUE_COLS} FROM task_queue WHERE dedup_key = ?", (dedup_key,)  # noqa: S608
        ).fetchone()
        winner = _row_to_dict(winner_row) if winner_row is not None else None
        if winner is not None and winner["payload_hash"] != phash:
            repo.compare_and_set_status(
                task_id,
                from_status=TaskStatus.PENDING.value,
                to_status=TaskStatus.CANCELLED.value,
                actor="queue",
                reason=f"并发同 dedup_key={dedup_key!r} 投递且载荷不同, 本任务取消",
            )
            raise QueueConflict(
                f"dedup_key={dedup_key!r} 已存在但载荷不同 (并发窗口)。"
                "同 key 不同载荷说明上游把 event_id 复用了, 或配置写错"
            ) from None
        repo.compare_and_set_status(
            task_id,
            from_status=TaskStatus.PENDING.value,
            to_status=TaskStatus.CANCELLED.value,
            actor="queue",
            reason=f"并发同 dedup_key={dedup_key!r} 投递, 事件已由 "
                   f"{(winner or {}).get('task_id', '?')} 承接, 本任务取消",
        )
        assert dedup_key is not None, "唯一约束命中的路径 dedup_key 必有值"
        return EnqueueResult(
            task_id=(winner or {}).get("task_id", task_id),
            dedup_key=dedup_key,
            deduped=True,
        )
    finally:
        conn.close()
    return EnqueueResult(task_id=task_id, dedup_key=dedup_key or "", deduped=False)


def _peek_title(task_id: str) -> str:
    t = repo.get_task(task_id) or {}
    return t.get("title", "")


def _row_to_dict(row) -> dict:
    names = [c.strip() for c in QUEUE_COLS.split(",")]
    return dict(zip(names, row, strict=True))


def list_queued(*, queue_status: str = "QUEUED") -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {QUEUE_COLS} FROM task_queue WHERE queue_status = ? "  # noqa: S608
            "ORDER BY enqueued_at, task_id",
            (queue_status,),
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_dict(r) for r in rows]


def claim_next() -> dict | None:
    """认领下一个 QUEUED 任务(先进先出)。已被别人领走的返回 None。

    ⚠️ "先查后改"在这里是竞态: 两个 worker 会查到同一条。必须让 UPDATE 的
    rowcount 做仲裁, 判据交给数据库。
    """
    ensure_schema()
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {QUEUE_COLS} FROM task_queue WHERE queue_status = 'QUEUED' "  # noqa: S608
            "ORDER BY enqueued_at, task_id LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        cur = conn.execute(
            "UPDATE task_queue SET queue_status = 'CLAIMED', claimed_at = ? "
            "WHERE task_id = ? AND queue_status = 'QUEUED'",
            (_now(), row[0]),
        )
        conn.commit()
        if cur.rowcount != 1:
            return None
    finally:
        conn.close()
    out = _row_to_dict(row)
    out["queue_status"] = "CLAIMED"
    # 带上任务的 title/employee: worker 拿到就能直接用, 不用再查一次 tasks
    task = repo.get_task(row[0]) or {}
    out["title"] = task.get("title", "")
    out["employee_id"] = task.get("employee_id", "")
    return out


def release(task_id: str, *, outcome: str = "done") -> None:
    """结束一个任务在队列里的生命周期 (queue_status → DONE)。

    ⚠️ 任务进终态时**必须**调它: 不调的话队列条目永远停在 CLAIMED/QUEUED,
    `list_queued` 与认领视图会一直看到它。
    ⚠️⭐ dedup_key 在这里**刻意不清除** (2026-10-25 文档对齐: 此前 docstring
      声称"释放 dedup_key", 实现从未清过)。持久保留是**正确**语义 ——
      至少一次投递的迟到重试在任务完成后到达时, 只会 dedup 命中同一个
      任务, 不会建出第二个任务把副作用再执行一遍 (ActionBus 幂等不跨任务)。
      代价: 周期性意图的 key 必须自带周期标识, 见模块头设计思路 2。
    崩溃的处理刻意**不**放回 QUEUED: 重新处理一个可能已经发过动作的任务
    正是 Q4 要防的重复执行, 要重来必须由人显式决策。
    """
    ensure_schema()
    conn = _conn()
    try:
        conn.execute(
            "UPDATE task_queue SET queue_status = 'DONE', outcome = ? WHERE task_id = ?",
            (outcome, task_id),
        )
        conn.commit()
    finally:
        conn.close()


def scan_due(now_iso: str | None = None) -> int:
    """定时巡检: 把到期的 PENDING 任务入队, 返回本轮**新入队**的任务数。

    ⭐ 幂等: 同一轮里同一到期任务只入队一次 —— 靠 dedup_key
    ("due:{task_id}:{due_at}") 与 UNIQUE 索引, 不靠"扫过就不再扫"的内存状态。
    用内存状态去重的话, 进程一重启就忘了扫到哪, 于是重复入队或永久漏扫。

    ⚠️ 入队的必须是**原任务**(task_id 原样进 task_queue), 不是克隆一份新的:
      曾经用 enqueue() 重建任务 —— 原任务永远停在 PENDING, 克隆体带着新的
      task_id 去执行, 于是"用户看到的任务"与"实际执行并留审计的任务"是两个
      id, task_events / task_actions 全部对不上号。
    """
    now_iso = now_iso or _now()
    ensure_schema()  # 独立可调用: 巡检常被调度器直接调, 不该要求调用方先建表
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT task_id, due_at FROM tasks WHERE status = ? AND due_at IS NOT NULL "
            "AND due_at <= ? ORDER BY due_at, task_id",
            (TaskStatus.PENDING.value, now_iso),
        ).fetchall()
    finally:
        conn.close()

    created = 0
    for task_id, due_at in rows:
        task = repo.get_task(task_id) or {}
        phash = _payload_hash(
            title=task.get("title", ""),
            goal=task.get("goal", ""),
            employee_id=task.get("employee_id", ""),
            acceptance_criteria=task.get("acceptance_criteria", ""),
        )
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO task_queue (task_id, dedup_key, payload_hash, "
                "queue_status, enqueued_at) VALUES (?, ?, ?, 'QUEUED', ?)",
                (task_id, f"due:{task_id}:{due_at}", phash, _now()),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            # dedup_key 已在 = 同一 (task_id, due_at) 本轮已入过队, 幂等信号
            continue
        finally:
            conn.close()
        created += 1
    return created


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys
    import tempfile
    from pathlib import Path

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vrstaff_queue_") as tmp:
        with repo.using_db(str(Path(tmp) / "q.db")):
            repo.ensure_schema()
            ensure_schema()

            a = enqueue(title="A", employee_id="emp_selfcheck", source="event", dedup_key="k1")
            b = enqueue(title="A", employee_id="emp_selfcheck", source="event", dedup_key="k1")
            if a.task_id != b.task_id:
                problems.append("重复投递建出了第二个任务")

            try:
                enqueue(title="DIFFERENT", employee_id="emp_selfcheck", source="event", dedup_key="k1")
            except QueueConflict:
                pass
            else:
                problems.append("同 key 不同载荷未被报出")

            c1 = claim_next()
            c2 = claim_next()
            if c1 is None or (c2 is not None and c2["task_id"] == c1["task_id"]):
                problems.append("认领不是独占的")

            tid = repo.create_task(
                title="待巡检", employee_id="emp_selfcheck", source="manual", created_by="u1"
            )
            repo.mark_due(tid, "2026-01-01T00:00:00+00:00")
            n1 = scan_due("2026-01-02T00:00:00+00:00")
            n2 = scan_due("2026-01-02T00:00:00+00:00")
            if (n1, n2) != (1, 0):
                problems.append(f"巡检不幂等: 首轮 {n1}, 次轮 {n2}")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: 入队去重 / 载荷冲突报出 / 独占认领 / 巡检幂等 全部符合预期")
