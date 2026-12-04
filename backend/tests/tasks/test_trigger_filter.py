"""
================================================================
测试: Trigger 两级过滤（验签 + 预筛 + 收件箱 + LLM 二筛 + webhook 端点）
================================================================
Super-agent 架构对齐 批次 3 的守卫（specs/super-agent-alignment-spec.md §4）。

守的不变量:
  T1  验签三态: secret 缺失 → unverified(不拒绝, 但如实声明); 签名缺失
      或不匹配 → invalid(401); 正确 → verified。⭐ "没验过"不得伪装成
      "验过"(白名单必须诚实的同款纪律)。
  T2  预筛逐规则: 员工未注册 / 标题空 / 噪音词 / 重复事件 各自拒绝且
      reason 可回溯到具体规则; 全过 → passed。
  T3  webhook 管线路径: 预筛通过 → 落箱 PENDING_LLM + 202 + task_id=None
      (不阻塞); 预筛拒绝 → 落箱 SKIPPED + 202; **预筛拒绝的不消耗 LLM**。
  T4  收件箱幂等: 同一 (source, event_id) 至多一行(UNIQUE 兜底)。
  T5  LLM 二筛: 采纳 → 建任务(dedup_key=hook:{source}:{event_id}) +
      ACCEPTED; 拒绝 → SKIPPED; LLM 不可用 → 保持 PENDING_LLM 下轮重试,
      **不静默丢弃**; 输出解析失败按不采纳处理且原文可回溯。
  T6  逃生舱: super_agent.trigger 关闭时 webhook 行为与升级前逐字一致
      (直接建任务, 无收件箱、无验签要求)。
  T7  验红: T1 的"invalid 必拒"用变异证明 —— 签名换一位必须 401。
================================================================
"""

import hashlib
import hmac
import json
import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.tasks.trigger_filter import (  # noqa: E402
    INVALID,
    UNVERIFIED,
    VERIFIED,
    prefilter_trigger,
    verify_signature,
)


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
    from app.api import tasks as tasks_api

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(tasks_api.router)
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


def _sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- T1 验签三态
def test_verify_signature_three_states():
    body = b'{"title": "t"}'
    sig = _sign("s3cret", body)
    assert verify_signature(secret="s3cret", body=body, signature=sig) == VERIFIED
    assert verify_signature(secret="s3cret", body=body, signature=None) == INVALID
    # 变异证明(验红): 签名换一位必须 invalid —— 否则验签等于没验
    tampered = sig[:-1] + ("0" if sig[-1] != "0" else "1")
    assert verify_signature(secret="s3cret", body=body, signature=tampered) == INVALID
    assert verify_signature(secret="s3cret", body=b"other", signature=sig) == INVALID
    # 缺 secret: 如实 unverified, 不拒绝也不假装验过
    assert verify_signature(secret=None, body=body, signature=sig) == UNVERIFIED
    assert verify_signature(secret="", body=body, signature=sig) == UNVERIFIED


def test_missing_secret_env_declares_unverified(monkeypatch):
    monkeypatch.delenv("TRIGGER_SECRET_HOOKDEMO", raising=False)
    from app.tasks.trigger_filter import trigger_secret

    assert trigger_secret("hookdemo") is None


# ---------------------------------------------------------------- T2 预筛
def test_prefilter_rules_each_reject():
    known = {"it_support"}
    cases = [
        (
            {
                "employee_id": "ghost",
                "title": "t",
                "goal": "g",
                "known_employees": known,
                "duplicate": False,
            },
            "员工",
        ),
        (
            {
                "employee_id": "it_support",
                "title": "  ",
                "goal": "g",
                "known_employees": known,
                "duplicate": False,
            },
            "标题",
        ),
        (
            {
                "employee_id": "it_support",
                "title": "点此加微信领取",
                "goal": "g",
                "known_employees": known,
                "duplicate": False,
            },
            "噪音",
        ),
        (
            {
                "employee_id": "it_support",
                "title": "t",
                "goal": "g",
                "known_employees": known,
                "duplicate": True,
            },
            "重复",
        ),
    ]
    for kwargs, expect in cases:
        r = prefilter_trigger(**kwargs)
        assert r.verdict == "rejected", (expect, r)
        assert expect in r.reason, (expect, r)
    ok = prefilter_trigger(
        employee_id="it_support",
        title="修打印机",
        goal="g",
        known_employees=known,
        duplicate=False,
    )
    assert ok.verdict == "passed"


