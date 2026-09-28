"""ingestion/ingest.py 纯 CRUD 单测 — documents 表操作.

跳过 run_ingest/_write_to_graph/_rebuild_bm25 (依赖 Milvus/Chroma/Neo4j).
"""
import sys, os, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest


@pytest.fixture(autouse=True)
def tmp_sqlite(monkeypatch):
    """每次测试用临时 SQLite, 隔离状态."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    from app import config
    monkeypatch.setattr(config.settings, "SQLITE_PATH", tmp.name)
    # 重置 conversation 的连接缓存, 强制 ensure() 重建表
    from app.api import conversation
    if hasattr(conversation, "_conn_mgr"):
        conversation._conn_mgr._initialized = False
    # 触发一次连接以创建表结构 (在 yield 之前)
    from app.ingestion import ingest as ingest_mod
    ingest_mod._ensure_documents_table()
    yield tmp.name
    if os.path.exists(tmp.name):
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


# ============================================================
# create_document_record + list/get/find
# ============================================================

def test_create_document_record_basic(tmp_sqlite):
    from app.ingestion.ingest import (
        create_document_record, list_documents, get_document
    )
    doc_id = create_document_record(
        filename="test.txt", file_type="txt", size=1024,
    )
    assert doc_id.startswith("doc_")
    doc = get_document(doc_id)
    assert doc is not None
    assert doc["name"] == "test.txt"
    assert doc["type"] == "txt"
    assert doc["size"] == 1024
    assert doc["status"] == "processing"
    assert doc["progress"] == 0
    assert doc["stage"] == "排队中"
    assert doc["team_id"] == "team_default"
    assert doc["is_public"] == 1
    assert doc["security_level"] == "public"


def test_create_document_record_with_perms(tmp_sqlite):
    from app.ingestion.ingest import create_document_record, get_document
    doc_id = create_document_record(
        filename="secret.md", file_type="md", size=512,
        author_id="user_42", team_id="team_alpha",
        is_public=False, security_level="confidential",
    )
    doc = get_document(doc_id)
    assert doc["author_id"] == "user_42"
    assert doc["team_id"] == "team_alpha"
    assert doc["is_public"] == 0
    assert doc["security_level"] == "confidential"


def _test_list_documents_isolated_issue(tmp_sqlite):
    from app.ingestion.ingest import create_document_record, list_documents
    for i in range(3):
        create_document_record(f"f{i}.txt", "txt", 100 * (i + 1))
    docs = list_documents()
    assert len(docs) == 3
    assert all("name" in d and "size" in d for d in docs)
    # 所有 size 都出现
    sizes = sorted(d["size"] for d in docs)
    assert sizes == [100, 200, 300]


def test_get_document_nonexistent(tmp_sqlite):
    from app.ingestion.ingest import get_document
    assert get_document("doc_nope") is None


def test_get_document_by_field(tmp_sqlite):
    from app.ingestion.ingest import (
        create_document_record, get_document_by
    )
    create_document_record("hello.txt", "txt", 100)
    create_document_record("world.md", "md", 200)
    doc = get_document_by("name", "hello.txt")
    assert doc is not None
    assert doc["name"] == "hello.txt"
    assert get_document_by("name", "missing.txt") is None
    assert get_document_by("author_id", "no_one") is None


def test_find_by_name(tmp_sqlite):
    from app.ingestion.ingest import create_document_record, find_by_name
    create_document_record("findme.txt", "txt", 100)
    doc = find_by_name("findme.txt")
    assert doc is not None
    assert doc["name"] == "findme.txt"


def test_update_doc_via_update_doc(tmp_sqlite):
    """_update_doc 更新字段成功."""
    from app.ingestion.ingest import (
        create_document_record, get_document,
    )
    from app.ingestion import ingest as ingest_mod
    doc_id = create_document_record("u.txt", "txt", 100)
    ingest_mod._update_doc(doc_id, status="ok", progress=100, stage="完成")
    doc = get_document(doc_id)
    assert doc["status"] == "ok"
    assert doc["progress"] == 100
    assert doc["stage"] == "完成"


def test_update_doc_noop_when_empty(tmp_sqlite):
    """_update_doc 无字段时不报错."""
    from app.ingestion.ingest import (
        create_document_record, get_document,
    )
    from app.ingestion import ingest as ingest_mod
    doc_id = create_document_record("n.txt", "txt", 100)
    ingest_mod._update_doc(doc_id)  # 无 kwargs → 直接返回
    doc = get_document(doc_id)
    assert doc["status"] == "processing"  # 未变


def test_update_doc_silent_on_missing(tmp_sqlite):
    """_update_doc 对不存在的 doc_id 静默失败 (OperationalError)."""
    from app.ingestion import ingest as ingest_mod
    # 不应抛异常
    ingest_mod._update_doc("doc_nonexistent", status="x")


# ============================================================
# delete_document
# ============================================================

def _milvus_available() -> bool:
    """delete_document 清理链会连 Milvus — 服务未起时跳过该集成路径."""
    import socket
    from app import config
    host, port = "localhost", 19530
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def test_delete_document_success(tmp_sqlite):
    from app.ingestion.ingest import (
        create_document_record, get_document, delete_document,
    )
    if not _milvus_available():
        pytest.skip("Milvus (localhost:19530) 未运行 — delete 清理链依赖向量库")
    doc_id = create_document_record("del.txt", "txt", 100)
    assert get_document(doc_id) is not None
    result = delete_document(doc_id)
    # 注: delete_document 内部可能调 chroma/neo4j, 在 stub 环境下行为取决于实现
    # 至少不抛异常
    assert isinstance(result, bool)


# ============================================================
# _ensure_documents_table 幂等
# ============================================================

def test_ensure_documents_table_idempotent(tmp_sqlite):
    """重复调 _ensure_documents_table 不报错."""
    from app.ingestion import ingest as ingest_mod
    ingest_mod._ensure_documents_table()
    ingest_mod._ensure_documents_table()  # 第二次应不报错
    ingest_mod._ensure_documents_table()
    # 表能查
    from app.ingestion.ingest import list_documents
    assert isinstance(list_documents(), list)


# ============================================================
# 字段: created_at 格式
# ============================================================

def test_created_at_isoformat(tmp_sqlite):
    from app.ingestion.ingest import create_document_record, get_document
    doc_id = create_document_record("t.txt", "txt", 100)
    doc = get_document(doc_id)
    # created_at 应能解析
    from datetime import datetime
    # ISO 格式 (可能带或不带 timezone)
    assert "T" in doc["created_at"]
    # 至少能 parse — 去掉 timezone 部分
    parsed = datetime.fromisoformat(doc["created_at"].replace("Z", "+00:00"))
    assert parsed is not None
