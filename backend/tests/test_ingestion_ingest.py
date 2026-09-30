"""ingestion/ingest.py 单元测试 — _write_to_graph, delete, rebuild_bm25, run_ingest"""
from unittest.mock import MagicMock, patch


def _fake_strategy(texts: list[str]) -> MagicMock:
    """分块策略替身 — run_ingest 现在经 get_strategy().split() 取分块。

    ⚠️ 必须返回 Chunk 对象而不是 str: ingest 会做 [c.text for c in chunks],
    给 str 会抛 AttributeError 并被 run_ingest 吞成 status="error" ——
    那样下面所有断言都会以"流水线根本没跑"的方式通过（假绿）。
    """
    from app.chunking.base import Chunk

    strategy = MagicMock()
    strategy.name = "fake"
    strategy.split.return_value = [
        Chunk(text=t, index=i) for i, t in enumerate(texts)
    ]
    return strategy


def test_write_to_graph_basic():
    """_write_to_graph merges Document + entities + relations."""
    from app.ingestion import ingest
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    with patch.object(ingest, "get_neo4j_driver", return_value=mock_driver):
        extraction = {
            "entities": [
                {"name": "iPhone", "label": "Product", "description": "phone"},
                {"name": "Apple", "label": "Company", "description": "co"},
            ],
            "relations": [
                {"from": "iPhone", "to": "Apple", "type": "MADE_BY"},
            ],
        }
        ingest._write_to_graph("doc_abc", "test.md", extraction)
    # Document MERGE + 2 entity MERGE + 2 MENTIONS + 1 relation MERGE
    assert sess.run.call_count >= 6


def test_write_to_graph_skip_relation_missing_endpoint():
    """Relations with missing endpoints are silently skipped."""
    from app.ingestion import ingest
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    with patch.object(ingest, "get_neo4j_driver", return_value=mock_driver):
        extraction = {
            "entities": [{"name": "iPhone", "label": "Product"}],
            "relations": [
                {"from": "iPhone", "to": "Apple", "type": "MADE_BY"},  # "Apple" not in entities
            ],
        }
        ingest._write_to_graph("doc_abc", "test.md", extraction)
    # Document MERGE + 1 entity MERGE + 1 MENTIONS, NO relation MERGE
    assert sess.run.call_count == 3


def test_find_label_returns_label_or_none():
    """_find_label returns label for matched entity, None for missing."""
    from app.ingestion.ingest import _find_label
    entities = [
        {"name": "A", "label": "Product"},
        {"name": "B", "label": "Company"},
    ]
    assert _find_label("A", entities) == "Product"
    assert _find_label("B", entities) == "Company"
    assert _find_label("C", entities) is None
    assert _find_label("", []) is None


def test_rebuild_bm25():
    """_rebuild_bm25 reads from chroma_store, builds BM25, saves to disk."""
    from app.ingestion import ingest
    mock_store = MagicMock()
    mock_store.get_all.side_effect = [
        [{"id": "f1", "text": "FAQ1 content"}],
        [{"id": "d1", "text": "Doc1 content"}, {"id": "d2", "text": "Doc2"}],
    ]
    mock_bm25 = MagicMock()
    with patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "BM25Index", return_value=mock_bm25), \
         patch("builtins.print"):  # suppress progress prints
        ingest._rebuild_bm25()
    mock_bm25.build.assert_called_once()
    build_args = mock_bm25.build.call_args[0][0]
    assert len(build_args) == 3  # 1 faq + 2 docs
    mock_bm25.save.assert_called_once()


def test_rebuild_bm25_swallows_collection_errors():
    """_rebuild_bm25 swallows per-collection errors but continues."""
    from app.ingestion import ingest
    mock_store = MagicMock()
    mock_store.get_all.side_effect = [
        Exception("milvus down"),
        [{"id": "d1", "text": "doc"}],
    ]
    mock_bm25 = MagicMock()
    with patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "BM25Index", return_value=mock_bm25), \
         patch("builtins.print"):
        ingest._rebuild_bm25()
    # Only "d1" survives since "faqs" raised
    entries = mock_bm25.build.call_args[0][0]
    assert len(entries) == 1


