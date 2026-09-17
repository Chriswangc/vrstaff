"""
================================================================
测试: weknora_client.py 日志增强 — 失败时打印完整错误信息
（之前只 print(type(e).__name__)，WeKnora 失败时用户/开发者看不到原因）
================================================================
"""

import os
import sys
import io
import logging
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_search_weknora_logs_full_exception_on_http_error():
    """HTTP 错误时，except 应打印完整异常（type + message），不只 type name"""
    from app.retrieval import weknora_client
    from contextlib import redirect_stdout

    with patch("app.retrieval.weknora_client.httpx.post") as mock_post:
        mock_post.side_effect = ConnectionError("kb.kedongnet.com:443 unreachable")
        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_ENABLED = True
            mock_settings.WEKNORA_BASE_URL = "https://kb.kedongnet.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1"

            buf = io.StringIO()
            with redirect_stdout(buf):
                results = weknora_client.search_weknora("query")

            output = buf.getvalue()

    assert results == []
    assert "ConnectionError" in output, f"应包含 type name: {output}"
    assert "kb.kedongnet.com:443 unreachable" in output, f"应包含异常 message: {output}"


def test_search_weknora_logs_per_kb_failure():
    """单个 KB 失败时继续下一个 KB，且打印每个失败的 KB id + 原因"""
    from app.retrieval import weknora_client
    from contextlib import redirect_stdout

    with patch("app.retrieval.weknora_client.httpx.post") as mock_post:
        # kb1 失败，kb2 成功
        kb1_resp = MagicMock()
        kb1_resp.raise_for_status.side_effect = Exception("KB1 timeout")
        kb2_resp = MagicMock()
        kb2_resp.raise_for_status = MagicMock()
        kb2_resp.json.return_value = {
            "data": [{"content": "ok", "knowledge_filename": "kb2.pdf", "score": 0.5}],
        }
        mock_post.side_effect = [kb1_resp, kb2_resp]

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_ENABLED = True
            mock_settings.WEKNORA_BASE_URL = "https://kb.kedongnet.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1,kb2"

            buf = io.StringIO()
            with redirect_stdout(buf):
                results = weknora_client.search_weknora("query")

            output = buf.getvalue()

    assert len(results) == 1
    assert results[0]["knowledge_filename"] == "kb2.pdf"
    assert "kb1" in output, f"应指明失败的 KB id: {output}"
    assert "timeout" in output or "KB1" in output, f"应包含错误信息: {output}"


def test_search_weknora_logs_unauthorized_403():
    """403 错误应记录下来（之前静默吞掉让用户看不到）"""
    from app.retrieval import weknora_client
    from contextlib import redirect_stdout
    import httpx

    with patch("app.retrieval.weknora_client.httpx.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "403 Forbidden", request=MagicMock(), response=MagicMock()
        )
        mock_post.return_value = mock_resp

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_ENABLED = True
            mock_settings.WEKNORA_BASE_URL = "https://kb.kedongnet.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "wrong-key"
            mock_settings.WEKNORA_KB_IDS = "kb1"

            buf = io.StringIO()
            with redirect_stdout(buf):
                results = weknora_client.search_weknora("query")

            output = buf.getvalue()

    assert results == []
    assert "kb1" in output
    assert "403" in output or "Forbidden" in output, f"应包含 HTTP 错误信息: {output}"
