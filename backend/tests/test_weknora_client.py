"""
================================================================
测试: weknora_client.py — WeKnora 外部知识库 REST 客户端
（先 RED 测试，再 GREEN 实现）
================================================================
"""

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class _FakeClient:
    """替身 httpx.Client: post 透传给外部可控的 MagicMock (保留 call_args/call_count 语义)"""

    def __init__(self, post_mock):
        self.post = post_mock

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False



# ============================================================
# T1.1 search_weknora 基本行为
# ============================================================

def test_search_weknora_returns_results_from_api():
    """search_weknora 应正确解析 hybrid_search 响应并返回结果列表"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "success": True,
            "data": [
                {
                    "id": "chunk-1",
                    "content": "原始文本",
                    "matched_content": "可东智库.pdf\n| 字段 | 类型 |",
                    "knowledge_description": "知识库摘要",
                    "knowledge_filename": "可东智库.pdf",
                    "score": 0.85,
                    "match_type": 0,
                },
                {
                    "id": "chunk-2",
                    "matched_content": "源码库.md\n| 类 | 方法 |",
                    "knowledge_filename": "源码库.md",
                    "score": 0.72,
                },
            ],
        }
        mock_post.return_value = mock_resp

        # 通过 env 提供 base_url + api_key（单 KB 测试）
        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "test" + "-key"
            mock_settings.WEKNORA_KB_IDS = "kb1"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            results = search_weknora("测试查询")

    assert len(results) == 2
    assert results[0]["source"] == "weknora"
    assert results[0]["content"] == "可东智库.pdf\n| 字段 | 类型 |"
    assert results[0]["knowledge_filename"] == "可东智库.pdf"
    assert results[0]["knowledge_description"] == "知识库摘要"
    assert results[0]["score"] == 0.85
    assert results[1]["knowledge_filename"] == "源码库.md"


# ============================================================
# T1.2 X-API-Key 认证头
# ============================================================

def test_search_weknora_uses_x_api_key_header():
    """search_weknora 必须用 X-API-Key header（不是 Bearer Token）"""
    fake_key = "sk-" + "test-12345"
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"success": True, "data": []}
        mock_post.return_value = mock_resp

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = fake_key
            mock_settings.WEKNORA_KB_IDS = "kb1"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            search_weknora("查询")

    call_kwargs = mock_post.call_args.kwargs
    assert call_kwargs["headers"]["X-API-Key"] == fake_key
    # 不应该用 Bearer Token
    assert "Authorization" not in call_kwargs.get("headers", {})


# ============================================================
# T1.3 KB IDs 多库搜索（逗号分隔）
# ============================================================

def test_search_weknora_iterates_all_configured_kbs():
    """search_weknora 应遍历配置的多个 KB ID，每个库都搜索"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"success": True, "data": [{"content": "test"}]}
        mock_post.return_value = mock_resp

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1,kb2,kb3"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            results = search_weknora("query")

    # 应调 3 次（每个 KB 一次）
    assert mock_post.call_count == 3
    # 合并 3 个库的结果
    assert len(results) == 3


# ============================================================
# T1.4 优雅降级
# ============================================================

def test_search_weknora_returns_empty_on_http_error():
    """HTTP 错误时返回空列表，不抛异常（与其他检索路一致）"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_post.side_effect = Exception("network error")

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            results = search_weknora("query")

    assert results == []


def test_search_weknora_returns_empty_when_disabled():
    """WEKNORA_ENABLED=False 时不发起请求，直接返回空列表"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_ENABLED = False
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1"

            from app.retrieval.weknora_client import search_weknora
            results = search_weknora("query")

    assert results == []
    mock_post.assert_not_called()


# ============================================================
# T1.5 KB 端点 URL 构造（必须含 /api/v1）
# ============================================================

def test_search_weknora_endpoint_url():
    """端点 URL 应为 {base}/knowledge-bases/{kb_id}/hybrid-search"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"success": True, "data": []}
        mock_post.return_value = mock_resp

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "single-kb"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            search_weknora("q")

    called_url = mock_post.call_args.args[0]
    assert called_url == "https://kb.example.com/api/v1/knowledge-bases/single-kb/hybrid-search"


# ============================================================
# T1.6 请求 payload（vector_threshold/keyword_threshold）
# ============================================================

def test_search_weknora_payload_uses_low_thresholds():
    """payload 使用 vector_threshold=0.3 / keyword_threshold=0.2（探索发现默认 0.7/0.5 太严）"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"success": True, "data": []}
        mock_post.return_value = mock_resp

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            search_weknora("测试")

    payload = mock_post.call_args.kwargs["json"]
    assert payload["query_text"] == "测试"
    assert payload["vector_threshold"] == 0.3
    assert payload["keyword_threshold"] == 0.2
    assert payload["match_count"] >= 3


# ============================================================
# T1.7 结果按 score 降序
# ============================================================

def test_search_weknora_sorts_results_by_score_desc():
    """多库合并时按 score 降序排序"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        # 两次调用返回不同分数
        mock_resp.json.side_effect = [
            {"success": True, "data": [
                {"content": "low", "score": 0.3, "knowledge_filename": "a.pdf"},
                {"content": "high", "score": 0.9, "knowledge_filename": "b.pdf"},
            ]},
            {"success": True, "data": [
                {"content": "mid", "score": 0.6, "knowledge_filename": "c.pdf"},
            ]},
        ]
        mock_post.return_value = mock_resp

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1,kb2"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            results = search_weknora("q")

    # 按 score 降序
    scores = [r["score"] for r in results]
    assert scores == sorted(scores, reverse=True)
    assert results[0]["score"] == 0.9
    assert results[0]["content"] == "high"


# ============================================================
# T1.8 输出格式契约（hybrid_retrieve 需要 source 字段）
# ============================================================

def test_search_weknora_output_has_required_fields():
    """输出每项必须有 source='weknora' + content + score（hybrid_retrieve 依赖）"""
    mock_post = MagicMock()
    with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "success": True,
            "data": [{"content": "raw", "matched_content": "ctx", "knowledge_filename": "f.pdf", "score": 0.5}],
        }
        mock_post.return_value = mock_resp

        with patch("app.retrieval.weknora_client.settings") as mock_settings:
            mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1"
            mock_settings.WEKNORA_ENABLED = True

            from app.retrieval.weknora_client import search_weknora
            results = search_weknora("q")

    assert results[0]["source"] == "weknora"
    assert "content" in results[0]
    assert "score" in results[0]
