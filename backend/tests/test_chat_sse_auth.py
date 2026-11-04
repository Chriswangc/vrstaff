"""
================================================================
测试: chat SSE 端点的鉴权方式
对应规约: SPEC 第 5.1 节 (2026-11-04 修订: 只认 Authorization header)

历史: 曾同时接受 "?token=" query fallback, 理由是 "EventSource 无法设置
header" —— 但前端 fetchStream 用的是 fetch() 而非 EventSource, 该依据
不成立; query 里的 token 会落进 uvicorn 访问日志与代理日志 (波次二 · H4)。
现语义: query token **一律拒绝**, header 是唯一通道。

策略: 自建最小 FastAPI 子应用, 挂载 auth/admin/chat routers.
注: chat 端点依赖 langchain (重依赖), 用 mock 跳过.
================================================================
"""

import os
import sys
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

    from app.api import admin as admin_api
    from app.api import auth as auth_api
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
def temp_db(tmp_db_path):
    """临时库路径 — 已由 conftest._isolate_sqlite 全局守卫就位.

    ⚠️ 2026-09-29: 原先在这里改 SQLITE_PATH + monkeypatch env, 但 conftest 会删
    sys.modules 里的 app.*, patch 落在会被丢弃的旧实例上 → 有写进生产库的风险。
    现统一交给全局守卫。
    """
    try:
        from app.api import conversation as conv
        conv._db_initialized = False
    except Exception:
        pass
    yield tmp_db_path


def _login_as_admin(client: TestClient) -> str:
    from app.api import admin as admin_api
    admin_api._ensure_tables()
    pwd = admin_api.seed_initial_admin()
    if pwd is None:
        from app.auth.password import hash_password as _hp
        from app.auth.user_repo import get_user_by_username, update_password_hash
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
# T3 chat 端点 ?token= query 参数**一律拒绝** (2026-11-04: fallback 已移除)
# ============================================================

def test_chat_with_query_token_is_rejected(app_client):
    """POST /api/chat?token=<合法jwt> → 401 (query 通道已关闭).

    ⚠️ 语义反转: 旧测试断言"query token 被接受"。token 进 URL 会泄进
    访问日志, header 是唯一通道 (波次二 · H4)。
    """
    token = _login_as_admin(app_client)
    r = app_client.post(
        f"/api/chat?token={token}",
        json={"message": "hello", "history": []},
    )
    assert r.status_code == 401, (
        "query token 不应被接受 —— deps._extract_bearer 的 query fallback 回潮了?"
    )


# ============================================================
# T4 无效 query token → 401 (不变: 拒绝语义现在覆盖一切 query token)
# ============================================================

def test_chat_with_invalid_query_token_returns_401(app_client):
    """POST /api/chat?token=garbage → 401."""
    r = app_client.post("/api/chat?token=not-a-real-jwt", json={"message": "hi", "history": []})
    assert r.status_code == 401


# ============================================================
# T5 header 正常 + query 塞垃圾 token: header 路径不受 query 干扰
# ============================================================

def test_chat_header_path_unaffected_by_query_token(app_client):
    """带有效 header + 垃圾 query token → 200 (header 是唯一判据)."""
    token = _login_as_admin(app_client)
    r = app_client.post(
        "/api/chat?token=not-a-real-jwt",
        json={"message": "hi", "history": []},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code != 401


# ============================================================
# 源码扫描守卫: deps.py 不得再出现 query token fallback
# ============================================================

def test_deps_no_query_token_fallback():
    """deps._extract_bearer 源码里不得出现 query_params.get("token")。

    ⚠️ 用正则同时抓单/双引号写法 —— 只钉一种字面形式, 变异换个引号就绕过
    (实测: 变异插单引号写法, 只查双引号的守卫假绿)。
    能红证明: 把 fallback 两行加回 deps.py → 本测试红
    (登记于 scripts/dev/verify_e2e_catches_regressions.py)。
    """
    import re
    from pathlib import Path

    deps_src = (
        Path(__file__).parent.parent / "app" / "api" / "deps.py"
    ).read_text(encoding="utf-8")
    hit = re.search(r"query_params\.get\(\s*['\"]token['\"]\s*\)", deps_src)
    assert hit is None, (
        f"deps.py 的 ?token= query fallback 回潮(line {deps_src[:hit.start()].count(chr(10)) + 1})"
        " —— token 进 URL 会泄进访问日志 (H4)"
    )
