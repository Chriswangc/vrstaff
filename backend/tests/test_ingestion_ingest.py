"""ingestion/ingest.py 单元测试 — _write_to_graph, delete, rebuild_bm25, run_ingest

背景（切片 5 后的新契约）
----------------------------------------------------------------
本文件守的是**新向量契约**下的不变式:
  · 用户文档写进 **(激活包, user_documents)**，删除时按同一坐标删；
  · BM25 重建从 **(pack_id, collection)** 读回**行式**结果
    （`{"id", "document", "distance", "metadata"}`，正文键是 `document`）。

旧契约（Milvus/Chroma）退役的原因: 集合名是拼出来的
（`<pack>__user_documents`），写侧写全局 `documents`、检索读包级集合
⇒ 写读口径不一致。新契约把定位单位改成两列，写删两侧坐标必须一致。

⭐ patch 点: `ingest.get_vector_store`（模块级 import）。
"""

from unittest.mock import MagicMock, patch

from app.storage.ports import COLLECTION_FAQS, COLLECTION_USER_DOCUMENTS


def _row(row_id: str, text: str) -> dict:
    """构造一行**行式**向量结果（生产 `get_all` 的形状）。

    ⚠️ 正文键是 `document`（旧 Chroma 的 `text` 已退役）—— 生产
    `_rebuild_bm25` 读的就是 `doc.get("document")`。
    """
    return {
        "id": row_id,
        "document": text,
        "distance": 0.0,
        "metadata": {"doc_id": row_id},
    }


def _fake_strategy(texts: list[str]) -> MagicMock:
    """分块策略替身 — run_ingest 现在经 get_strategy().split() 取分块。

    ⚠️ 必须返回 Chunk 对象而不是 str: ingest 会做 [c.text for c in chunks],
    给 str 会抛 AttributeError 并被 run_ingest 吞成 status="error" ——
    那样下面所有断言都会以"流水线根本没跑"的方式通过（假绿）。
    """
    from app.knowledge.chunking.base import Chunk

    strategy = MagicMock()
    strategy.name = "fake"
    strategy.split.return_value = [
        Chunk(text=t, index=i) for i, t in enumerate(texts)
    ]
    return strategy


def test_write_to_graph_basic():
    """_write_to_graph merges Document + entities + relations."""
    from app.knowledge.ingestion import ingest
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
    from app.knowledge.ingestion import ingest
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
    from app.knowledge.ingestion.ingest import _find_label
    entities = [
        {"name": "A", "label": "Product"},
        {"name": "B", "label": "Company"},
    ]
    assert _find_label("A", entities) == "Product"
    assert _find_label("B", entities) == "Company"
    assert _find_label("C", entities) is None
    assert _find_label("", []) is None


def test_rebuild_bm25():
    """_rebuild_bm25 从向量库读回两集合文本, builds BM25, saves to disk."""
    from app.knowledge.ingestion import ingest
    mock_store = MagicMock()
    # ⚠️ 调用顺序 = 生产循环顺序: (COLLECTION_FAQS, COLLECTION_USER_DOCUMENTS)
    mock_store.get_all.side_effect = [
        [_row("f1", "FAQ1 content")],
        [_row("d1", "Doc1 content"), _row("d2", "Doc2")],
    ]
    mock_bm25 = MagicMock()
    with patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "BM25Index", return_value=mock_bm25), \
         patch("builtins.print"):  # suppress progress prints
        ingest._rebuild_bm25()
    mock_bm25.build.assert_called_once()
    build_args = mock_bm25.build.call_args[0][0]
    ids = {str(e["id"]) for e in build_args}
    # ① store 里的三条都在（1 faq + 2 docs）
    assert {"f1", "d1", "d2"} <= ids, (
        f"store 的条目没进索引: {ids} —— 重建把向量库里的东西丢了"
    )
    # ② ⭐ **包自带文档的条目也在**（规约决策 47，2026-12-06 接线时补上）
    #    不带上它们 ⇒ 用户上传一份文档，就会把包里的知识从关键词检索里整个抹掉
    #    （症状无报错：BM25 只是"无命中"）。
    from app.packs.runtime import active_pack_id

    prefix = f"pkg_{active_pack_id()}_"
    assert any(i.startswith(prefix) for i in ids), (
        f"索引里没有当前包的条目（前缀 {prefix}）—— "
        "重建会把包自带知识从关键词检索里整个抹掉"
    )
    mock_bm25.save.assert_called_once()