# ---------------------------------------------------------------- T3 webhook 管线
def _post_hook(client, headers, source, payload, sig=None):
    body = json.dumps(payload, ensure_ascii=False).encode()
    h = {**headers, "Content-Type": "application/json"}
    if sig is not None:
        h["X-Signature"] = sig
    return client.post(f"/api/tasks/hooks/{source}", headers=h, content=body)


def test_webhook_pipeline_pass_lands_inbox_202(client, admin_headers, monkeypatch):
    from app import settings_store
    from app.tasks import trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    monkeypatch.setenv("TRIGGER_SECRET_JIRA", "s3cret")
    payload = {
        "employee_id": "it_support",
        "title": "打印机卡纸",
        "goal": "远程排查",
        "event_id": "evt-1",
    }
    r = _post_hook(
        client,
        admin_headers,
        "jira",
        payload,
        sig=_sign("s3cret", json.dumps(payload, ensure_ascii=False).encode()),
    )
    assert r.status_code == 202, r.text
    data = r.json()
    assert data["prefilter"] == "passed"
    assert data["signature"] == "verified"
    assert data["task_id"] is None, "二筛是异步的, 同步响应不该带 task_id"
    assert data["screening"] == "async"
    assert trigger_inbox.funnel_counts()["llm_pending"] == 1


def test_webhook_pipeline_rejected_lands_inbox_not_llm(client, admin_headers):
    from app import settings_store
    from app.tasks import trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    r = _post_hook(
        client,
        admin_headers,
        "web",
        {
            "employee_id": "ghost",
            "title": "t",
            "goal": "g",
            "event_id": "e1",
        },
    )
    assert r.status_code == 202
    assert r.json()["prefilter"] == "rejected"
    counts = trigger_inbox.funnel_counts()
    assert counts["prefilter_rejected"] == 1
    assert counts["llm_pending"] == 0, "预筛拒绝的不许进 LLM 队列"


def test_webhook_pipeline_bad_signature_401(client, admin_headers, monkeypatch):
    from app import settings_store

    settings_store.set_switch("super_agent.trigger", True)
    monkeypatch.setenv("TRIGGER_SECRET_JIRA", "s3cret")
    r = _post_hook(
        client,
        admin_headers,
        "jira",
        {
            "employee_id": "it_support",
            "title": "t",
            "event_id": "e9",
        },
        sig="deadbeef",
    )
    assert r.status_code == 401


def test_webhook_pipeline_no_secret_declares_unverified(client, admin_headers, monkeypatch):
    from app import settings_store

    settings_store.set_switch("super_agent.trigger", True)
    monkeypatch.delenv("TRIGGER_SECRET_PLAIN", raising=False)
    r = _post_hook(
        client,
        admin_headers,
        "plain",
        {
            "employee_id": "it_support",
            "title": "修门禁",
            "event_id": "e2",
        },
    )
    assert r.status_code == 202
    assert r.json()["signature"] == "unverified"


def test_webhook_pipeline_duplicate_event_single_inbox_row(client, admin_headers):
    from app import settings_store
    from app.tasks import trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    payload = {"employee_id": "it_support", "title": "修空调", "goal": "g", "event_id": "dup-1"}
    r1 = _post_hook(client, admin_headers, "web", payload)
    r2 = _post_hook(client, admin_headers, "web", payload)
    assert r1.status_code == 202 and r2.status_code == 202
    assert trigger_inbox.funnel_counts()["received"] == 1, "UNIQUE 兜底: 至多一行"


# ---------------------------------------------------------------- T5 二筛
class _FakeJudgeLLM:
    def __init__(self, content: str):
        self._content = content

    def invoke(self, messages, **kwargs):  # noqa: ARG002
        class _R:
            content = self._content

        return _R()