def test_rebuild_bm25_skips_empty_text():
    """_rebuild_bm25 filters out empty-text entries."""
    from app.ingestion import ingest
    mock_store = MagicMock()
    # Two collections both with same data
    mock_store.get_all.side_effect = [
        [
            {"id": "1", "text": "valid"},
            {"id": "2", "text": "   "},
            {"id": "3", "text": ""},
        ],
        [
            {"id": "1", "text": "valid"},
            {"id": "2", "text": "   "},
            {"id": "3", "text": ""},
        ],
    ]
    mock_bm25 = MagicMock()
    with patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "BM25Index", return_value=mock_bm25), \
         patch("builtins.print"):
        ingest._rebuild_bm25()
    entries = mock_bm25.build.call_args[0][0]
    # 2 collections × 1 valid entry each = 2 total
    assert len(entries) == 2
    assert all(e["text"] == "valid" for e in entries)


def test_run_ingest_happy_path():
    """run_ingest executes full pipeline and updates progress."""
    from app.ingestion import ingest
    mock_store = MagicMock()
    extraction = {
        "entities": [{"name": "A", "label": "Product"}],
        "relations": [],
    }
    with patch.object(ingest, "parse_document", return_value="some text"), \
         patch.object(ingest, "get_strategy", return_value=_fake_strategy(["c1", "c2"])), \
         patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "extract_from_chunks", return_value=extraction), \
         patch.object(ingest, "_write_to_graph"), \
         patch.object(ingest, "_rebuild_bm25"), \
         patch.object(ingest, "_update_doc") as mock_update, \
         patch("builtins.print"):
        ingest.run_ingest("doc_xyz", "test.md", b"content")
    # Last update should set status=ok, progress=100
    last_kwargs = mock_update.call_args_list[-1].kwargs
    assert last_kwargs.get("progress") == 100
    assert last_kwargs.get("status") == "ok"
    assert last_kwargs.get("chunk_count") == 2


def test_run_ingest_extract_failure_partial_status():
    """LLM extraction failure → status=partial, pipeline continues."""
    from app.ingestion import ingest
    mock_store = MagicMock()
    with patch.object(ingest, "parse_document", return_value="text"), \
         patch.object(ingest, "get_strategy", return_value=_fake_strategy(["c1"])), \
         patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "extract_from_chunks", side_effect=RuntimeError("LLM down")), \
         patch.object(ingest, "_write_to_graph"), \
         patch.object(ingest, "_rebuild_bm25"), \
         patch.object(ingest, "_update_doc") as mock_update, \
         patch("builtins.print"):
        ingest.run_ingest("doc_xyz", "test.md", b"content")
    last_kwargs = mock_update.call_args_list[-1].kwargs
    assert last_kwargs.get("status") == "partial"
    assert last_kwargs.get("entity_count") == 0


def test_run_ingest_progress_callback():
    """on_extract progress callback updates doc progress between 60-92."""
    from app.ingestion import ingest
    mock_store = MagicMock()
    extraction = {"entities": [], "relations": []}
    progress_calls = []
    def capture_progress(d, **kwargs):
        progress_calls.append(kwargs.get("progress"))
    with patch.object(ingest, "parse_document", return_value="text"), \
         patch.object(ingest, "get_strategy", return_value=_fake_strategy(["c1", "c2"])), \
         patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "extract_from_chunks", side_effect=lambda chunks, max_chunks, progress_cb: [progress_cb(d, t) for d, t in [(0, 2), (1, 2), (2, 2)]] or extraction), \
         patch.object(ingest, "_write_to_graph", MagicMock()), \
         patch.object(ingest, "_rebuild_bm25", MagicMock()), \
         patch.object(ingest, "_update_doc", MagicMock(side_effect=capture_progress)), \
         patch("builtins.print"):
        ingest.run_ingest("doc_xyz", "test.md", b"content")
    # Progress should hit 60, 76, 92 (60 + done/total * 32)
    assert 60 in progress_calls
    assert 92 in progress_calls


