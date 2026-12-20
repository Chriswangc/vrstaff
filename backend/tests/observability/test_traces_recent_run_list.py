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
  R8 thread_id (= conversation_id) 只对有 user:read:any 的调用者可见 ——
     观测字段 (耗时 / token / 错误) 对所有人不变 (2026-12-05 评审修复, P0)

⚠️ 必须能变红:
  · 把 started_at 写成 MAX(created_at) → R1 变红
  · 去掉 status 字段 → R3 变红
  · 把 created_at 改成 MIN → R5 变红 (老调用方会看到"最后一条"变"第一条")
  · 让 recent_traces 不再按权限脱敏 thread_id → R8 变红
"""

import os
import sys
from datetime import UTC, datetime
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# ⭐ 切片 5.5: `trace_db` 夹具**统一由 `tests/conftest.py` 提供**
#   (每次用例前后 TRUNCATE agent_traces) ⇒ 本文件**不得**再定义一份。

#: 固定的两个时间点 (UTC) —— 用来造"有先后顺序"的运行。
_T0 = datetime(2026, 11, 19, 10, 0, 0, tzinfo=UTC)
_T5 = datetime(2026, 11, 19, 10, 0, 5, tzinfo=UTC)
_T7 = datetime(2026, 11, 19, 10, 0, 7, tzinfo=UTC)
_T1 = datetime(2026, 11, 19, 10, 0, 1, tzinfo=UTC)
_T2 = datetime(2026, 11, 19, 10, 0, 2, tzinfo=UTC)
_T9 = datetime(2026, 11, 19, 10, 9, 0, tzinfo=UTC)


def _write(run_id, *, name="node", status="ok", duration=10.0, created_at=None):
    """写一条 span。created_at 用于构造有先后顺序的运行。

    ⚠️ 切片 5.5: PG 的 `created_at` 是 **timestamptz** ⇒ 读出来是带时区的
       datetime 对象（不是 SQLite 时代那种字符串）⇒ 断言改比 datetime。
    """
    from app.storage import dbx

    conn = dbx.connect()
    try:
        conn.execute(
            "INSERT INTO agent_traces (run_id, thread_id, kind, name, duration_ms,"
            " status, tokens_in, tokens_out, meta, token_source, created_at)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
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
                created_at or _T0,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_r1_started_at_is_the_first_span(trace_db):
    """R1: started_at = 第一条 span 的时间。"""
    from app.observability.tracer import query_recent_traces

    _write("r1", name="intent_recognition", created_at=_T0)
    _write("r1", name="supervisor", created_at=_T5)

    row = query_recent_traces()[0]
    assert row["started_at"] == _T0, f"started_at 不对: {row}"
    assert row["created_at"] == _T5, f"created_at 的语义被改了 (它一直是 MAX): {row}"


def test_r2_duration_is_the_wall_clock_span(trace_db):
    """R2: duration_ms = 最后一条 - 第一条 (毫秒)。"""
    from app.observability.tracer import query_recent_traces

    _write("r1", created_at=_T0)
    _write("r1", created_at=_T7)

    row = query_recent_traces()[0]
    assert row["duration_ms"] == 7000, f"duration_ms 不对: {row}"


def test_r3_status_reflects_span_errors(trace_db):
    """R3: 任一 span 报错 ⇒ status=error; 全 ok ⇒ status=ok。"""
    from app.observability.tracer import query_recent_traces

    _write("r_ok", name="intent_recognition", created_at=_T0)
    _write("r_err", name="knowledge_agent", status="error", created_at=_T1)

    rows = {r["run_id"]: r for r in query_recent_traces()}
    assert rows["r_ok"]["status"] == "ok", rows["r_ok"]
    assert rows["r_err"]["status"] == "error", rows["r_err"]


def test_r4_errors_count_is_unchanged(trace_db):
    """R4: errors 仍是报错 span 条数 (老字段, 语义不许动)。"""
    from app.observability.tracer import query_recent_traces

    _write("r1", status="error", created_at=_T0)
    _write("r1", status="error", created_at=_T1)
    _write("r1", status="ok", created_at=_T2)

    row = query_recent_traces()[0]
    assert row["errors"] == 2, f"errors 口径变了: {row}"


def test_r5_created_at_semantics_unchanged(trace_db):
    """R5: created_at 仍是 MAX(created_at) —— 老调用方(按它排序/展示)不受影响。"""
    from app.observability.tracer import query_recent_traces

    _write("r1", created_at=_T0)
    _write("r1", created_at=_T9)

    row = query_recent_traces()[0]
    assert row["created_at"] == _T9, f"created_at 语义被改了: {row}"


def test_r6_endpoint_shape_unchanged(trace_db):
    """R6: GET /api/traces/recent 的返回形状仍是 {"traces": [...]} (+ degraded)。"""
    from app.modules.traces import router as traces_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(traces_api.router)
    with TestClient(app) as c:
        # 端点需要登录 ⇒ 未带 token 时是 401 (契约不变, 不给匿名数据)
        assert c.get("/api/traces/recent").status_code == 401


def test_r6b_snapshot_reports_degraded_instead_of_silent_empty(trace_db, monkeypatch):
    """R6b: 读不出来 ⇒ degraded=true (不许把故障显示成"一次都没跑过")。

    ⚠️ 切片 5.5：**性质改写**。原来触发降级的方式是"指向一个不存在的目录
    ⇒ SQLite 打不开那个文件"。PG 时代没有"库文件路径"这回事 ⇒ 改成
    **让连接本身失败**（账本读不出来）—— 这才是线上真实会遇到的形态。
    守的性质不变: **读不出来 ≠ 真的没有数据**, 前端必须能区分。
    """
    from app.observability import tracer

    def _boom(*_args, **_kwargs):
        raise RuntimeError("账本读不出来")

    monkeypatch.setattr(tracer, "dbx", SimpleNamespace(connect=_boom))

    snap = tracer.recent_traces_snapshot()
    assert snap["degraded"] is True, f"读不出来却没标 degraded: {snap}"
    assert snap["traces"] == []


def test_r6c_limit_floor_blocks_unbounded_query(monkeypatch):
    """R6c: limit 负数会变成 `LIMIT -1` = **不限制** ⇒ 必须夹到下限 1。"""
    from app.modules.traces import router as traces_api
    from app.api.deps import UserContext

    seen: list[int] = []

    def _fake(limit=20):
        seen.append(limit)
        return {"traces": [], "degraded": False}

    monkeypatch.setattr(traces_api, "recent_traces_snapshot", _fake)
    viewer = UserContext(id="u1", username="viewer", roles=["viewer"])
    traces_api.recent_traces(limit=-5, user=viewer)
    traces_api.recent_traces(limit=9999, user=viewer)
    assert seen == [1, 100], f"limit 没被夹住: {seen}"


def _user(*permissions: str):
    from app.api.deps import UserContext

    return UserContext(id="u1", username="u1", permissions=set(permissions))


def test_r8_plain_user_does_not_see_thread_ids(monkeypatch):
    """R8: 没有user:read:any ⇒ thread_id 置 None, 其余字段一个不少。

    thread_id 就是 conversation_id —— 它原先对所有登录用户原样下发, 等于一个
    「枚举别人会话 id」的接口 (拿到 id 就能去续写别人的会话)。
    """
    from app.modules.traces import router as traces_api

    row = {
        "run_id": "run-1",
        "thread_id": "conv_secret_of_other_user",
        "started_at": "2026-12-05 10:00:00",
        "created_at": "2026-12-05 10:00:03",
        "duration_ms": 3000,
        "span_count": 4,
        "errors": 0,
        "status": "ok",
    }
    monkeypatch.setattr(
        traces_api,
        "recent_traces_snapshot",
        lambda limit=20: {"traces": [dict(row)], "degraded": False},
    )

    out = traces_api.recent_traces(limit=5, user=_user())

    assert out["traces"][0]["thread_id"] is None, "普通用户不该看到别人的会话 id"
    assert {k: v for k, v in out["traces"][0].items() if k != "thread_id"} == {
        k: v for k, v in row.items() if k != "thread_id"
    }, "脱敏只许动 thread_id —— 观测字段 (耗时/错误/状态) 必须原样"
    assert out["degraded"] is False, "降级标志不许被脱敏改写"


def test_r8b_user_with_read_any_still_sees_thread_ids(monkeypatch):
    """R8b: 有 user:read:any (查看所有用户对话) 的调用者照常看到 thread_id。"""
    from app.modules.traces import router as traces_api

    row = {"run_id": "run-1", "thread_id": "conv_abc", "status": "ok"}
    monkeypatch.setattr(
        traces_api,
        "recent_traces_snapshot",
        lambda limit=20: {"traces": [dict(row)], "degraded": False},
    )

    out = traces_api.recent_traces(limit=5, user=_user("user:read:any"))

    assert out["traces"][0]["thread_id"] == "conv_abc"
    # 入参列表本身不被就地修改 (调用方可能还持有它)
    source = [{"thread_id": "conv_abc"}]
    assert traces_api.redact_thread_ids(source, False) == [{"thread_id": None}]
    assert source == [{"thread_id": "conv_abc"}], "脱敏必须返回新列表, 不许就地改入参"


def test_r7_empty_db_returns_empty_list(trace_db):
    """R7: 查不到时返回空列表, 不抛。

    ⚠️ 切片 5.5：**性质改写**。原来靠"库文件不存在"（`none.db` 那个路径
    从没被创建过）触发空列表。PG 时代"库不存在"这个前提**不成立**
    （连的是测试库，表由 Alembic 建好）⇒ 改成等价前提
    **「表被清空 ⇒ 没有数据」**：`trace_db` 夹具在用例前 TRUNCATE 了
    `agent_traces` ⇒ 这正是"确实没有运行"的形态 ⇒ 返回空列表、不抛。
    """
    from app.observability.tracer import query_recent_traces

    assert query_recent_traces() == []