def test_rebuild_bm25_reads_the_two_user_scoped_collections():
    """⭐ 重建必须按 **(pack_id, collection)** 两列读回, 且读的是用户文档 + FAQ。

    旧契约读的是集合名（faqs / documents）; 新契约两列定位。
    写读口径不一致（写 user_documents、读别的集合）⇒ 用户导入的文档
    在关键词检索里召不回, 且没有任何报错。
    """
    from app.knowledge.ingestion import ingest

    seen: list[tuple] = []
    mock_store = MagicMock()
    mock_store.get_all.side_effect = lambda pack_id, collection: (
        seen.append((pack_id, collection)) or [_row("f1", "FAQ1 content")]
    )
    mock_bm25 = MagicMock()
    with patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "BM25Index", return_value=mock_bm25), \
         patch("builtins.print"):
        ingest._rebuild_bm25()

    from app.packs.runtime import active_pack_id

    assert seen == [
        (active_pack_id(), COLLECTION_FAQS),
        (active_pack_id(), COLLECTION_USER_DOCUMENTS),
    ], f"重建读的坐标不对: {seen}"


def test_rebuild_bm25_partial_failure_aborts_and_keeps_old_index():
    """⚠️ 语义修订 (2026-12-05 评审修复, P1): 一路读失败 ⇒ 整次重建中止, 不写索引。

    旧断言是「吞掉单集合错误、用剩下的继续重建」—— 那会用残缺数据覆盖完整索引
    (faqs 读失败 ⇒ 116 条 FAQ 从关键词检索里消失)。完整的现场与理由见
    tests/test_ingest_bm25_rebuild_guard.py::test_partial_failure_keeps_existing_index。
    """
    from app.knowledge.ingestion import ingest
    mock_store = MagicMock()
    mock_store.get_all.side_effect = [
        RuntimeError("vector store down"),
        [_row("d1", "doc")],
    ]
    mock_bm25 = MagicMock()
    with patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "BM25Index", return_value=mock_bm25), \
         patch("builtins.print"):
        ingest._rebuild_bm25()
    mock_bm25.build.assert_not_called()  # 读失败了一路却还是重建了
    mock_bm25.save.assert_not_called()


def test_rebuild_bm25_skips_empty_text():
    """_rebuild_bm25 filters out empty-text entries."""
    from app.knowledge.ingestion import ingest
    mock_store = MagicMock()
    # Two collections both with same data
    mock_store.get_all.side_effect = [
        [
            _row("1", "valid"),
            _row("2", "   "),
            _row("3", ""),
        ],
        [
            _row("1", "valid"),
            _row("2", "   "),
            _row("3", ""),
        ],
    ]
    mock_bm25 = MagicMock()
    with patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "BM25Index", return_value=mock_bm25), \
         patch("builtins.print"):
        ingest._rebuild_bm25()
    entries = mock_bm25.build.call_args[0][0]
    # ⭐ 索引里现在还有**包自带文档**的条目（规约决策 47）⇒ 只对
    #   **来自 store 的那几条**断言"空文本被过滤掉"。
    from_store = [e for e in entries if not str(e["id"]).startswith("pkg_")]
    # 2 collections × 1 valid entry each = 2 total
    assert len(from_store) == 2
    assert all(e["text"] == "valid" for e in from_store)


