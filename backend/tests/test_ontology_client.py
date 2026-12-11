"""
================================================================
测试: 本体传输层（`app/ontology/client.py`）
================================================================
守什么
------
  1. **凭据只进 header, 不进任何输出** —— 异常信息里只有变量名与 URL。
  2. **4xx/5xx 是响应不是故障** —— AO 的 409/422 详情必须原样到上层,
     否则前端只能猜「为什么冲突」。
  3. **两个 base url 各走各的** —— ingestion 无鉴权, api 要 `x-api-key`。
     走错 base 的症状是"401/404 但看不出为什么"。
  4. **多值 query 参数**必须按 `doseq` 展开（AO 的 `filter_*` 是多值的）。
  5. **没配就明确说没配**（`AoNotConfigured`）, 不是去连一个空地址。

⚠️ 全部用**注入的 transport** 打桩 —— 不起 HTTP 服务、不出网。
"""

from __future__ import annotations

import json
from typing import Any

import pytest


class _Recorder:
    """记录每一次调用并按脚本回放响应的假 transport。"""

    def __init__(self, *responses: tuple[int, dict[str, str], bytes]) -> None:
        self.calls: list[dict[str, Any]] = []
        self._responses = list(responses)

    def __call__(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, dict[str, str], bytes]:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers),
                "body": body,
                "timeout": timeout,
            }
        )
        if not self._responses:
            return 200, {"content-type": "application/json"}, b"{}"
        return self._responses.pop(0)


def _client(transport, *, base_url="http://ao:3001", token="tok-secret", user_id=""):
    from app.ontology.client import AoClient

    return AoClient(
        base_url=base_url,
        api_token=token,
        user_id=user_id,
        timeout_s=7.0,
        transport=transport,
    )


# ============================================================
# 配置态
# ============================================================


def test_not_configured_raises_instead_of_calling() -> None:
    from app.ontology.client import AoNotConfigured

    rec = _Recorder()
    client = _client(rec, base_url="", token="tok-secret")
    assert client.configured is False
    with pytest.raises(AoNotConfigured) as exc:
        client.get("/api/terms")
    assert "AO_BASE_URL" in str(exc.value)
    assert "tok-secret" not in str(exc.value)
    assert rec.calls == [], "没配还真的发了请求"


def test_missing_token_is_not_configured() -> None:
    from app.ontology.client import AoNotConfigured

    rec = _Recorder()
    client = _client(rec, token="")
    assert client.configured is False
    with pytest.raises(AoNotConfigured) as exc:
        client.get("/api/terms")
    assert "AO_API_TOKEN" in str(exc.value)


def test_ingestion_base_is_derived_from_api_base() -> None:
    """`:3001` ⇒ 推导成同主机 `:3002`（AO 的 compose 端口固定）。"""
    client = _client(_Recorder())
    assert client.ingestion_base == "http://ao:3002"


def test_explicit_ingestion_url_wins() -> None:
    from app.ontology.client import AoClient

    client = AoClient(
        base_url="http://ao:3001",
        ingestion_url="http://other-host:9999",
        api_token="t",
        transport=_Recorder(),
    )
    assert client.ingestion_base == "http://other-host:9999"


# ============================================================
# 头与参数
# ============================================================


def test_api_calls_carry_the_api_key_and_never_leak_it_in_errors() -> None:
    rec = _Recorder((200, {"content-type": "application/json"}, b'{"terms":[]}'))
    client = _client(rec)
    resp = client.get("/api/terms")
    assert resp.ok and resp.status == 200
    assert rec.calls[0]["headers"]["x-api-key"] == "tok-secret"


def test_ingestion_calls_carry_no_credentials() -> None:
    """ingestion 服务**无鉴权** ⇒ 不能把 token 发过去。"""
    rec = _Recorder((202, {}, b'{"status":"accepted"}'))
    client = _client(rec)
    client.post("/ingest", json_body={"database": "x"}, base="ingestion")
    headers = rec.calls[0]["headers"]
    assert "x-api-key" not in headers, "ingestion 调用带上了凭据头"
    assert rec.calls[0]["url"].startswith("http://ao:3002/ingest")


def test_user_header_is_only_sent_when_configured() -> None:
    rec = _Recorder((200, {}, b"{}"), (200, {}, b"{}"))
    client = _client(rec, user_id="ao-user-1")
    client.get("/api/zones")
    assert rec.calls[0]["headers"]["x-auto-ontology-user-id"] == "ao-user-1"

    rec2 = _Recorder((200, {}, b"{}"))
    _client(rec2).get("/api/zones")
    assert "x-auto-ontology-user-id" not in rec2.calls[0]["headers"]


