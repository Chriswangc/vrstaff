"""M15：无密钥 503、记录摘要证据、敏感字段脱敏与文档绑定。"""

from __future__ import annotations

import json
import uuid

import pytest
from app.api.deps import UserContext


def _user() -> UserContext:
    return UserContext(
        id="u_ai",
        username="admin",
        roles=["admin"],
        permissions={"crm:intelligence:use", "doc:write"},
    )


class _FakeCursor:
    def fetchall(self):
        return [("电话回访", "联系 13812345678 / ai@example.com")]


class _FakeConn:
    def execute(self, *_a, **_k):
        return _FakeCursor()

    def close(self):
        pass


def test_ai_without_key_returns_503():
    from app.config import settings
    from app.modules.common.errors import ApiError
    from app.modules.crm import insights

    old = settings.LLM_API_KEY
    settings.LLM_API_KEY = ""
    try:
        with pytest.raises(ApiError) as exc:
            insights.summarize("customer", "c1", _user())
        assert exc.value.status_code == 503
        assert exc.value.code == "crm.ai.not_configured"
    finally:
        settings.LLM_API_KEY = old


def test_snapshot_masks_sensitive_fields_and_summary_returns_record_evidence(monkeypatch):
    from app.config import settings
    from app.modules.crm import insights
    from app.utils import llm

    monkeypatch.setattr(settings, "LLM_API_KEY", "sk-fixture-crm-ai")
    monkeypatch.setattr(
        insights,
        "get_record",
        lambda *_a, **_k: {
            "id": "c1",
            "name": "客户甲",
            "status": "active",
            "level": "A",
            "phone": "13812345678",
            "email": "real@example.com",
        },
    )
    monkeypatch.setattr(insights.dbx, "connect", lambda: _FakeConn())
    captured = {}

    class _Response:
        content = "该客户为重点客户，建议继续跟进。"

    def fake_invoke(_llm, messages, *, node="", **_kwargs):
        captured["prompt"] = json.dumps([m.content for m in messages], ensure_ascii=False)
        captured["node"] = node
        return _Response()

    monkeypatch.setattr(llm, "get_llm", lambda: object())
    monkeypatch.setattr(llm, "chat_invoke", fake_invoke)

    result = insights.summarize("customer", "c1", _user())

    assert result["summary"].startswith("该客户")
    assert "customer.name: 客户甲" in result["evidence"]
    assert "activity.subject: 电话回访" in result["evidence"]
    assert "13812345678" not in captured["prompt"] and "real@example.com" not in captured["prompt"]
    assert "138****5678" in captured["prompt"]
    assert captured["node"] == "crm_insight"


def test_document_bindings_put_get_and_audit():
    from app.modules.crm import insights

    doc_id = f"doc_{uuid.uuid4().hex[:8]}"
    saved = insights.put_bindings(
        doc_id, [{"subject_type": "customer", "subject_id": "c1"}], _user()
    )
    assert saved["items"][0]["subject_id"] == "c1"
    loaded = insights.get_bindings(doc_id)
    assert loaded == saved
