"""
================================================================
测试: 设备运维包知识资产导入回归（S3）
================================================================
覆盖:
  · `packs/equipment_ops/knowledge/` ≥ 6 篇工业文档（手册/规程/制度/案例）；
  · **BM25 always**：无向量库也能把包文档建成本包词法索引（可检索、按包前缀）；
  · 指纹幂等：第二次导入跳过；
  · 向量路（视环境）：降级可见（failed + errors），但**不影响** BM25；
    注入假向量库时按 `(pack_id, collection)` 写入（ids 带包前缀）；
  · 图谱种子（视环境）：用假驱动在无 Neo4j 下证明关系/节点按包写入。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"


def _pack():
    from app.packs.loader import assert_valid_pack, load_pack

    return assert_valid_pack(load_pack(PACK_DIR))


def test_equipment_ops_ships_at_least_six_knowledge_docs() -> None:
    docs = sorted((PACK_DIR / "knowledge").glob("*.md"))
    assert len(docs) >= 6, [p.name for p in docs]
    names = " ".join(p.name for p in docs)
    for expected in ("EQ-SOP-001", "EQ-SOP-002", "EQ-MAN-003", "EQ-MAN-004", "EQ-SAFE-005", "EQ-CASE-006"):
        assert expected in names, f"缺少工业知识文档 {expected}"


def test_bm25_stage_always_works_and_is_searchable(tmp_path, monkeypatch) -> None:
    from app.agent.kernel import importer
    from app.knowledge.retrieval import vector_store as vector_mod
    from app.knowledge.retrieval.bm25 import BM25Index
    from app.packs.storage import bm25_index_path

    pack = _pack()
    monkeypatch.setattr(
        vector_mod,
        "get_vector_store",
        lambda: (_ for _ in ()).throw(RuntimeError("no vector store")),
    )
    root = str(tmp_path / "data")
    report = importer.import_pack_documents(pack, data_root=root, stages=("bm25",))
    assert report.stages.get("bm25") == "imported", report.summary()
    assert report.doc_count >= 6
    assert report.chunk_count > 0

    again = importer.import_pack_documents(pack, data_root=root, stages=("bm25",))
    assert again.stages.get("bm25") == "skipped", again.summary()
    assert again.skipped_reason == "指纹未变"

    index = BM25Index.load(str(bm25_index_path(root, pack.id)))
    assert index.ids, "BM25 索引为空"
    assert all(i.startswith(f"pkg_{pack.id}_") for i in index.ids), index.ids[:3]
    hits = index.search("温度超过 180℃ 必须停机检修", top_k=5)
    assert hits, "BM25 检索不到温度停机规程"
    joined = " ".join(str(h.get("text") or "") for h in hits)
    assert "180" in joined or "停机检修" in joined


def test_vector_stage_failure_is_visible_but_does_not_break_bm25(tmp_path, monkeypatch) -> None:
    from app.agent.kernel import importer
    from app.knowledge.retrieval import vector_store as vector_mod

    pack = _pack()
    monkeypatch.setattr(
        vector_mod,
        "get_vector_store",
        lambda: (_ for _ in ()).throw(RuntimeError("pgvector down")),
    )
    report = importer.import_pack_documents(
        pack, data_root=str(tmp_path / "data"), stages=("bm25", "vectors")
    )
    assert report.stages.get("bm25") == "imported", report.summary()
    assert report.stages.get("vectors") == "failed", "向量路不可用必须显式标 failed"
    assert any("向量库不可用" in e for e in report.errors), report.errors


def test_vector_stage_writes_pack_scoped_entries_with_fake_store(tmp_path, monkeypatch) -> None:
    from app.agent.kernel import importer
    from app.knowledge.retrieval import vector_store as vector_mod

    class _FakeStore:
        def __init__(self) -> None:
            self.cleared: list[tuple[str, str]] = []
            self.added: list[dict] = []

        def clear_collection(self, pack_id: str, collection: str) -> None:
            self.cleared.append((pack_id, collection))

        def add_documents(self, **kwargs) -> None:
            self.added.append(kwargs)

    store = _FakeStore()
    monkeypatch.setattr(vector_mod, "get_vector_store", lambda: store)

    pack = _pack()
    report = importer.import_pack_documents(
        pack, data_root=str(tmp_path / "data"), stages=("vectors",)
    )
    assert report.stages.get("vectors") == "imported", report.summary()
    assert store.cleared, "写向量前必须先清空本包 collection"
    assert all(pid == pack.id for pid, _ in store.cleared)
    assert store.added, "没有写入任何向量条目"
    payload = store.added[0]
    assert payload["pack_id"] == pack.id
    ids = payload["ids"]
    assert len(ids) >= 6 and len(ids) == len(payload["documents"])
    assert all(i.startswith(f"pkg_{pack.id}_") for i in ids)
    assert all(meta.get("pack_id") == pack.id for meta in payload["metadatas"])


class _FakeResult:
    def __init__(self, row: dict):
        self._row = row

    def single(self):
        return self._row


class _FakeSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def run(self, cypher: str, **params):
        self.calls.append((cypher, params))
        if "RETURN count(n)" in cypher:
            return _FakeResult({"c": 0})
        return _FakeResult({})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeDriver:
    def __init__(self, session: _FakeSession) -> None:
        self._session = session

    def session(self):
        return self._session


def test_graph_seed_imports_all_shipped_nodes_and_relations() -> None:
    from app.knowledge.kg.pack_importer import import_pack_graph

    pack = _pack()
    session = _FakeSession()
    report = import_pack_graph(pack, driver=_FakeDriver(session))
    assert report.imported is True, report.summary()
    assert report.skipped_relations == [], f"出厂种子有关系被跳过: {report.skipped_relations}"
    assert report.skipped_nodes == [], f"出厂种子有节点被跳过: {report.skipped_nodes}"
    rel_writes = [c for c in session.calls if "MERGE (a)-[" in c[0]]
    node_writes = [c for c in session.calls if c[0].startswith("MERGE (n:")]
    assert len(node_writes) > 0 and len(rel_writes) > 0
    assert all(params.get("pack_id") == pack.id for _, params in node_writes)
    assert all(params.get("pack_id") == pack.id for _, params in rel_writes)