def test_run_ingest_happy_path():
    """run_ingest executes full pipeline and updates progress."""
    from app.knowledge.ingestion import ingest
    mock_store = MagicMock()
    extraction = {
        "entities": [{"name": "A", "label": "Product"}],
        "relations": [],
    }
    with patch.object(ingest, "parse_document", return_value="some text"), \
         patch.object(ingest, "get_strategy", return_value=_fake_strategy(["c1", "c2"])), \
         patch.object(ingest, "get_vector_store", return_value=mock_store), \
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
    from app.knowledge.ingestion import ingest
    mock_store = MagicMock()
    with patch.object(ingest, "parse_document", return_value="text"), \
         patch.object(ingest, "get_strategy", return_value=_fake_strategy(["c1"])), \
         patch.object(ingest, "get_vector_store", return_value=mock_store), \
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
    from app.knowledge.ingestion import ingest
    mock_store = MagicMock()
    extraction = {"entities": [], "relations": []}
    progress_calls = []
    def capture_progress(d, **kwargs):
        progress_calls.append(kwargs.get("progress"))
    with patch.object(ingest, "parse_document", return_value="text"), \
         patch.object(ingest, "get_strategy", return_value=_fake_strategy(["c1", "c2"])), \
         patch.object(ingest, "get_vector_store", return_value=mock_store), \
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
    from app.knowledge.ingestion import ingest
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
    from app.knowledge.ingestion import ingest
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db") as mock_gd:
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = None
        mock_gd.return_value = mock_conn
        result = ingest.delete_document("doc_missing")
    assert result is False


def test_delete_document_success():
    """delete_document cleans SQLite + 向量库 + neo4j + bm25 + 原件."""
    from app.knowledge.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    mock_store = MagicMock()
    mock_store.delete_by_where.return_value = 5
    # 实体来源维护 (2026-12-05 起删除链的一部分) 在这里换成替身:
    # 本用例钉的是「Document 节点恰好删一次」, 来源维护的顺序/容错见文件末尾的用例。
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "get_neo4j_driver", return_value=mock_driver), \
         patch.object(ingest, "ensure_entity_sources_backfilled"), \
         patch.object(ingest, "detach_document_from_entities"), \
         patch.object(ingest, "_rebuild_bm25") as mock_bm, \
         patch.object(ingest, "delete_original_file") as mock_del_file, \
         patch("builtins.print"):
        result = ingest.delete_document("doc_xyz")
    assert result is True
    # ⭐ 新契约: 删除坐标必须与写入坐标**完全一致**（激活包, user_documents）。
    # 旧实现写全局 documents、检索读 <pack>__user_documents ⇒ 删不掉旧块 ⇒
    # "文档明明删了却还能搜到"的孤儿块（且没有任何报错）。
    from app.packs.runtime import active_pack_id

    mock_store.delete_by_where.assert_called_once_with(
        active_pack_id(), COLLECTION_USER_DOCUMENTS, {"doc_id": "doc_xyz"}
    )
    sess.run.assert_called_once()
    mock_bm.assert_called_once()
    # 第五处清理: 原件删除必须被调用 (约定 #7 删除链四处全清 → 五处)
    mock_del_file.assert_called_once_with("")


def test_delete_document_removes_original_file():
    """清理链第五处: 磁盘原件随文档一起删除."""
    from app.knowledge.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row(
        file_path="D:/uploads/doc_xyz.pdf"
    )
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_vector_store"), \
         patch.object(ingest, "get_neo4j_driver"), \
         patch.object(ingest, "_rebuild_bm25"), \
         patch.object(ingest, "delete_original_file") as mock_del_file, \
         patch("builtins.print"):
        ingest.delete_document("doc_xyz")
    mock_del_file.assert_called_once_with("D:/uploads/doc_xyz.pdf")


def test_delete_document_vector_store_failure_continues():
    """向量库删除失败 doesn't abort — still deletes neo4j + bm25."""
    from app.knowledge.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    mock_store = MagicMock()
    mock_store.delete_by_where.side_effect = Exception("vector store timeout")
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "get_neo4j_driver", return_value=mock_driver), \
         patch.object(ingest, "ensure_entity_sources_backfilled"), \
         patch.object(ingest, "detach_document_from_entities"), \
         patch.object(ingest, "_rebuild_bm25", MagicMock()), \
         patch("builtins.print"):
        ingest.delete_document("doc_xyz")
    # neo4j still called
    sess.run.assert_called_once()


