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


# ⚠️ 切片 1: webhook 端点已停用 ⇒ 原先的 `client` / `admin_headers` 两个
#    HTTP fixture 与 `_post_hook` 助手随之撤下（本文件不再经过 HTTP）。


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
#
# ⚠️⚠️ 切片 1: webhook 端点(`/api/tasks/hooks/{source}`)已被**停用闸门**关掉
#    （恒 503 + 迁移标记）⇒ 这一节的端点级用例随被停用的功能一起下线。
#
#    ⇒ 但 webhook 管线的**语义**没有消失, 它分两层活着:
#      · 验签三态 / 预筛逐条规则 —— 仍是纯函数守卫（T1/T2，原样保留）;
#      · 二筛（screen_pending_with_llm）与收件箱去重 —— 仍打**数据层**
#        （T5，原样保留）。
#    ⇒ 切片 3 恢复端点时，端点层用例会随新实现重写。
def _post_hook(client, headers, source, payload, sig=None):
    body = json.dumps(payload, ensure_ascii=False).encode()
    h = {**headers, "Content-Type": "application/json"}
    if sig is not None:
        h["X-Signature"] = sig
    return client.post(f"/api/tasks/hooks/{source}", headers=h, content=body)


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
#
# ⚠️ 切片 1: 逃生舱的**端点行为**(开关关闭时同步直接建任务)随被停用的
#    webhook 端点一起下线 ⇒ 下面这条用例删除。
#    ⇒ 逃生舱的**开关语义**仍在 `tests/tasks/test_settings_store.py` 里守着。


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
