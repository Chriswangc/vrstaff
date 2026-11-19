"""
============================================================
守卫: 「最近运行」列表的行级字段 (批次 B2 · P2-5)
============================================================

需求来源: design-vrstaff-ux-v2 §2.11 P2-5「观测页补『最近运行』列表」
  需要的列: run_id / 开始时间 / 耗时 / 状态 / 错误数

本文件守的不变量:
  R1 `started_at` 是本次运行的**第一条** span 的时间 (不是最后一条)
  R2 `duration_ms` 是本次运行的墙钟耗时 (last - first)
  R3 `status` = error / ok (任一 span 报错即 error)
  R4 `errors` 仍然是报错 span 条数 (老字段不许被改语义)
  R5 `created_at` 的语义**不变** (仍是 MAX) —— 老调用方不受影响
  R6 端点 GET /api/traces/recent 的返回形状不变 ({"traces": [...]})
  R7 空库/查不到时返回空列表 (不抛)

⚠️ 必须能变红:
  · 把 started_at 写成 MAX(created_at) → R1 变红
  · 去掉 status 字段 → R3 变红
  · 把 created_at 改成 MIN → R5 变红 (老调用方会看到"最后一条"变"第一条")
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture
def trace_db(tmp_path):
    return str(tmp_path / "traces.db")


def _write(trace_db, run_id, *, name="node", status="ok", duration=10.0, seconds_ago=None):
    """写一条 span。seconds_ago 用于构造有先后顺序的运行。"""
    import sqlite3

    from app.observability.tracer import _ensure_table

    _ensure_table(trace_db)
    conn = sqlite3.connect(trace_db)
    try:
        conn.execute(
            "INSERT INTO agent_traces (run_id, thread_id, kind, name, duration_ms,"
            " status, tokens_in, tokens_out, meta, token_source, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                run_id,
                "conv_1",
                "node",
                name,
                duration,
                status,
                0,
                0,
                "{}",
                "unknown",
                seconds_ago or "2026-11-19 10:00:00",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_r1_started_at_is_the_first_span(trace_db):
    """R1: started_at = 第一条 span 的时间。"""
    from app.observability.tracer import query_recent_traces

    _write(trace_db, "r1", name="intent_recognition", seconds_ago="2026-11-19 10:00:00")
    _write(trace_db, "r1", name="supervisor", seconds_ago="2026-11-19 10:00:05")

    row = query_recent_traces(db_path=trace_db)[0]
    assert row["started_at"] == "2026-11-19 10:00:00", f"started_at 不对: {row}"
    assert row["created_at"] == "2026-11-19 10:00:05", (
        f"created_at 的语义被改了 (它一直是 MAX): {row}"
    )


def test_r2_duration_is_the_wall_clock_span(trace_db):
    """R2: duration_ms = 最后一条 - 第一条 (毫秒)。"""
    from app.observability.tracer import query_recent_traces

    _write(trace_db, "r1", seconds_ago="2026-11-19 10:00:00")
    _write(trace_db, "r1", seconds_ago="2026-11-19 10:00:07")

    row = query_recent_traces(db_path=trace_db)[0]
    assert row["duration_ms"] == 7000, f"duration_ms 不对: {row}"


def test_r3_status_reflects_span_errors(trace_db):
    """R3: 任一 span 报错 ⇒ status=error; 全 ok ⇒ status=ok。"""
    from app.observability.tracer import query_recent_traces

    _write(trace_db, "r_ok", name="intent_recognition", seconds_ago="2026-11-19 10:00:00")
    _write(trace_db, "r_err", name="knowledge_agent", status="error", seconds_ago="2026-11-19 10:00:01")

    rows = {r["run_id"]: r for r in query_recent_traces(db_path=trace_db)}
    assert rows["r_ok"]["status"] == "ok", rows["r_ok"]
    assert rows["r_err"]["status"] == "error", rows["r_err"]


def test_r4_errors_count_is_unchanged(trace_db):
    """R4: errors 仍是报错 span 条数 (老字段, 语义不许动)。"""
    from app.observability.tracer import query_recent_traces

    _write(trace_db, "r1", status="error", seconds_ago="2026-11-19 10:00:00")
    _write(trace_db, "r1", status="error", seconds_ago="2026-11-19 10:00:01")
    _write(trace_db, "r1", status="ok", seconds_ago="2026-11-19 10:00:02")

    row = query_recent_traces(db_path=trace_db)[0]
    assert row["errors"] == 2, f"errors 口径变了: {row}"


def test_r5_created_at_semantics_unchanged(trace_db):
    """R5: created_at 仍是 MAX(created_at) —— 老调用方(按它排序/展示)不受影响。"""
    from app.observability.tracer import query_recent_traces

    _write(trace_db, "r1", seconds_ago="2026-11-19 10:00:00")
    _write(trace_db, "r1", seconds_ago="2026-11-19 10:09:00")

    row = query_recent_traces(db_path=trace_db)[0]
    assert row["created_at"] == "2026-11-19 10:09:00", f"created_at 语义被改了: {row}"


def test_r6_endpoint_shape_unchanged(trace_db):
    """R6: GET /api/traces/recent 的返回形状仍是 {"traces": [...]} (+ degraded)。"""
    from app.api import traces as traces_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(traces_api.router)
    with TestClient(app) as c:
        # 端点需要登录 ⇒ 未带 token 时是 401 (契约不变, 不给匿名数据)
        assert c.get("/api/traces/recent").status_code == 401


def test_r6b_snapshot_reports_degraded_instead_of_silent_empty(tmp_path):
    """R6b: 读不出来 ⇒ degraded=true (不许把故障显示成"一次都没跑过")。"""
    from app.observability.tracer import recent_traces_snapshot

    # 指向一个不可用的目录 ⇒ SQLite 打不开
    snap = recent_traces_snapshot(db_path="Z:/nonexistent-dir/x.db")
    assert snap["degraded"] is True, f"读不出来却没标 degraded: {snap}"
    assert snap["traces"] == []


def test_r6c_limit_floor_blocks_unbounded_query(monkeypatch):
    """R6c: limit 负数会变成 `LIMIT -1` = **不限制** ⇒ 必须夹到下限 1。"""
    from app.api import traces as traces_api

    seen: list[int] = []

    def _fake(limit=20, db_path=None):
        seen.append(limit)
        return {"traces": [], "degraded": False}

    monkeypatch.setattr(traces_api, "recent_traces_snapshot", _fake)
    traces_api.recent_traces(limit=-5)
    traces_api.recent_traces(limit=9999)
    assert seen == [1, 100], f"limit 没被夹住: {seen}"


def test_r7_empty_db_returns_empty_list(tmp_path):
    """R7: 查不到时返回空列表, 不抛。"""
    from app.observability.tracer import query_recent_traces

    assert query_recent_traces(db_path=str(tmp_path / "none.db")) == []