def test_delete_document_neo4j_failure_continues():
    """Neo4j failure doesn't abort — bm25 still rebuilds."""
    from app.knowledge.ingestion import ingest
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    mock_driver = MagicMock()
    mock_driver.session.side_effect = Exception("neo4j timeout")
    mock_store = MagicMock()
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "get_neo4j_driver", return_value=mock_driver), \
         patch.object(ingest, "_rebuild_bm25", MagicMock()) as mock_bm, \
         patch("builtins.print"):
        ingest.delete_document("doc_xyz")
    mock_bm.assert_called_once()


# ============================================================
# 实体来源 (2026-12-05 评审修复 P0): 写入 / 删除链 / 回填
#
# 背景: 图谱实体的可见性靠 source_doc_ids (来自哪些文档) + ingest_created
# (是不是导入建出来的) 判定, 但此前**没有任何写入方** ⇒ 私密文档抽出的实体全员可见。
# 这组用例钉住三件事: 导入时写、删除时清、存量启动时补。
# ⚠️ 替身驱动只记录、不执行 Cypher —— 这里守的是语句结构与调用顺序。
#   这些语句的真实行为是在一次性 Neo4j 5.25 实例上用真代码跑过 28 个场景验证的
#   (回填判出身 / 同名合并不误伤种子 / 黑名单两种存储形态 / 删除链), 单测覆盖不了
#   "Cypher 语法与语义是否成立" 这一层 —— valueType() 返回 'STRING NOT NULL' 这种
#   问题就是那样才发现的。
# ============================================================


class _Record:
    """session.run 的返回值替身: 可迭代, 也可 .single()。"""

    def __init__(self, row=None):
        self._rows = [row] if row is not None else []

    def __iter__(self):
        return iter(self._rows)

    def single(self):
        return self._rows[0] if self._rows else None


class _RecordingSession:
    def __init__(self, driver):
        self._driver = driver

    def run(self, query, **params):
        self._driver.calls.append((" ".join(query.split()), params))
        return _Record(self._driver.rows.get(len(self._driver.calls) - 1))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _RecordingDriver:
    """记录每次 session.run 的 (归一化空白后的 Cypher, 参数)。rows 按调用序号给返回行。"""

    def __init__(self, rows=None):
        self.calls: list[tuple[str, dict]] = []
        self.rows: dict[int, dict] = rows or {}
        self.session_obj = _RecordingSession(self)

    def session(self):
        return self.session_obj

    def queries_with(self, fragment: str) -> list[tuple[str, dict]]:
        return [c for c in self.calls if fragment in c[0]]


_PERMS = {
    "author_id": "u1", "team_id": "t1", "is_public": True, "doc_status": "published",
    "security_level": "public", "read_deny_user": [],
}


def test_write_to_graph_records_origin_and_sources_in_one_statement():
    """导入写实体: 出身标记 + 来源在**同一条**语句里落盘。

    ⚠️ 为什么强调"同一条": 分成两条写, 中间失败会留下「有标记没来源」的实体 ——
      它对所有人不可见, 而且启动回填也救不了它 (回填只补**没有来源属性**的节点,
      这种节点有属性、值是空的)。
    ⚠️ ON MATCH 不许打标记: 与种子同名合并的节点走 ON MATCH, 打了标记种子就被
      按文档授权 (P0 修复自己引入的误伤)。
    """
    from app.knowledge.ingestion import ingest

    driver = _RecordingDriver()
    with patch.object(ingest, "get_neo4j_driver", return_value=driver), \
         patch.object(ingest, "_load_permission_fields", return_value=dict(_PERMS)):
        ingest._write_to_graph("doc_abc", "test.md", {
            "entities": [{"name": "Project Falcon", "label": "Product", "description": "x"}],
            "relations": [],
        })

    entity_writes = [c for c in driver.calls if "MERGE (n:Product" in c[0]]
    assert len(entity_writes) == 1, f"实体 MERGE 必须恰好一条语句, 实际 {len(entity_writes)}"
    cypher, params = entity_writes[0]

    on_create, rest = cypher.split("ON MATCH", 1)
    assert "ON CREATE SET n.description = $desc, n.ingest_created = true," in on_create
    assert "n.source_doc_ids = [$doc_id]" in on_create, "新建实体必须立刻带上来源文档"
    assert "ingest_created" not in rest.split("WITH n", 1)[0], (
        "ON MATCH 分支不许打出身标记 —— 那是与种子同名合并的节点"
    )
    assert "SET n.description = COALESCE(n.description, $desc)" in cypher, (
        "合并进已有节点时保留原描述 (既有行为, 不许被这次修复改掉)"
    )
    assert "WHERE NOT $doc_id IN coalesce(n.source_doc_ids, [])" in cypher, (
        "重复导入同一文档不许把来源写两遍"
    )
    assert params["doc_id"] == "doc_abc", "来源要记的就是这份文档"


