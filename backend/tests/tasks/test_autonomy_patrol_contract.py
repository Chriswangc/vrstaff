"""
============================================================
守卫: 「自主运行」端点的 **patrol 段契约** (批次 B2 · B-01 契约确认)
============================================================

B0-1 已经在 `GET /api/observability/autonomy` 加了 patrol 段, 但**契约**
(字段语义 / 降级口径 / 前端怎么消费) 只散在代码注释里, 前端无从对照。

本文件把契约**变成可执行的**:
  C1 段形状: 字段**不多不少** (前端按这个类型写 TS)
  C2 降级口径: 源取不到时布尔字段是 **None(未知)**, 不是 False(没有)
     —— "取不到"显示成"没有"就是在替后端编结论
  C3 健康态: 布尔字段是真 bool, 不是字符串/数字
  C4 列表字段: switches_on / blockers 都是字符串数组
  C5 语义: running == scheduler_enabled and loop_alive
  C6 语义: 没落过心跳 ⇒ last_patrol_at / last_patrol_produced 都是 None
     (null = 从没落过心跳; false = 落过但那轮没产出 —— 两回事)
  C7 端点恒 200, patrol 段恒在

⚠️ 必须能变红:
  · 把降级占位里的 None 改成 False → C2 变红
  · 把 patrol 段从响应里删掉 → C1/C7 变红
  · 把 last_patrol_produced 的 None 改成 False → C6 变红
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

#: patrol 段的**契约字段**(前端按这个写 TS interface)
CONTRACT_KEYS = {
    "scheduler_enabled",
    "loop_alive",
    "running",
    "last_patrol_at",
    "last_patrol_produced",
    "last_patrol_detail",
    "switches_on",
    "blockers",
    "degraded",
}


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


def _patrol(client, headers) -> dict:
    r = client.get("/api/observability/autonomy", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "patrol" in body, "响应里没有 patrol 段"
    return body["patrol"]


# ---------------------------------------------------------------- C1/C7
def test_c1_patrol_section_shape_is_exact(client, admin_headers):
    """C1/C7: patrol 段的字段**不多不少** —— 前端按它写 TS 类型。"""
    patrol = _patrol(client, admin_headers)
    assert set(patrol) == CONTRACT_KEYS, (
        f"patrol 段字段与契约不符: 多={set(patrol) - CONTRACT_KEYS} "
        f"少={CONTRACT_KEYS - set(patrol)}"
    )


# ---------------------------------------------------------------- C2
def test_c2_degraded_source_reports_unknown_not_false(client, admin_headers, monkeypatch):
    """C2: 源取不到 ⇒ 布尔字段是 None(未知), 不是 False(没有)。"""
    from app.api import autonomy as autonomy_api

    def _boom():
        raise RuntimeError("巡检状态读不出来")

    monkeypatch.setattr(autonomy_api, "_patrol_status", _boom)

    patrol = _patrol(client, admin_headers)
    assert patrol["degraded"] is True, "源失败了却没标 degraded"
    for key in ("scheduler_enabled", "loop_alive", "running", "last_patrol_produced"):
        assert patrol[key] is None, (
            f"降级时 {key} 必须是 None(未知), 实际 {patrol[key]!r} —— "
            "写成 False 会让面板显示「巡检没在跑」, 而真实情况是「读不出来」"
        )
    assert patrol["last_patrol_at"] is None
    assert patrol["last_patrol_detail"] == {}
    assert patrol["switches_on"] == []
    assert patrol["blockers"] == []


# ---------------------------------------------------------------- C3
def test_c3_healthy_booleans_are_real_bools(client, admin_headers):
    """C3: 健康态下布尔字段是真 bool。"""
    patrol = _patrol(client, admin_headers)
    assert patrol["degraded"] is False
    for key in ("scheduler_enabled", "loop_alive", "running"):
        assert isinstance(patrol[key], bool), f"{key} 不是 bool: {patrol[key]!r}"


# ---------------------------------------------------------------- C4
def test_c4_list_fields_are_string_lists(client, admin_headers):
    """C4: switches_on / blockers 都是字符串数组(前端 map 渲染的前提)。"""
    patrol = _patrol(client, admin_headers)
    assert isinstance(patrol["switches_on"], list)
    assert isinstance(patrol["blockers"], list)
    assert all(isinstance(x, str) for x in patrol["switches_on"])
    assert all(isinstance(x, str) for x in patrol["blockers"])


# ---------------------------------------------------------------- C5
def test_c5_running_is_scheduler_and_loop(client, admin_headers, monkeypatch):
    """C5: running == scheduler_enabled and loop_alive。"""
    from app.tasks import patrol as patrol_mod

    for scheduler, alive in ((True, True), (True, False), (False, True), (False, False)):
        monkeypatch.setattr(patrol_mod, "_LOOP_ALIVE", alive, raising=False)
        monkeypatch.setattr(
            "app.config.settings.TASK_SCHEDULER_ENABLED", scheduler, raising=False
        )
        status = patrol_mod.status()
        assert status["running"] == (scheduler and alive), (
            f"scheduler={scheduler} alive={alive} ⇒ running={status['running']}"
        )


# ---------------------------------------------------------------- C6
def test_c6_no_heartbeat_means_null_not_false(client, admin_headers):
    """C6: 从没落过心跳 ⇒ last_patrol_at / last_patrol_produced 都是 None。

    ⭐ null = "从没落过心跳"(未知); false = "落过, 但那轮没产出"(确实没有)。
      前端把 null 显示成 false 就是在替后端断言"巡检什么都没干"。
    """
    patrol = _patrol(client, admin_headers)
    assert patrol["last_patrol_at"] is None, f"没落过心跳却有时间: {patrol}"
    assert patrol["last_patrol_produced"] is None, (
        f"没落过心跳却报 produced={patrol['last_patrol_produced']!r} —— "
        "null(未知) 与 false(没有) 是两回事"
    )
