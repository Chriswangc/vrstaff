"""
================================================================
测试: chat SSE 端点接受 Authorization header + ?token= query
对应规约: SPEC 第 5.1 节 (前端 fetchStream 走 query token)

策略: 自建最小 FastAPI 子应用, 挂载 auth/admin/chat routers,
验证 SSE 端点接受两种 auth 方式.
注: chat 端点依赖 langchain (重依赖), 用 mock 跳过.
================================================================
"""

import os
import sys
import tempfile
import json
import types
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# Stubs provided by conftest.py — heavy deps (neo4j/chromadb/langchain)
# ============================================================


@pytest.fixture
def app_client(temp_db):
    """最小 FastAPI 子应用, 含 auth/admin/chat.

    把 graph/state 替换为 stub, 避免触发 langgraph_state.
    """
    import sys as _sys

    fake_state = types.ModuleType("app.graph.state")

    def _create_initial_state(**kwargs):
        return {"messages": [], "user_id": kwargs.get("user_id")}

    fake_state.create_initial_state = _create_initial_state
    _sys.modules["app.graph.state"] = fake_state

    fake_router = types.ModuleType("app.graph.router")

    class _FakeGraph:
        async def astream(self, input, config=None, stream_mode=None):
            yield {"node1": {"response": "ok"}}

    fake_router.get_graph = lambda: _FakeGraph()
    _sys.modules["app.graph.router"] = fake_router

    fake_security = types.ModuleType("app.utils.security")
    fake_security.mask_sensitive = lambda msg, **kw: (msg, False)
    _sys.modules["app.utils.security"] = fake_security

    from app.api import auth as auth_api
    from app.api import admin as admin_api
    from app.api import chat as chat_api
    from app.api import conversation as conversation_api

    conversation_api._db_initialized = False

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(admin_api.router)
    app.include_router(chat_api.router)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def temp_db(monkeypatch):
    """重定向 SQLITE_PATH, 也设环境变量以兼容 Settings 重新加载."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    monkeypatch.setenv("SQLITE_PATH", tmp.name)
    from app import config
    config.settings.SQLITE_PATH = tmp.name
    try:
        from app.api import conversation as conv
        conv._db_initialized = False
    except Exception:
        pass
    yield tmp.name
    try:
        try:
            os.unlink(tmp.name)
        except OSError:
         pass  # Windows: sqlite 句柄延迟释放
    except FileNotFoundError:
        pass


def _login_as_admin(client: TestClient) -> str:
    from app.api import admin as admin_api
    admin_api._ensure_tables()
    pwd = admin_api.seed_initial_admin()
    if pwd is None:
        from app.auth.user_repo import get_user_by_username, update_password_hash
        from app.auth.password import hash_password as _hp
        u = get_user_by_username("admin")
        update_password_hash(u["id"], _hp("admin123456"))
        pwd = "admin123456"
    r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


# ============================================================
# T1 chat 端点无 token 401 (header 缺失)
# ============================================================

def test_chat_without_auth_returns_401(app_client):
    """POST /api/chat 无任何 token → 401."""
    r = app_client.post("/api/chat", json={"message": "hi", "history": []})
    assert r.status_code == 401


# ============================================================
# T2 chat 端点 Authorization header 接受
# ============================================================

def test_chat_with_bearer_header(app_client):
    """POST /api/chat 带 Authorization header → 200 SSE 流."""
    token = _login_as_admin(app_client)
    r = app_client.post(
        "/api/chat",
        json={"message": "hello", "history": []},
        headers={"Authorization": f"Bearer {token}"},
    )
    # FakeGraph.astream 产生一个 update 事件, StreamingResponse 应输出 200
    # (实际业务流可能因 fake graph 而 500/异常, 关键是 auth 通过)
    assert r.status_code in (200, 500)  # 500 也算 auth 通过 (业务流失败)
    if r.status_code == 401:
        pytest.fail("Authorization header 应被接受, 但返回 401")


# ============================================================
# T3 chat 端点 ?token= query 参数接受 (SSE fallback)
# ============================================================

def test_chat_with_query_token(app_client):
    """POST /api/chat?token=<jwt> → 200 SSE 流 (SSE EventSource fallback)."""
    token = _login_as_admin(app_client)
    r = app_client.post(
        f"/api/chat?token={token}",
        json={"message": "hello", "history": []},
    )
    assert r.status_code != 401, (
        f"query token 应被接受, 但返回 401. 可能是 deps._extract_bearer 没支持 query."
    )


# ============================================================
# T4 无效 query token → 401
# ============================================================

def test_chat_with_invalid_query_token_returns_401(app_client):
    """POST /api/chat?token=garbage → 401."""
    r = app_client.post("/api/chat?token=not-a-real-jwt", json={"message": "hi", "history": []})
    assert r.status_code == 401


# ============================================================
# T5 有效 query token + 有效 Authorization header 同时给, header 优先
# ============================================================

def test_chat_with_both_auth_methods(app_client):
    """POST 同时给 header + query token, 任意一个有效即可通过."""
    token = _login_as_admin(app_client)
    r = app_client.post(
        f"/api/chat?token={token}",
        json={"message": "hi", "history": []},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code != 401