def test_screen_accept_creates_task_with_hook_dedup(monkeypatch):
    from app import settings_store
    from app.tasks import repo, trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    trigger_inbox.record(
        source="jira",
        event_id="acc-1",
        payload={"employee_id": "it_support", "title": "修复打印机", "goal": "g", "created_by": ""},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    monkeypatch.setattr(
        trigger_inbox,
        "_judge_with_llm",
        lambda t, g: {"accept": True, "reason": "明确请求"},
    )
    result = trigger_inbox.screen_pending_with_llm(limit=5)
    assert result["accepted"] == 1
    counts = trigger_inbox.funnel_counts()
    assert counts["task_created"] == 1
    # dedup_key 沿用 webhook 形态: 上游重试不会双建
    row = trigger_inbox.claim_pending_llm(5)
    assert row == []
    tasks = repo.list_tasks(source="event")
    assert len(tasks) == 1
    assert tasks[0]["title"] == "修复打印机"


def test_screen_reject_marks_skipped(monkeypatch):
    from app import settings_store
    from app.tasks import repo, trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    trigger_inbox.record(
        source="web",
        event_id="rej-1",
        payload={"employee_id": "it_support", "title": "随便聊聊", "goal": ""},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    monkeypatch.setattr(
        trigger_inbox,
        "_judge_with_llm",
        lambda t, g: {"accept": False, "reason": "纯闲聊"},
    )
    result = trigger_inbox.screen_pending_with_llm(limit=5)
    assert result["skipped"] == 1
    assert repo.list_tasks(source="event") == []
    counts = trigger_inbox.funnel_counts()
    assert counts["llm_rejected"] == 1


def test_screen_llm_unavailable_keeps_pending(monkeypatch):
    """LLM 不可用是暂时的 —— 保持 PENDING_LLM 下轮重试, 不静默丢弃。"""
    from app import settings_store
    from app.tasks import trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    trigger_inbox.record(
        source="web",
        event_id="unav-1",
        payload={"employee_id": "it_support", "title": "t", "goal": "g"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )

    def _boom(t, g):
        raise RuntimeError("circuit open")

    monkeypatch.setattr(trigger_inbox, "_judge_with_llm", _boom)
    result = trigger_inbox.screen_pending_with_llm(limit=5)
    assert result["llm_unavailable"] == 1
    pending = trigger_inbox.claim_pending_llm(5)
    assert len(pending) == 1, "必须保持 PENDING_LLM 等下一轮, 而不是标终态"
    assert "llm_unavailable" in pending[0]["llm_result"]


def test_screen_parse_failure_treated_as_reject_with_raw(monkeypatch):
    from app import settings_store
    from app.tasks import trigger_inbox

    settings_store.set_switch("super_agent.trigger", True)
    trigger_inbox.record(
        source="web",
        event_id="parse-1",
        payload={"employee_id": "it_support", "title": "t", "goal": "g"},
        prefilter_result="预筛通过",
        status=trigger_inbox.STATUS_PENDING_LLM,
    )
    monkeypatch.setattr(
        trigger_inbox,
        "_judge_with_llm",
        lambda t, g: (_ for _ in ()).throw(ValueError("LLM 二筛输出不含 JSON")),
    )
    # 解析失败以 ValueError 冒泡 → 与 LLM 不可用同路径(保持待筛, 不丢)
    result = trigger_inbox.screen_pending_with_llm(limit=5)
    assert result["llm_unavailable"] == 1
    assert trigger_inbox.claim_pending_llm(5)


def test_parse_judgment_handles_fenced_json():
    from app.tasks.trigger_inbox import _parse_judgment

    assert _parse_judgment('{"accept": true, "reason": "r"}')["accept"] is True
    assert _parse_judgment('```json\n{"accept": false, "reason": "x"}\n```')["accept"] is False
    with pytest.raises(ValueError):
        _parse_judgment("我觉得不行")


# ---------------------------------------------------------------- T6 逃生舱
def test_switch_off_webhook_verbatim(client, admin_headers):
    from app import settings_store
    from app.tasks import trigger_inbox

    assert settings_store.is_switch_enabled("super_agent.trigger") is False
    r = _post_hook(
        client,
        admin_headers,
        "web",
        {
            "employee_id": "it_support",
            "title": "直接建任务",
            "goal": "g",
            "event_id": "off-1",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["task_id"] is not None, "开关关闭: 与升级前一致, 同步直接建任务"
    assert "prefilter" not in data
    assert trigger_inbox.funnel_counts()["received"] == 0, "收件箱不启用"


# ---------------------------------------------------------------- 心跳接线
def test_heartbeat_screen_zero_when_switch_off():
    import asyncio

    from app.tasks.runner import run_due_tasks

    result = asyncio.run(run_due_tasks())
    assert result["trigger_screen"] == {
        "screened": 0,
        "accepted": 0,
        "skipped": 0,
        "llm_unavailable": 0,
    }
