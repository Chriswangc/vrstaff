"""
================================================================
测试: 「自主运行」观测端点（GET /api/observability/autonomy）
================================================================
Super-agent 架构对齐 批次 6 的守卫（specs/super-agent-alignment-spec.md §7）。

守的不变量:
  A1  ⭐ 恒 200 + body 说真话: 这是**部分失败的数据端点**(健康语义
      分界线) —— 单源失败不得变 503 把整页打成错误页; 该源 degraded=true。
  A2  三源齐全: watchdog 事件流 / trigger 漏斗 / speculative 任务列表,
      外加机制开关快照 —— 面板一次拉全。
  A3  权限: task:read 才能看(任务域数据)。
  A4  数据真: 预置一条 watchdog 事件 + 一条收件 + 一个投机任务,
      端点必须原样带出(不许"看起来有面板"而数据是空的)。
================================================================
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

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


@pytest.fixture
def client(tmp_db_path):
    from app.api import auth as auth_api
    from app.api import autonomy as autonomy_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(autonomy_api.router)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin_headers(client):
    from app.api import admin as admin_api

    pwd = admin_api.seed_initial_admin()
    assert pwd is not None
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ---------------------------------------------------------------- A3 权限
def test_requires_task_read(client):
    r = client.get("/api/observability/autonomy")
    assert r.status_code in (401, 403)


# ---------------------------------------------------------------- A1/A2/A4
def test_snapshot_200_with_truthful_degradation(client, admin_headers):
    r = client.get("/api/observability/autonomy", headers=admin_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("watchdog", "trigger", "speculative", "switches"):
        assert key in body, key
    # 全新库上各源健康(表都建出来了) —— degraded 只在真失败时为 true
    assert body["watchdog"]["degraded"] is False
    assert body["trigger"]["degraded"] is False
    assert body["speculative"]["degraded"] is False
    assert body["switches"]["degraded"] is False
    # 开关快照是真读(默认全 False), 不是写死的假数据
    assert body["switches"]["values"]["super_agent.watchdog"] is False


def test_snapshot_carries_real_data(client, admin_headers):
    from app import settings_store
    from app.tasks import repo, trigger_inbox

    # 预置: 一个 EXECUTING 停滞任务被看门狗判罚 + 一条收件 + 一个投机任务
    settings_store.set_switch("super_agent.watchdog", True)
    settings_store.set_switch("super_agent.speculative", True)
    tid = repo.create_task(title="停滞任务", goal="g", employee_id="it_support", source="manual")
    for f, t in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"), ("PLANNED", "EXECUTING")):
        repo.compare_and_set_status(tid, from_status=f, to_status=t, actor="t", reason="t")
    import sqlite3
    from datetime import UTC, datetime, timedelta

    from app.config import settings as cfg

    old = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    conn = sqlite3.connect(cfg.SQLITE_PATH)
    try:
        conn.execute("UPDATE task_events SET created_at = ? WHERE task_id = ?", (old, tid))
        conn.commit()
    finally:
        conn.close()
    # 真跑一轮看门狗扫描 —— 事件是判罚的产物, 不跑 sweep 当然没有
    from app.tasks.watchdog import sweep_stalled_tasks

    sweep_result = sweep_stalled_tasks()
    assert sweep_result["retried"], f"预置的停滞任务应被判罚重试: {sweep_result}"
    trigger_inbox.record(
        source="web",
        event_id="evt-1",
        payload={"title": "t"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    spec_tid = repo.create_task(
        title="[投机] 修打印机",
        goal="g",
        employee_id="it_support",
        source="speculative",
        conversation_id="c1",
    )

    r = client.get("/api/observability/autonomy", headers=admin_headers)
    body = r.json()
    wd = body["watchdog"]["events"]
    assert len(wd) == 1 and wd[0]["task_id"] == tid
    assert "停滞" in (wd[0]["reason"] or ""), "带出的是看门狗判罚原因"
    assert body["trigger"]["funnel"]["received"] == 1
    assert body["trigger"]["funnel"]["llm_pending"] == 1
    spec = body["speculative"]
    # ⭐ 切片 1.8-c：投机执行机制**已退役** ⇒ 这一段必须**说真话**：
    #   既不能说"有投机任务"（机制没了），也不能说"0 条"（那是谎报，
    #   含义是"跑过、一条没建出来"）⇒ 正确说法是「已退役」+ 计数为 None。
    assert spec["retired"] is True, f"投机段没说已退役: {spec}"
    assert spec["reason"], "退役必须给出理由（否则用户只看到一个空面板）"
    assert spec["tasks"] == [], f"机制已退役却还在报投机任务: {spec['tasks']}"
    # ⭐ 上面那条 `spec_tid` 那个任务**确实建在库里**（source="speculative"）
    #   ⇒ 它**不许**出现在已退役的段里（那会让人以为机制还在跑）。
    assert spec_tid not in {t["task_id"] for t in spec["tasks"]}
    counters = spec["counters"]
    assert all(v is None for v in counters.values()), (
        f"退役机制的计数必须是 None（未知）而不是 0: {counters}"
    )


def test_snapshot_single_source_failure_keeps_200(client, admin_headers, monkeypatch):
    """单源失败 → 该源 degraded=true + 200, 其它源照样说真话(验 A1)。"""
    from app.api import autonomy as autonomy_api

    def _boom():
        raise RuntimeError("trigger_inbox 表炸了")

    monkeypatch.setattr(autonomy_api, "_trigger_funnel", _boom)
    r = client.get("/api/observability/autonomy", headers=admin_headers)
    assert r.status_code == 200, "部分失败的数据端点不许 503"
    body = r.json()
    assert body["trigger"]["degraded"] is True
    assert body["watchdog"]["degraded"] is False, "单源失败不得拖垮其它源"
