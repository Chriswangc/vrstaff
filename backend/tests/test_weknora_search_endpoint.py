"""
================================================================
测试: api/weknora.py 新增 GET /api/weknora/search 端点
（前端 searchWeknora 依赖它）
================================================================
"""

import os
import sys
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient


def _auth_headers() -> dict:
    """端点要求认证 — 签发 admin token (conftest 已注入 JWT_SECRET_KEY)

    ⚠️ 必须**先建号再签 token**（2026-09-29 实测）:
      conftest 的 autouse `_isolate_sqlite` 把 SQLITE_PATH 指向空的临时库,
      于是 `users` 表是空的。而 `get_current_user` 的认证流程是
      "token 里的 username → get_user_by_username() 查库", 查不到就直接
      `401 User not found` —— **token 本身有效也不行**。

      这 5 条测试本来是绿的: 加 `_isolate_sqlite` 之前 SQLITE_PATH 指向生产库,
      里面恰好有 admin。加上隔离后 users 表空了, 于是集体转红。
      注意这不是"少跑 5 条测试", 而是**认证类端点测试集体失去意义** ——
      它们在断言状态码之前就 401 短路了, 后面的断言根本没执行。

    ⚠️ 为什么不放到 conftest 里统一种:
      test_admin_api.py 的 admin_token 断言 `seed_initial_admin()` 返回密码,
      即断言 admin **尚不存在**。全局种子会让该文件 16 条 ERROR。
      两个前提互斥, 所以建号留在需要它的测试内部。
    """
    from app.auth.password import hash_password
    from app.auth.user_repo import create_user, get_user_by_username

    if get_user_by_username("admin") is None:
        create_user(
            username="admin",
            password_hash=hash_password("test-admin-pw"),
            role_ids=["role_admin"],
            team_id="team_default",
        )

    from app.auth.jwt_handler import issue_access_token
    return {"Authorization": f"Bearer {issue_access_token('admin', 'admin', ['admin'])}"}



def test_weknora_search_endpoint_returns_results():
    """GET /api/weknora/search?query=X 走 search_weknora 返回结果"""
    with patch("app.api.weknora.search_weknora") as mock_search:
        mock_search.return_value = [
            {
                "source": "weknora",
                "content": "网关超时排查：检查 v.get 和 v.timeout",
                "knowledge_filename": "gw.pdf",
                "knowledge_description": "网关调试指南",
                "score": 0.92,
            },
            {
                "source": "weknora",
                "content": "v.cancel 优先级低于 timeout",
                "knowledge_filename": "gw2.md",
                "knowledge_description": "",
                "score": 0.78,
            },
        ]

        from app.main import app
        client = TestClient(app)
        resp = client.get("/api/weknora/search", params={"query": "网关超时"}, headers=_auth_headers())
        data = resp.json()

    assert resp.status_code == 200
    assert len(data) == 2
    assert data[0]["source"] == "weknora"
    assert "网关超时" in data[0]["content"]
    assert data[0]["knowledge_filename"] == "gw.pdf"


def test_weknora_search_endpoint_returns_empty_when_query_missing():
    """缺 query 参数返回 400（FastAPI 验证）"""
    from app.main import app
    client = TestClient(app)
    resp = client.get("/api/weknora/search", headers=_auth_headers())
    assert resp.status_code == 422  # FastAPI validation


def test_weknora_search_endpoint_returns_empty_when_disabled():
    """WEKNORA_ENABLED=False 时返回空数组（200）"""
    with patch("app.api.weknora.settings") as mock_settings:
        mock_settings.WEKNORA_ENABLED = False
        mock_settings.WEKNORA_BASE_URL = "https://kb.kedongnet.com/api/v1"
        mock_settings.WEKNORA_API_KEY = "k"
        mock_settings.WEKNORA_KB_IDS = ""

        from app.main import app
        client = TestClient(app)
        resp = client.get("/api/weknora/search", params={"query": "test"}, headers=_auth_headers())
        assert resp.status_code == 200
        assert resp.json() == []


def test_weknora_search_endpoint_supports_kb_ids_filter():
    """?kb_ids=kb1,kb2 参数覆盖默认配置"""
    with patch("app.api.weknora.search_weknora") as mock_search:
        mock_search.return_value = []
        with patch("app.api.weknora.settings") as mock_settings:
            mock_settings.WEKNORA_ENABLED = True
            mock_settings.WEKNORA_BASE_URL = "https://kb.kedongnet.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "default_kb"

            from app.main import app
            client = TestClient(app)
            resp = client.get(
                "/api/weknora/search",
                params={"query": "test", "kb_ids": "kb1,kb2"},
                headers=_auth_headers(),
            )

    assert resp.status_code == 200
    mock_search.assert_called_once_with("test", kb_ids=["kb1", "kb2"])


def test_weknora_search_endpoint_handles_search_exception():
    """search_weknora 抛异常时端点返回 500 而非崩溃"""
    with patch("app.api.weknora.search_weknora") as mock_search:
        mock_search.side_effect = Exception("network timeout")
        with patch("app.api.weknora.settings") as mock_settings:
            mock_settings.WEKNORA_ENABLED = True
            mock_settings.WEKNORA_BASE_URL = "https://kb.kedongnet.com/api/v1"
            mock_settings.WEKNORA_API_KEY = "k"
            mock_settings.WEKNORA_KB_IDS = "kb1"

            from app.main import app
            client = TestClient(app)
            resp = client.get("/api/weknora/search", params={"query": "test"}, headers=_auth_headers())

    assert resp.status_code == 500
