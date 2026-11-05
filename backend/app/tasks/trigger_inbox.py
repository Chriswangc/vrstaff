"""
================================================================
模块名: app/tasks/trigger_inbox.py
作用: Trigger 收件箱（trigger_inbox 表）—— webhook 验签预筛后的落箱,
      以及巡检心跳轮里 LLM 二筛的执行层（第二级过滤）。
      （specs/super-agent-alignment-spec.md §4）
级别: Super-agent 架构对齐 批次 3
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/tasks/test_trigger_filter.py

设计思路:
  1. 为什么落箱后立即 202, LLM 二筛放心跳轮?
     → webhook 调用方(上游系统)不该承担秒级 LLM 延迟; 落箱是幂等的
       (UNIQUE(source,event_id)), 二筛失败下轮重试。收件箱让"收到→预筛→
       二筛→建任务"每一步都可观测(漏斗计数), 而不是一条同步调用链里
       的瞬时状态。
  2. 为什么 LLM 失败保持 PENDING_LLM 而不是标失败?
     → LLM 不可用是**暂时的**(熔断/限流/网络), 把收件标成终态等于把
       暂时故障变成永久丢失 —— 静默丢弃是事件驱动最忌讳的失败方向。
       PENDING_LLM 下轮心跳自然重试; 重复投递被 UNIQUE 挡住, 不会堆积。
  3. 为什么二筛的判定字段是 {accept, reason} 结构化 JSON?
     → 自由文本没法做确定性守卫与漏斗统计。解析失败按"不采纳"处理
       **并保存原文**(llm_result 里留 raw) —— 可回溯, 而不是吞掉。
  4. 为什么预筛拒绝也落箱?
     → 漏斗的可信度来自"收到多少"这个分母。拒收的不落箱, 面板上
       "预筛通过率"就永远是 100%, 那个数字是假的。

LangChain/LangGraph 抽象映射: LLM 调用经 chat_invoke 唯一出口(计量/熔断/限流)。
运行方式: python -m app.tasks.trigger_inbox   (自检)
================================================================
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)

#: 收件状态。PENDING_LLM = 预筛通过等二筛; ACCEPTED = 已建任务;
#: SKIPPED = 预筛拒绝或 LLM 判不采纳; FAILED_CREATE = 二筛通过但建任务失败。
STATUS_PENDING_LLM = "PENDING_LLM"
STATUS_ACCEPTED = "ACCEPTED"
STATUS_SKIPPED = "SKIPPED"
STATUS_FAILED_CREATE = "FAILED_CREATE"

_INBOX_COLS = (
    "id, source, event_id, payload_json, prefilter_result, llm_result, "
    "status, task_id, created_at, updated_at"
)

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS trigger_inbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,
        event_id TEXT NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}',
        prefilter_result TEXT NOT NULL DEFAULT '',
        llm_result TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        task_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    # 幂等的数据库级最后一道闸: 同一 (source, event_id) 至多一行。
    # (SQLite 里 NULL 互不相等, 无 event_id 的投递不去重 —— 与 webhook
    #  端点 untrusted_retry 的既有语义一致)
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_trigger_inbox_dedup ON trigger_inbox(source, event_id)",
    "CREATE INDEX IF NOT EXISTS idx_trigger_inbox_status ON trigger_inbox(status)",
)


def _conn() -> sqlite3.Connection:
    # ⚠️ settings.SQLITE_PATH 调用时解析(conftest 隔离纪律, repo._conn 同款)
    return sqlite3.connect(settings.SQLITE_PATH)


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


def ensure_schema() -> None:
    conn = _conn()
    try:
        conn.executescript(";\n".join(s.strip() for s in _SCHEMA) + ";")
        conn.commit()
    finally:
        conn.close()


def record(
    *,
    source: str,
    event_id: str,
    payload: dict[str, Any],
    prefilter_result: str,
    status: str,
) -> int | None:
    """落一条收件。重复 (source, event_id) → 返回 None(不新建, 幂等)。"""
    ensure_schema()
    now = _now()
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO trigger_inbox"
            " (source, event_id, payload_json, prefilter_result, status,"
            "  created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                source,
                event_id,
                json.dumps(payload, ensure_ascii=False),
                prefilter_result,
                status,
                now,
                now,
            ),
        )
        conn.commit()
        if cur.rowcount != 1:
            return None
        # AUTOINCREMENT: insert 成功后 lastrowid 必为 int
        assert cur.lastrowid is not None, "insert 成功后 lastrowid 不应为 None"
        return int(cur.lastrowid)
    finally:
        conn.close()


def has_event(source: str, event_id: str) -> bool:
    ensure_schema()
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT 1 FROM trigger_inbox WHERE source = ? AND event_id = ?",
            (source, event_id),
        ).fetchone()
    finally:
        conn.close()
    return row is not None


def claim_pending_llm(limit: int) -> list[dict]:
    """取一批待二筛收件(按时间正序 —— 先到先筛)。不改状态, 筛完再写。"""
    ensure_schema()
    conn = _conn()
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"SELECT {_INBOX_COLS} FROM trigger_inbox WHERE status = ? "  # noqa: S608
            "ORDER BY id LIMIT ?",
            (STATUS_PENDING_LLM, int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def set_screened(
    inbox_id: int, *, status: str, llm_result: str, task_id: str | None = None
) -> None:
    conn = _conn()
    try:
        conn.execute(
            "UPDATE trigger_inbox SET status = ?, llm_result = ?, task_id = ?, "
            "updated_at = ? WHERE id = ?",
            (status, llm_result, task_id, _now(), inbox_id),
        )
        conn.commit()
    finally:
        conn.close()


def funnel_counts() -> dict[str, int]:
    """Trigger 过滤漏斗(观测页面板的数据源)。

    口径: received = 全部收件行(分母, 拒收的也必须落箱否则这个数是假的);
    prefilter_passed = 预筛放行; prefilter_rejected = 预筛拒绝;
    llm_accepted = 二筛采纳; task_created = 实际建成任务(与 accepted 同一
    状态行, 面板上分开列是为了语义清楚); llm_pending = 待二筛;
    llm_rejected = 二筛判不采纳; skipped = 拒收合计(预筛 + LLM + 冲突)。
    """
    ensure_schema()
    conn = _conn()
    try:
        received = conn.execute("SELECT COUNT(*) FROM trigger_inbox").fetchone()[0]
        rejected = conn.execute(
            "SELECT COUNT(*) FROM trigger_inbox WHERE status = ? AND prefilter_result LIKE ?",
            (STATUS_SKIPPED, "%预筛%"),
        ).fetchone()[0]
        status_rows = conn.execute(
            "SELECT status, COUNT(*) FROM trigger_inbox GROUP BY status"
        ).fetchall()
        llm_rejected = conn.execute(
            "SELECT COUNT(*) FROM trigger_inbox WHERE status = ? AND llm_result LIKE ?",
            (STATUS_SKIPPED, "LLM 拒绝%"),
        ).fetchone()[0]
    finally:
        conn.close()
    by_status = dict(status_rows)
    return {
        "received": received,
        "prefilter_passed": received - rejected,
        "prefilter_rejected": rejected,
        "llm_accepted": by_status.get(STATUS_ACCEPTED, 0),
        "llm_pending": by_status.get(STATUS_PENDING_LLM, 0),
        "llm_rejected": llm_rejected,
        "task_created": by_status.get(STATUS_ACCEPTED, 0),
        "skipped": by_status.get(STATUS_SKIPPED, 0),
    }


# ============================================================
# 第二级: LLM 二筛(执行层, 巡检心跳轮调用)
# ============================================================

_SCREEN_SYSTEM_PROMPT = (
    "你是企业数字员工系统的任务触发器二道过滤。第一道程序预筛已放行以下事件。"
    "请判断它是否值得建一个真实任务派给员工执行。"
    '只输出 JSON: {"accept": true|false, "reason": "一句话理由"}。\n'
    "倾向于拒绝: 纯闲聊、与该员工职责无关、信息量不足以执行、明显重复。"
    "倾向于接受: 明确的工作请求, 有可执行的目标。"
)


def _judge_with_llm(title: str, goal: str) -> dict[str, Any]:
    """调 LLM 做二筛。返回解析后的 dict; 抛异常 = LLM 不可用(调用方保状态重试)。"""
    from app.utils.llm import chat_invoke, get_llm

    llm = get_llm(temperature=0.0)
    user_msg = f"派单对象事件:\n标题: {title}\n目标: {goal}"
    response = chat_invoke(llm, [_SCREEN_SYSTEM_PROMPT, user_msg], node="trigger_screen")
    text = getattr(response, "content", "") or ""
    return _parse_judgment(text)


def _parse_judgment(text: str) -> dict[str, Any]:
    """解析 LLM 输出的 JSON。解析失败抛 ValueError(带原文), 不静默。"""
    stripped = (text or "").strip()
    # 宽容 Markdown 代码围栏
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.startswith("json"):
            stripped = stripped[4:]
        stripped = stripped.strip()
    start, end = stripped.find("{"), stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"LLM 二筛输出不含 JSON: {text!r}")
    parsed = json.loads(stripped[start : end + 1])
    if not isinstance(parsed, dict) or "accept" not in parsed:
        raise ValueError(f"LLM 二筛输出缺 accept 字段: {text!r}")
    parsed["accept"] = bool(parsed["accept"])
    return parsed


def screen_pending_with_llm(*, limit: int | None = None) -> dict[str, int]:
    """巡检心跳轮的第二级过滤。开关关闭 → 零行为。

    Returns:
        {"screened": n, "accepted": n, "skipped": n, "llm_unavailable": n}
    """
    from app import settings_store

    if not settings_store.is_switch_enabled("super_agent.trigger"):
        return {"screened": 0, "accepted": 0, "skipped": 0, "llm_unavailable": 0}

    limit = settings.TRIGGER_LLM_MAX_PER_ROUND if limit is None else limit
    rows = claim_pending_llm(limit)
    screened = accepted = skipped = llm_unavailable = 0
    for row in rows:
        payload = json.loads(row["payload_json"] or "{}")
        title = payload.get("title") or ""
        goal = payload.get("goal") or ""
        source = row["source"]
        event_id = row["event_id"]
        try:
            judgment = _judge_with_llm(title, goal)
        except Exception as exc:  # noqa: BLE001 - 暂时故障保持待筛(设计思路 2)
            logger.warning(
                "[trigger] 二筛 LLM 不可用 inbox=%s: %s: %s",
                row["id"],
                type(exc).__name__,
                exc,
            )
            set_screened(
                row["id"],
                status=STATUS_PENDING_LLM,
                llm_result=f"llm_unavailable: {type(exc).__name__}: {exc}",
            )
            llm_unavailable += 1
            continue
        screened += 1
        if not judgment.get("accept"):
            skipped += 1
            set_screened(
                row["id"],
                status=STATUS_SKIPPED,
                llm_result=f"LLM 拒绝: {judgment.get('reason', '')}",
            )
            continue
        # 采纳 → 建任务入队(dedup 沿用 webhook 的键, 上游重试不会双建)
        from app.tasks import queue as q

        dedup_key = f"hook:{source}:{event_id}" if event_id else None
        try:
            res = q.enqueue(
                title=title,
                goal=goal,
                acceptance_criteria=payload.get("acceptance_criteria") or "",
                employee_id=payload.get("employee_id") or "",
                source="event",
                created_by=payload.get("created_by") or "system",
                dedup_key=dedup_key,
            )
        except q.QueueConflict as exc:
            skipped += 1
            set_screened(
                row["id"],
                status=STATUS_SKIPPED,
                llm_result=f"dedup_conflict: {exc}",
            )
            continue
        except Exception as exc:  # noqa: BLE001 - 建任务失败 ≠ 二筛失败
            logger.error("[trigger] 建任务失败 inbox=%s: %s", row["id"], exc)
            set_screened(
                row["id"],
                status=STATUS_FAILED_CREATE,
                llm_result=f"create_failed: {type(exc).__name__}: {exc}",
            )
            continue
        accepted += 1
        set_screened(
            row["id"],
            status=STATUS_ACCEPTED,
            llm_result=f"LLM 采纳: {judgment.get('reason', '')}",
            task_id=res.task_id,
        )
    return {
        "screened": screened,
        "accepted": accepted,
        "skipped": skipped,
        "llm_unavailable": llm_unavailable,
    }


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys
    import tempfile
    from pathlib import Path

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vrstaff_inbox_") as tmp:
        settings.SQLITE_PATH = str(Path(tmp) / "inbox.db")
        ensure_schema()
        i1 = record(
            source="web",
            event_id="e1",
            payload={"title": "t"},
            prefilter_result="预筛通过",
            status=STATUS_PENDING_LLM,
        )
        dup = record(
            source="web",
            event_id="e1",
            payload={"title": "t"},
            prefilter_result="预筛通过",
            status=STATUS_PENDING_LLM,
        )
        if dup is not None:
            problems.append("重复 (source,event_id) 应返回 None")
        record(
            source="web",
            event_id="e2",
            payload={"title": "spam"},
            prefilter_result="预筛拒绝: 命中噪音词",
            status=STATUS_SKIPPED,
        )
        counts = funnel_counts()
        if counts["received"] != 2 or counts["prefilter_passed"] != 1:
            problems.append(f"漏斗口径不对: {counts}")
        assert i1 is not None, "insert 成功后 id 不应为 None"
        set_screened(i1, status=STATUS_ACCEPTED, llm_result="ok", task_id="task_x")
        counts = funnel_counts()
        if counts["task_created"] != 1:
            problems.append(f"建任务计数不对: {counts}")
        j = _parse_judgment('```json\n{"accept": true, "reason": "r"}\n```')
        if j.get("accept") is not True:
            problems.append(f"围栏 JSON 解析失败: {j}")
        try:
            _parse_judgment("我觉得可以")
            problems.append("非 JSON 输出应抛 ValueError")
        except ValueError:
            pass

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: trigger_inbox 落箱/漏斗/解析 全部通过")