def test_run_ingest_top_level_exception():
    """Top-level exception sets status=error + error_msg."""
    from app.ingestion import ingest
    error_updates = []
    def track(d, **kw):
        error_updates.append(kw)
    with patch.object(ingest, "parse_document", side_effect=ValueError("parse fail")), \
         patch.object(ingest, "_update_doc", side_effect=track), \
         patch("builtins.print"):
        try:
            ingest.run_ingest("doc_xyz", "bad.md", b"x")
        except ValueError:
            pass
    assert error_updates, "expected _update_doc to be called"
    final = error_updates[-1]
    assert final.get("status") == "error"
    assert "parse fail" in final.get("error_msg", "")


def _doc_row(file_path: str = "") -> dict:
    """构造与生产一致的 documents 行。

    ⚠️ 为什么是 dict 而不是 tuple:
      生产 `_get_db()` 设了 `row_factory = sqlite3.Row`, 行支持 `row["col"]`
      与 `row.keys()`。这 3 个用例此前返回裸 tuple, 只因 delete_document
      当时只做 `if not row` 真值判断、从不索引列, 贫瘠的替身一直没暴露;
      加入原件清理 (要读 file_path) 后才顶出 AttributeError。
      按约定 #14「替身必须与生产运行时契约一致」, 这里改替身而不是让
      生产代码去迁就一个生产里不存在的假象。
    """
    return {"id": "doc_xyz", "file_path": file_path}


def test_delete_document_not_found():
    """delete_document returns False when doc_id missing."""
    from app.ingestion import ingest
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db") as mock_gd:
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = None
        mock_gd.return_value = mock_conn
        result = ingest.delete_document("doc_missing")
    assert result is False


def test_delete_document_success():
    """delete_document cleans SQLite + chroma + neo4j + bm25 + 原件."""
    from app.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    mock_store = MagicMock()
    mock_store.delete_by_where.return_value = 5
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "get_neo4j_driver", return_value=mock_driver), \
         patch.object(ingest, "_rebuild_bm25") as mock_bm, \
         patch.object(ingest, "delete_original_file") as mock_del_file, \
         patch("builtins.print"):
        result = ingest.delete_document("doc_xyz")
    assert result is True
    mock_store.delete_by_where.assert_called_once_with("documents", {"doc_id": "doc_xyz"})
    sess.run.assert_called_once()
    mock_bm.assert_called_once()
    # 第五处清理: 原件删除必须被调用 (约定 #7 删除链四处全清 → 五处)
    mock_del_file.assert_called_once_with("")


def test_delete_document_removes_original_file():
    """清理链第五处: 磁盘原件随文档一起删除."""
    from app.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row(
        file_path="D:/uploads/doc_xyz.pdf"
    )
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_chroma_store"), \
         patch.object(ingest, "get_neo4j_driver"), \
         patch.object(ingest, "_rebuild_bm25"), \
         patch.object(ingest, "delete_original_file") as mock_del_file, \
         patch("builtins.print"):
        ingest.delete_document("doc_xyz")
    mock_del_file.assert_called_once_with("D:/uploads/doc_xyz.pdf")


def test_delete_document_chroma_failure_continues():
    """Chroma delete failure doesn't abort — still deletes neo4j + bm25."""
    from app.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    mock_store = MagicMock()
    mock_store.delete_by_where.side_effect = Exception("milvus timeout")
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "get_neo4j_driver", return_value=mock_driver), \
         patch.object(ingest, "_rebuild_bm25", MagicMock()), \
         patch("builtins.print"):
        ingest.delete_document("doc_xyz")
    # neo4j still called
    sess.run.assert_called_once()


def test_delete_document_neo4j_failure_continues():
    """Neo4j failure doesn't abort — bm25 still rebuilds."""
    from app.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    mock_driver = MagicMock()
    mock_driver.session.side_effect = Exception("neo4j timeout")
    mock_store = MagicMock()
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_chroma_store", return_value=mock_store), \
         patch.object(ingest, "get_neo4j_driver", return_value=mock_driver), \
         patch.object(ingest, "_rebuild_bm25", MagicMock()) as mock_bm, \
         patch("builtins.print"):
        ingest.delete_document("doc_xyz")
    mock_bm.assert_called_once()
