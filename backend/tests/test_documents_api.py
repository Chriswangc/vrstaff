"""api/documents.py 单元测试 — upload / list / get / delete / permissions.

用 FastAPI TestClient + admin auth fixture + mock ingestion pipeline.
"""
import os
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient


@pytest.fixture
def temp_db(tmp_path):
    """临时库路径 — 已由 conftest._isolate_sqlite 全局守卫就位.

    ⚠️ 2026-09-29: 本文件曾整表清空生产 documents(2026-09-28 实踩)。
    现在路径隔离由全局守卫统一负责, 这里不再自己改 SQLITE_PATH ——
    原写法在 conftest 删 sys.modules 后 patch 会落在旧实例上, 等于没隔离。
    """
    from app.api import conversation
    conversation._conn_mgr._initialized = False
    yield str(tmp_path / "test.db")
    conversation._conn_mgr._initialized = False


@pytest.fixture
def auth_client(temp_db):
    from app.api import admin as admin_api
    from app.auth.password import hash_password
    from app.auth.user_repo import get_user_by_username, update_password_hash
    from app.main import app
    # P0-09 防护: upload 端点会启动 run_ingest daemon 线程 (真实库/跨测试污染),
    # 文档 API 测试不测 ingest 本体 → 统一 mock 掉
    with patch("app.api.documents.run_ingest"), \
         patch("app.ingestion.ingest.run_ingest"):
        client = TestClient(app)
        admin_api._ensure_tables()
        initial_pwd = admin_api.seed_initial_admin()
        if initial_pwd is None:
            user = get_user_by_username("admin")
            update_password_hash(user["id"], hash_password("admin123456"))
            initial_pwd = "admin123456"
        r = client.post("/api/auth/login", json={"username": "admin", "password": initial_pwd})
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        yield client, {"Authorization": f"Bearer {token}"}


# ============================================================
# 回归守卫: DB 隔离的模块身份不变量
# ============================================================

def test_sqlite_isolation_module_identity():
    """回归守卫: 隔离依赖 `from app import config` 拿到的实例就是 sys.modules 注册的那个.

    conftest._reset_app_modules 曾漏清裸 app 包 —— sys.modules 里的 app.* 被删后,
    包对象因被引用而存活, `from app import config` 通过 getattr 命中上一个测试遗留的
    旧实例（不触发重新 import, sys.modules 里没有它）, fixture 补丁打在死对象上;
    随后 auth_client 的 import 链重新 import 出第二个 app.config（读 .env → 生产库
    路径), 请求路径全部绑定它 → 测试数据静默写进生产库。
    2026-09-28 实踩: 生产 documents 表被测试整表清空 + 留下永久 processing 记录。

    本测试作为同 session 第 2 个及之后的测试运行时才暴露问题（首个测试二者天然一致）.
    """
    import sys

    from app import config
    registered = sys.modules.get("app.config")
    assert registered is config, (
        "app.config 实例与 sys.modules 脱钩 — _reset_app_modules 漏清了裸 app 包, "
        "DB 隔离将静默失效并把测试数据写进生产库"
    )


# ============================================================
# upload_document
# ============================================================

def test_upload_unsupported_file_type(auth_client):
    """上传 .exe 应 400 拒绝."""
    client, headers = auth_client
    r = client.post(
        "/api/documents/upload",
        files={"file": ("virus.exe", b"MZ\x00\x00", "application/octet-stream")},
        headers=headers,
    )
    assert r.status_code == 400
    assert "不支持的文件类型" in r.json()["detail"]


def test_upload_file_too_large(auth_client):
    """>20MB 文件应 400 拒绝."""
    client, headers = auth_client
    big = b"x" * (21 * 1024 * 1024)
    r = client.post(
        "/api/documents/upload",
        files={"file": ("big.md", big, "text/markdown")},
        headers=headers,
    )
    assert r.status_code == 400
    assert "20MB" in r.json()["detail"]


def test_upload_valid_md_returns_doc_id(auth_client):
    """合法 .md 上传返回 doc_id + processing 状态."""
    client, headers = auth_client
    # patch run_ingest 让 background thread 不真的跑
    with patch("app.api.documents.run_ingest") as mock_ingest:
        r = client.post(
            "/api/documents/upload",
            files={"file": ("test.md", b"# Hello", "text/markdown")},
            headers=headers,
        )
    assert r.status_code == 200
    body = r.json()
    assert "doc_id" in body
    assert body["status"] == "processing"
    mock_ingest.assert_called_once()


def test_upload_valid_txt(auth_client):
    """.txt 也接受."""
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        r = client.post(
            "/api/documents/upload",
            files={"file": ("note.txt", b"hello", "text/plain")},
            headers=headers,
        )
    assert r.status_code == 200


def test_upload_requires_auth(auth_client):
    """无 token 应 401."""
    client, _ = auth_client
    r = client.post(
        "/api/documents/upload",
        files={"file": ("x.md", b"# x", "text/markdown")},
    )
    assert r.status_code == 401


# ============================================================
# get_documents (list)
# ============================================================

def test_list_documents_empty(auth_client):
    """无文档 → 空列表.

    隔离正常时每个测试的 temp db 天然为空, 无需清表.
    ⚠️ 曾在这里无条件 `DELETE FROM documents` 兜底前序测试的污染 —— 隔离失效时
    这行清空的是【生产库】(2026-09-28 实踩, 生产 documents 被整表清掉)。现在由
    conftest 修复 + test_sqlite_isolation_module_identity 守卫; 若本测试失败,
    说明隔离又坏了, 应修隔离而不是恢复清表。
    """
    client, headers = auth_client
    r = client.get("/api/documents", headers=headers)
    assert r.status_code == 200
    assert r.json()["documents"] == []