def test_write_to_graph_new_document_is_added_to_an_existing_entity():
    """第二份文档提到同一实体 ⇒ 来源追加 (不是覆盖)。"""
    from app.knowledge.ingestion import ingest

    driver = _RecordingDriver()
    with patch.object(ingest, "get_neo4j_driver", return_value=driver), \
         patch.object(ingest, "_load_permission_fields", return_value=dict(_PERMS)):
        ingest._write_to_graph("doc_2nd", "again.md", {
            "entities": [{"name": "Project Falcon", "label": "Product", "description": "x"}],
            "relations": [],
        })
    (cypher, params), = driver.queries_with("MERGE (n:Product")
    assert "n.source_doc_ids = coalesce(n.source_doc_ids, []) + $doc_id" in cypher
    assert params["doc_id"] == "doc_2nd"


def _delete_with_recording(events, *, detach=None):
    """跑一次 delete_document, 把三步的先后记进 events。"""
    from app.knowledge.ingestion import ingest

    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    driver = MagicMock()
    sess = MagicMock()
    sess.run.side_effect = lambda *a, **k: events.append("delete-document-node")
    driver.session.return_value.__enter__.return_value = sess

    def _ensure(*args, **kwargs):
        events.append("ensure-backfilled")

    def _detach(*args, **kwargs):
        events.append("detach-entities")
        if isinstance(detach, Exception):
            raise detach
        return 3

    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_vector_store"), \
         patch.object(ingest, "get_neo4j_driver", return_value=driver), \
         patch.object(ingest, "ensure_entity_sources_backfilled", _ensure), \
         patch.object(ingest, "detach_document_from_entities", _detach), \
         patch.object(ingest, "_rebuild_bm25", MagicMock()), \
         patch.object(ingest, "delete_original_file", MagicMock()):
        return ingest.delete_document("doc_xyz"), driver


def test_delete_document_detaches_entities_before_deleting_the_document_node():
    """删除链顺序: 先确保回填 → 摘来源/清孤儿 → **最后**才删 Document 节点。

    ⭐ 为什么回填在前: 存量实体可能还没有来源属性, 摘除按属性匹配, 不回填就
      找不到它们 ⇒ 文档删了、它抽出的实体却原样留在图里, 不再受任何权限约束。
    ⚠️ 文档自己抽出的实体带着从文档内容提炼的描述 —— "删掉私密文档"恰恰是文档
      所有者收回访问权的动作, 实体留着等于没删。
    """
    events: list[str] = []
    ok, driver = _delete_with_recording(events)

    assert ok is True
    assert events.index("ensure-backfilled") < events.index("detach-entities") < (
        events.index("delete-document-node")
    ), f"删除链顺序错了: {events}"
    assert events.count("delete-document-node") == 1, "Document 节点恰好删一次"


def test_delete_document_passes_its_doc_id_and_shared_driver_to_the_detach():
    from app.knowledge.ingestion import ingest

    seen: dict = {}
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = _doc_row()
    driver = MagicMock()
    with patch.object(ingest, "_ensure_documents_table"), \
         patch.object(ingest, "_get_db", return_value=mock_conn), \
         patch.object(ingest, "get_vector_store"), \
         patch.object(ingest, "get_neo4j_driver", return_value=driver), \
         patch.object(ingest, "ensure_entity_sources_backfilled"), \
         patch.object(ingest, "detach_document_from_entities",
                      side_effect=lambda doc_id, drv=None: seen.update(doc_id=doc_id, drv=drv)), \
         patch.object(ingest, "_rebuild_bm25", MagicMock()), \
         patch.object(ingest, "delete_original_file", MagicMock()):
        ingest.delete_document("doc_xyz")

    assert seen == {"doc_id": "doc_xyz", "drv": driver}, (
        "摘除必须拿被删文档的 id, 并复用调用方已取得的驱动 (单例, AGENTS.md #3)"
    )


