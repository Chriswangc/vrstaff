"""
================================================================
测试: 运行时开关基建（app_settings KV 表 + settings API）
================================================================
Super-agent 架构对齐 批次 1 的守卫（specs/super-agent-alignment-spec.md §2）。

守的不变量:
  S1  键白名单: 白名单外的键写入一律拒绝（API 回 400, store 回 False）——
      "可写任意配置"是隐藏注入面, 不许存在。
  S2  读路径自建表: 全新库上第一个 GET 不炸（"读任务的函数必须自己保证
      表存在"先例）; 缺行回落 config 默认值（全 False）。
  S3  TTL 缓存生效与精确失效: 窗口内读缓存; set 后该键立即读到新值
      （写路径必须主动失效）, 其他键不受影响。
  S4  逃生舱: 默认（无表无行）四个开关全 False —— 机制挂钩点看到的是
      "关", 与未上线行为一致。
  S5  API 权限: 非 admin（无 user:manage）→ 401/403; admin 可读写。
  S6  开关清单与文案同源: SUPER_AGENT_SWITCH_KEYS 里每个键都有管理页
      说明（加开关忘配文案 = 管理页出现无声行）。
================================================================
"""

import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture(autouse=True)
def _clean_switches(tmp_db_path):
    """每个用例干净开局: 清缓存 + 清表（tmp_db_path 已隔离库路径）。"""
    from app import settings_store

    settings_store.reset_for_tests()
    yield
    settings_store.invalidate_switch_cache()


@pytest.fixture
def client(tmp_db_path):
    from app.modules.auth import router as auth_api
    from app.modules.settings import router as settings_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(settings_api.router)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin_headers(client):
    from app.modules.admin import router as admin_api

    pwd = admin_api.seed_initial_admin()
    assert pwd is not None
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ---------------------------------------------------------------- S1 白名单
def test_rejects_unknown_key_on_write():
    from app import settings_store

    assert settings_store.set_switch("evil.key", True) is False
    assert settings_store.set_switch("", True) is False


def test_api_rejects_unknown_key_with_400(client, admin_headers):
    r = client.put("/api/settings/super_agent.nope", headers=admin_headers, json={"value": True})
    assert r.status_code == 400, r.text


def test_unknown_key_reads_false_without_raising():
    from app import settings_store

    assert settings_store.is_switch_enabled("not.in.whitelist") is False


# ---------------------------------------------------------------- S2 自建表 + 默认值
def test_read_on_fresh_db_returns_defaults():
    from app import settings_store

    switches = settings_store.get_all_switches()
    assert switches == {
        "super_agent.watchdog": False,
        "super_agent.context_budget": False,
    }


# ---------------------------------------------------------------- S3 TTL 缓存
def test_write_is_visible_immediately_and_survives_cache():
    from app import settings_store

    assert settings_store.is_switch_enabled("super_agent.watchdog") is False
    settings_store.set_switch("super_agent.watchdog", True)
    # 写路径必须主动失效缓存 —— 否则挂钩点在一个 TTL 窗口内仍读到旧值
    assert settings_store.is_switch_enabled("super_agent.watchdog") is True
    # 其他键不受影响
    assert settings_store.is_switch_enabled("super_agent.context_budget") is False


def test_cache_holds_value_within_ttl():
    from app import settings_store

    settings_store.set_switch("super_agent.context_budget", True)
    # ⚠️ 先读一次把值装进缓存（set_switch 只写库不填缓存 —— 与产品一致:
    #   缓存是读路径的, 只有读过才有得缓存）
    assert settings_store.is_switch_enabled("super_agent.context_budget") is True
    # 直接改库（绕过 set_switch 的缓存失效）→ TTL 窗口内仍读缓存旧值
    # ⭐ 切片 5.3: 存储底座是 PostgreSQL ⇒ 直连走适配层（app.storage.dbx）
    from app.storage import dbx

    conn = dbx.connect()
    try:
        conn.execute("UPDATE app_settings SET value='false' WHERE key='super_agent.context_budget'")
        conn.commit()
    finally:
        conn.close()
    assert settings_store.is_switch_enabled("super_agent.context_budget") is True
    # 失效后再读 → 见到库里的新值
    settings_store.invalidate_switch_cache("super_agent.context_budget")
    assert settings_store.is_switch_enabled("super_agent.context_budget") is False


# ---------------------------------------------------------------- S4 逃生舱
def test_switch_off_by_default_is_the_escape_hatch():
    """机制挂钩点都调 is_switch_enabled; 默认 False = 行为与未上线一致。

    ⚠️ 2026-12-06 切片 1: `super_agent.speculative` 已摘除（机制随旧编排退役）。
    ⚠️ 2026-12-07 切片 3: `super_agent.trigger` 也摘除（决策 39：事件入口
       只留一条 ⇒ 收件箱与 LLM 二筛删除 ⇒ 这个开关**零读者**）。
       ⇒ 清单里只剩两个开关。
    """
    from app import settings_store

    for key in (
        "super_agent.watchdog",
        "super_agent.context_budget",
    ):
        assert settings_store.is_switch_enabled(key) is False, key


# ---------------------------------------------------------------- S5 API 权限
def test_api_requires_admin(client):
    r = client.get("/api/settings")
    assert r.status_code in (401, 403), r.text
    r = client.put("/api/settings/super_agent.watchdog", json={"value": True})
    assert r.status_code in (401, 403), r.text


def test_api_roundtrip(client, admin_headers):
    r = client.get("/api/settings", headers=admin_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    keys = [s["key"] for s in body["switches"]]
    assert keys == [
        "super_agent.watchdog",
        "super_agent.context_budget",
    ]
    assert all(s["description"] for s in body["switches"]), "每个开关都有管理页说明"

    r = client.put(
        "/api/settings/super_agent.context_budget",
        headers=admin_headers,
        json={"value": True},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"key": "super_agent.context_budget", "value": True}

    r = client.get("/api/settings", headers=admin_headers)
    by_key = {s["key"]: s["value"] for s in r.json()["switches"]}
    assert by_key["super_agent.context_budget"] is True
    assert by_key["super_agent.watchdog"] is False


# ---------------------------------------------------------------- S6 清单同源
def test_switch_keys_and_descriptions_are_in_sync():
    from app.config import settings as cfg
    from app.modules.settings.router import SWITCH_DESCRIPTIONS

    assert set(SWITCH_DESCRIPTIONS) == set(cfg.SUPER_AGENT_SWITCH_KEYS)
    assert set(cfg.SUPER_AGENT_SWITCH_DEFAULTS) == set(cfg.SUPER_AGENT_SWITCH_KEYS)