def test_multi_value_params_are_expanded() -> None:
    """AO 的 `filter_*` 是多值参数 ⇒ 必须按同名重复出现展开。"""
    rec = _Recorder((200, {}, b"{}"))
    client = _client(rec)
    client.get("/api/terms", params={"filter_tag_ids": ["a", "b"], "query": "x"})
    url = rec.calls[0]["url"]
    assert "filter_tag_ids=a&filter_tag_ids=b" in url, url
    assert "query=x" in url


def test_empty_params_are_dropped() -> None:
    rec = _Recorder((200, {}, b"{}"))
    _client(rec).get("/api/terms", params={"query": "", "limit": None, "skip": 0})
    assert "query=" not in rec.calls[0]["url"]
    assert "limit" not in rec.calls[0]["url"]
    assert "skip=0" in rec.calls[0]["url"]


def test_json_body_is_encoded_as_utf8() -> None:
    rec = _Recorder((200, {}, b"{}"))
    _client(rec).post("/api/sql-attributes", json_body={"name": "中文名"})
    call = rec.calls[0]
    assert call["headers"]["Content-Type"] == "application/json"
    assert json.loads(call["body"].decode("utf-8"))["name"] == "中文名"


def test_timeout_default_and_override() -> None:
    rec = _Recorder((200, {}, b"{}"), (200, {}, b"{}"))
    client = _client(rec)
    client.get("/api/terms")
    assert rec.calls[0]["timeout"] == 7.0
    client.get("/api/terms", timeout=1.5)
    assert rec.calls[1]["timeout"] == 1.5


# ============================================================
# 响应语义
# ============================================================


def test_4xx_is_returned_as_a_response_not_raised() -> None:
    """AO 的 409/422 是**响应** ⇒ 原样带回, 不许变成异常。"""
    rec = _Recorder((409, {"content-type": "application/json"}, b'{"detail":{"code":"x"}}'))
    resp = _client(rec).get("/api/model/import")
    assert resp.status == 409
    assert not resp.ok
    assert resp.json()["detail"]["code"] == "x"


def test_unreachable_upstream_raises_with_status_zero() -> None:
    from app.ontology.client import AoUpstreamError

    def _boom(*_args, **_kwargs):
        raise AoUpstreamError("AO 不可达: refused")

    from app.ontology.client import AoClient

    client = AoClient(base_url="http://ao:3001", api_token="t", transport=_boom)
    with pytest.raises(AoUpstreamError) as exc:
        client.get("/api/terms")
    assert exc.value.status == 0


def test_non_json_body_is_readable_as_text() -> None:
    rec = _Recorder((200, {"content-type": "application/x-yaml"}, b"terms: []\n"))
    resp = _client(rec).get("/api/model/export")
    assert resp.content_type() == "application/x-yaml"
    assert resp.text().startswith("terms:")
    with pytest.raises(ValueError):
        resp.json()


def test_redact_hides_credentials() -> None:
    from app.ontology.client import _redact

    out = _redact({"x-api-key": "tok-secret", "Accept": "application/json"})
    assert out["x-api-key"] == "***"
    assert out["Accept"] == "application/json"


def test_default_transport_maps_httperror_to_a_response(monkeypatch) -> None:
    """真实 transport: `urllib` 把 4xx 抛成 `HTTPError` ⇒ 必须转成正常响应。"""
    import io
    import urllib.error

    from app.ontology import client as client_mod

    def _fake_urlopen(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url,
            409,
            "Conflict",
            {"content-type": "application/json"},
            io.BytesIO(b'{"detail":"conflict"}'),
        )

    monkeypatch.setattr(client_mod.urllib.request, "urlopen", _fake_urlopen)
    status, headers, content = client_mod.default_transport(
        "GET", "http://ao:3001/api/x", {}, None, 1.0
    )
    assert status == 409, "4xx 被当成了故障而不是响应"
    assert json.loads(content.decode("utf-8"))["detail"] == "conflict"
    assert headers.get("content-type") == "application/json"


def test_default_transport_maps_urlerror_to_upstream_error(monkeypatch) -> None:
    import urllib.error

    from app.ontology import client as client_mod

    def _fake_urlopen(request, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(client_mod.urllib.request, "urlopen", _fake_urlopen)
    with pytest.raises(client_mod.AoUpstreamError):
        client_mod.default_transport("GET", "http://ao:3001/api/x", {}, None, 1.0)