def test_delete_document_entity_cleanup_failure_still_deletes_the_document_node():
    """来源维护失败不许连累 Document 节点的删除 (各自降级, 各自留日志)。

    只删了 Document 没摘来源 ⇒ 那些实体指着一份已删除的文档 ⇒ 对所有人不可见:
    是收窄, 不是泄露; 反过来 (摘了来源没删 Document) 才是泄露。
    """
    events: list[str] = []
    ok, _ = _delete_with_recording(events, detach=RuntimeError("neo4j write failed"))

    assert ok is True
    assert "delete-document-node" in events, "实体维护失败后 Document 节点必须照删"


def test_backfill_takes_provenance_from_mentions_edges_and_stamps_pure_nodes():
    """回填语句: 来源取自 MENTIONS 边; 只补没有来源的; 出身判定只看属性集;
    标记与来源在**同一条**语句里 (原子)。"""
    from app.knowledge.kg import entity_provenance as ep

    driver = _RecordingDriver(rows={0: {"filled": 2, "stamped": 1}})
    assert ep.backfill_entity_source_doc_ids(driver) == (2, 1)

    (cypher, params), = driver.calls
    assert params == {}, "回填不依赖外部参数 —— 图里的边就是全部事实"
    assert "MATCH (d:Document)-[:MENTIONS]->(n)" in cypher
    assert "WHERE n.source_doc_ids IS NULL" in cypher, "已有的来源不动 (删除时收缩过的列表不许被撑开)"
    assert "NOT 'Document' IN labels(n)" in cypher
    assert "ALL(k IN keys(n) WHERE k IN ['name', 'description']) AS ingest_made" in cypher, (
        "出身判定 = 除 name/description 外没有任何属性 (导入侧有史以来只写这两个)"
    )
    assert "SET n.source_doc_ids = ids" in cypher
    assert "SET CASE WHEN ingest_made THEN n END.ingest_created = true" in cypher, (
        "只有「被文档提到 + 属性集纯净」的节点才打标记; 与种子合并的节点带着种子属性"
    )


def test_backfill_reports_zero_when_nothing_matches():
    from app.knowledge.kg import entity_provenance as ep

    assert ep.backfill_entity_source_doc_ids(_RecordingDriver()) == (0, 0)


def test_detach_strips_then_deletes_only_ingest_made_orphans():
    """摘除语句: 只碰来源里带着这份文档的节点; 摘空后按出身分流; 一条语句 (原子)。"""
    from app.knowledge.kg import entity_provenance as ep

    driver = _RecordingDriver(rows={0: {"deleted": 1}})
    assert ep.detach_document_from_entities("doc_abc", driver) == 1

    (cypher, params), = driver.calls
    assert params == {"doc_id": "doc_abc"}
    assert "WHERE $doc_id IN coalesce(n.source_doc_ids, [])" in cypher, "按属性匹配, 不依赖 MENTIONS 边"
    assert "SET n.source_doc_ids = [x IN n.source_doc_ids WHERE x <> $doc_id]" in cypher
    strip, branch = cypher.split("WHERE remaining = 0", 1)
    assert "DETACH DELETE" not in strip, "必须先摘来源, 再看谁被摘空"
    assert "CASE WHEN ingest_made THEN n.source_doc_ids ELSE null END" in branch, (
        "更早就存在的节点 (种子): 来源复位, 节点留着"
    )
    delete = branch.split("WITH n WHERE ingest_made", 1)[1]
    assert "DETACH DELETE n" in delete, "导入建出的孤儿: 连同关系一起删"
    assert "DETACH DELETE" not in branch.split("WITH n WHERE ingest_made", 1)[0], (
        "删除必须以 `WHERE ingest_made` 为前提, 否则种子节点会被误删"
    )