def test_list_documents_after_upload(auth_client):
    """上传后再 list 应该看到."""
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        client.post(
            "/api/documents/upload",
            files={"file": ("a.md", b"# A", "text/markdown")},
            headers=headers,
        )
    r = client.get("/api/documents", headers=headers)
    assert r.status_code == 200
    docs = r.json()["documents"]
    assert len(docs) >= 1


# ============================================================
# get_document_api
# ============================================================

def test_get_document_not_found(auth_client):
    client, headers = auth_client
    r = client.get("/api/documents/doc_does_not_exist", headers=headers)
    assert r.status_code == 404


def test_get_document_existing(auth_client):
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        up = client.post(
            "/api/documents/upload",
            files={"file": ("g.md", b"# G", "text/markdown")},
            headers=headers,
        )
    doc_id = up.json()["doc_id"]
    r = client.get(f"/api/documents/{doc_id}", headers=headers)
    assert r.status_code == 200
    assert r.json()["id"] == doc_id


# ============================================================
# delete_document
# ============================================================

def test_delete_document_not_found(auth_client):
    client, headers = auth_client
    r = client.delete("/api/documents/doc_does_not_exist", headers=headers)
    assert r.status_code == 404


def test_delete_processing_blocked(auth_client):
    """正在 processing 的文档删除返回 409."""
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        up = client.post(
            "/api/documents/upload",
            files={"file": ("p.md", b"# P", "text/markdown")},
            headers=headers,
        )
    doc_id = up.json()["doc_id"]
    # status 默认为 processing
    r = client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert r.status_code == 409
    assert "导入进行中" in r.json()["detail"]


# ============================================================
# update_document_permissions
# ============================================================

def test_update_permissions_404_on_missing(auth_client):
    client, headers = auth_client
    r = client.put(
        "/api/documents/doc_missing/permissions",
        json={"is_public": False},
        headers=headers,
    )
    assert r.status_code == 404


def test_update_permissions_invalid_security_level(auth_client):
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        up = client.post(
            "/api/documents/upload",
            files={"file": ("q.md", b"# Q", "text/markdown")},
            headers=headers,
        )
    doc_id = up.json()["doc_id"]
    # 改 status 为 published 才能改权限
    from app.ingestion.ingest import _update_doc
    _update_doc(doc_id, doc_status="published")
    r = client.put(
        f"/api/documents/{doc_id}/permissions",
        json={"security_level": "ultra_top_secret"},
        headers=headers,
    )
    assert r.status_code == 400


def test_update_permissions_invalid_doc_status(auth_client):
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        up = client.post(
            "/api/documents/upload",
            files={"file": ("r.md", b"# R", "text/markdown")},
            headers=headers,
        )
    doc_id = up.json()["doc_id"]
    from app.ingestion.ingest import _update_doc
    _update_doc(doc_id, doc_status="published")
    r = client.put(
        f"/api/documents/{doc_id}/permissions",
        json={"doc_status": "destroyed"},
        headers=headers,
    )
    assert r.status_code == 400


def test_update_permissions_empty_team_id(auth_client):
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        up = client.post(
            "/api/documents/upload",
            files={"file": ("s.md", b"# S", "text/markdown")},
            headers=headers,
        )
    doc_id = up.json()["doc_id"]
    from app.ingestion.ingest import _update_doc
    _update_doc(doc_id, doc_status="published")
    r = client.put(
        f"/api/documents/{doc_id}/permissions",
        json={"team_id": "   "},
        headers=headers,
    )
    assert r.status_code == 400


def test_update_permissions_success(auth_client):
    client, headers = auth_client
    with patch("app.api.documents.run_ingest"):
        up = client.post(
            "/api/documents/upload",
            files={"file": ("t.md", b"# T", "text/markdown")},
            headers=headers,
        )
    doc_id = up.json()["doc_id"]
    from app.ingestion.ingest import _update_doc
    _update_doc(doc_id, doc_status="published")
    r = client.put(
        f"/api/documents/{doc_id}/permissions",
        json={"is_public": False, "security_level": "internal", "doc_status": "draft"},
        headers=headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "is_public" in body["updated"]


# ============================================================
# read_deny_user 解析器 (读取侧, 唯一实现在 permissions.row_adapter)
# ============================================================
# ⚠️ 这组测试原先 import 的是 `app.api.documents.json_loads` —— 那个逐字重复的
#   本地实现已删除, 5 份实现收成 1 份(ADR-0003)。断言全部保留, 只改 import。

def test_json_loads_none_returns_empty():
    from app.permissions.row_adapter import parse_id_list
    assert parse_id_list(None) == []


def test_json_loads_invalid_json_returns_empty():
    from app.permissions.row_adapter import parse_id_list
    assert parse_id_list("not json") == []


def test_json_loads_non_list_returns_empty():
    from app.permissions.row_adapter import parse_id_list
    assert parse_id_list('{"x": 1}') == []


def test_json_loads_valid_list():
    from app.permissions.row_adapter import parse_id_list
    assert parse_id_list('["a","b"]') == ["a", "b"]
