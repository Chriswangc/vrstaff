"""retrieval/custom_api_client.py 单元测试."""
import os
import sys
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@contextmanager
def fake_httpx_client(client):
    """Patch httpx.Client → contextmanager that yields client directly."""
    with patch("app.agent.tools.custom_api_client.httpx.Client") as MockClient:
        MockClient.return_value.__enter__ = MagicMock(return_value=client)
        MockClient.return_value.__exit__ = MagicMock(return_value=False)
        yield client


def _make_resp(json_data):
    r = MagicMock()
    r.json.return_value = json_data
    r.raise_for_status = MagicMock()
    return r


# --- search_custom_api ---

def test_missing_url():
    from app.agent.tools.custom_api_client import search_custom_api
    with pytest.raises(ValueError, match="url"):
        search_custom_api("q", {})


def test_invalid_method():
    from app.agent.tools.custom_api_client import search_custom_api
    with pytest.raises(ValueError, match="method"):
        search_custom_api("q", {"url": "http://x", "method": "PUT"})


def test_post_basic():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"data": [
        {"id": "1", "content": "C1", "title": "T1", "score": 0.9},
        {"id": "2", "content": "C2", "title": "T2", "score": 0.7},
    ]})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        out = search_custom_api("hi", {"url": "http://api/x"})
    assert len(out) == 2
    assert out[0]["id"] == "1"
    assert out[0]["content"] == "C1"
    assert out[0]["score"] == 0.9
    assert out[1]["id"] == "2"


def test_get_method():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"items": [{"id": "i", "content": "c"}]})
    client = MagicMock()
    client.get.return_value = resp
    with fake_httpx_client(client):
        out = search_custom_api("hi", {"url": "http://api/x", "method": "GET", "response_path": "items"})
    client.get.assert_called_once()
    assert out[0]["content"] == "c"


def test_body_template():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"data": [{"id": "1"}]})
    client = MagicMock()
    client.post.return_value = resp
    cfg = {"url": "http://api/x", "body_template": '{"q": "{query}", "limit": 3}'}
    with fake_httpx_client(client):
        search_custom_api("HI", cfg)
    body = client.post.call_args.kwargs.get("json")
    assert body == {"q": "HI", "limit": 3}


def test_body_template_invalid_json():
    from app.agent.tools.custom_api_client import search_custom_api
    with pytest.raises(ValueError, match="JSON"):
        search_custom_api("q", {"url": "http://api/x", "body_template": "{query:not-json}"})


def test_response_path_nested():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"result": {"items": [{"id": "a", "content": "A"}]}})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        out = search_custom_api("q", {"url": "http://api/x", "response_path": "result.items"})
    assert out[0]["id"] == "a"


def test_result_count_limit():
    from app.agent.tools.custom_api_client import search_custom_api
    items = [{"id": str(i), "content": f"C{i}"} for i in range(10)]
    resp = _make_resp({"data": items})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        out = search_custom_api("q", {"url": "http://api/x", "result_count": 3})
    assert len(out) == 3


def test_default_score():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"data": [{"id": "1", "content": "c"}]})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        out = search_custom_api("q", {"url": "http://api/x"})
    assert out[0]["score"] == 1.0


def test_skips_non_dict_items():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"data": ["str", {"id": "1", "content": "c"}, None, 42]})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        out = search_custom_api("q", {"url": "http://api/x"})
    assert len(out) == 1


def test_http_error_propagates():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = MagicMock()
    resp.raise_for_status.side_effect = httpx.HTTPError("500")
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        with pytest.raises(httpx.HTTPError):
            search_custom_api("q", {"url": "http://api/x"})


def test_non_list_response_wraps():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"data": {"id": "single", "content": "only"}})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        out = search_custom_api("q", {"url": "http://api/x"})
    assert len(out) == 1
    assert out[0]["id"] == "single"


def test_custom_query_field():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"data": [{"id": "1"}]})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        search_custom_api("hi", {"url": "http://api/x", "query_field": "text"})
    body = client.post.call_args.kwargs.get("json")
    assert body == {"text": "hi"}


def test_custom_headers():
    from app.agent.tools.custom_api_client import search_custom_api
    resp = _make_resp({"data": [{"id": "1"}]})
    client = MagicMock()
    client.post.return_value = resp
    with fake_httpx_client(client):
        search_custom_api("hi", {"url": "http://api/x", "headers": {"Authorization": "Bearer x"}})
    headers = client.post.call_args.kwargs.get("headers")
    assert headers["Authorization"] == "Bearer x"


# --- _extract_by_path ---

def test_extract_simple_key():
    from app.agent.tools.custom_api_client import _extract_by_path
    assert _extract_by_path({"a": 1}, "a") == 1


def test_extract_nested():
    from app.agent.tools.custom_api_client import _extract_by_path
    assert _extract_by_path({"a": {"b": {"c": 5}}}, "a.b.c") == 5


def test_extract_list_index():
    from app.agent.tools.custom_api_client import _extract_by_path
    assert _extract_by_path({"items": [{"id": 0}, {"id": 1}]}, "items.1.id") == 1


def test_extract_missing_key():
    from app.agent.tools.custom_api_client import _extract_by_path
    assert _extract_by_path({"a": 1}, "x.y") is None


def test_extract_empty_path():
    from app.agent.tools.custom_api_client import _extract_by_path
    assert _extract_by_path({"a": 1}, "") == {"a": 1}


def test_extract_attribute_fallback():
    from app.agent.tools.custom_api_client import _extract_by_path
    obj = MagicMock()
    obj.foo = "bar"
    assert _extract_by_path(obj, "foo") == "bar"


def test_extract_invalid_list_index():
    from app.agent.tools.custom_api_client import _extract_by_path
    assert _extract_by_path({"items": [1, 2]}, "items.notnum") is None


def test_extract_index_out_of_range():
    from app.agent.tools.custom_api_client import _extract_by_path
    assert _extract_by_path({"items": [1]}, "items.5") is None