def test_ensure_backfill_runs_once_per_process(monkeypatch):
    """幂等: 成功过一次之后不再发查询 (图谱页每个请求都会经过它, 不能次次打库)。"""
    from app.knowledge.kg import entity_provenance as ep

    runs: list[int] = []
    monkeypatch.setattr(ep, "_backfill_state", "pending")
    monkeypatch.setattr(
        ep, "backfill_entity_source_doc_ids",
        lambda driver=None: runs.append(1) or (0, 0),
    )

    assert ep.ensure_entity_sources_backfilled() is True
    assert ep.ensure_entity_sources_backfilled() is True
    assert runs == [1], f"第二次调用不该再打库, 实际跑了 {len(runs)} 次"


def test_ensure_backfill_failure_stays_pending_retries_and_says_why(caplog):
    """失败: 状态留在 pending (下次再试), 日志必须写清后果 ——
    「回填没做成 = 存量私密实体仍可见」, 而不是一句 backfill failed。"""
    import logging

    from app.knowledge.kg import entity_provenance as ep

    attempts: list[int] = []
    state = {"fail": True}

    def _flaky(driver=None):
        attempts.append(1)
        if state["fail"]:
            raise RuntimeError("neo4j down")
        return (4, 2)

    caplog.set_level(logging.WARNING, logger="app.knowledge.kg.entity_provenance")
    with patch.object(ep, "_backfill_state", "pending"), \
         patch.object(ep, "backfill_entity_source_doc_ids", _flaky):
        assert ep.ensure_entity_sources_backfilled(attempts=3, delay=0) is False
        assert len(attempts) == 3, "在给定的重试次数内应该一直重试"
        assert ep._backfill_state == "pending"

        state["fail"] = False
        assert ep.ensure_entity_sources_backfilled() is True
        assert ep._backfill_state == "done"

    assert "仍对所有用户可见" in caplog.text, f"日志没说清回填失败的后果: {caplog.text!r}"


# ============================================================
# 权限字段变更 → 同步图谱 Document 节点 (AGENTS.md 约定 #8, 2026-12-05 评审修复 P1)
# ============================================================


def test_permission_sync_updates_the_existing_graph_node_from_sqlite_values():
    """同步语句: 只 UPDATE 已有节点; 6 个权限字段一个不少; 黑名单保持 JSON 字符串形态。"""
    from app.knowledge.ingestion import ingest

    driver = _RecordingDriver()
    perms = {"author_id": "u1", "team_id": "t1", "is_public": False, "doc_status": "draft",
             "security_level": "internal", "read_deny_user": ["u9", "u10"]}
    with patch.object(ingest, "get_neo4j_driver", return_value=driver), \
         patch.object(ingest, "_load_permission_fields", return_value=dict(perms)):
        assert ingest.sync_document_permission_stores("doc_abc") is True

    (cypher, params), = driver.calls
    assert cypher.startswith("MATCH (d:Document {doc_id: $doc_id}) SET "), (
        "必须按 doc_id 定位**已有**的 Document 节点"
    )
    assert "MERGE" not in cypher, (
        "不许 MERGE: 抽取失败的文档在图里没有节点, 凭空建一个等于给检索添一个没有分块的来源"
    )
    for field in perms:
        assert f"d.{field} = ${field}" in cypher, f"权限字段 {field} 没有同步到图谱节点"
    assert params["doc_id"] == "doc_abc"
    assert params["is_public"] is False and params["doc_status"] == "draft"
    assert params["read_deny_user"] == '["u9", "u10"]', (
        "黑名单必须与 _write_to_graph 同形态 (JSON 字符串) —— 三处存储不许漂移"
    )


def test_permission_sync_failure_is_logged_and_reported(caplog):
    """同步失败: 返回 False (由 API 层如实下发), 并记 error 说明后果。"""
    import logging

    from app.knowledge.ingestion import ingest

    driver = MagicMock()
    driver.session.side_effect = RuntimeError("neo4j down")
    with patch.object(ingest, "get_neo4j_driver", return_value=driver), \
         patch.object(ingest, "_load_permission_fields", return_value=dict(_PERMS)):
        caplog.set_level(logging.ERROR, logger="app.knowledge.ingestion.ingest")
        assert ingest.sync_document_permission_stores("doc_abc") is False

    assert "未能同步到 Neo4j" in caplog.text, f"同步失败没有留日志: {caplog.text!r}"
