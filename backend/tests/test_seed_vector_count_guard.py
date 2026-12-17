"""
================================================================
守卫: seed 向量路必须**回读校验**且结果如实参与返回值
(AGENTS §210 留的尾巴, 2026-11-06 批次 8-AH)
================================================================

事故 (2026-11-04 实测一晚): 嵌入模型未预加载时, seed 的向量路 add_documents
抛异常被 except 吞成一行 WARN, `seed_retrieval()` 照样 return True, 汇总打
"Milvus:✓" —— 而 faqs 集合实际 num_entities=0。多跳套件 5/6 失败才暴露,
真因与编排改动无关却查了一圈编排。

BM25 路早有"写完立刻回读校验"的先例(同函数下方), 向量路此前没有。

守的性质:
  1. 写入成功但**回读条数 != 写入条数** ⇒ seed_retrieval 返回 False
     (main 汇总打 Milvus:✗, 退出码 1 ⇒ start.sh 显式 warn);
  2. add_documents 抛异常 ⇒ 同样 False, 不许 WARN-continue-True;
  3. 写入=回读 ⇒ True (正常路径不误伤)。

能红证明: 把 seed_data.py 的回读块删掉/把尾部还原成 `return True` ⇒ 红
(登记于 scripts/dev/verify_e2e_catches_regressions.py)。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _stub_model_warmup(monkeypatch):
    """离线环境缺本地嵌入/重排模型：把 warmup_models 打桩成成功。

    本文件只验 seed_retrieval 的接线与顺序（向量库替身不真做嵌入），
    模型预加载失败属环境事实，不应让接线守卫假红。
    """
    import app.utils.embedding_client as _ec

    monkeypatch.setattr(
        _ec,
        "warmup_models",
        lambda: {"embed_ok": True, "rerank_ok": True, "embed_ms": 0, "rerank_ms": 0},
    )
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class _CountingStore:
    """替身: 记录 add 的条数; get_all 按 replay_count 回读(默认=写入数)。

    ⭐ 切片 5.2/5.5：端口换成 `vector_store`（pgvector）⇒ 定位键是
    **(pack_id, collection)**，且 `get_all` 返回**行式** list[dict]。
    """

    def __init__(self, *, fail_add: Exception | None = None, replay_count: int | None = None):
        self.fail_add = fail_add
        self.replay_count = replay_count
        self.stored = 0
        self.get_all_called = False

    def clear_collection(self, pack_id: str, collection: str) -> None:
        self.stored = 0

    def add_documents(self, pack_id, collection, ids, documents, metadatas=None) -> None:
        if self.fail_add is not None:
            raise self.fail_add
        self.stored = len(ids)

    def get_all(self, pack_id: str, collection: str) -> list[dict]:
        self.get_all_called = True
        n = self.stored if self.replay_count is None else self.replay_count
        return [{"id": f"row-{i}"} for i in range(n)]


def _patch(monkeypatch, tmp_path, store):
    import app.config
    import app.knowledge.retrieval.vector_store as vector_store

    monkeypatch.setattr(vector_store, "get_vector_store", lambda: store)
    # ⭐ 只改**一个字段**, 不整体替换 settings:
    #   切片 5 之后向量路还会读 settings.RERANK_ENABLED / MODEL_LOAD_BUDGET_SECONDS
    #   等 ⇒ 整体替换成 SimpleNamespace 会让那些字段凭空消失,
    #   报错发生在"读一个跟本用例无关的配置"上。
    monkeypatch.setattr(
        app.config.settings, "BM25_INDEX_PATH", str(tmp_path / "bm25_index.pkl"),
        raising=False,
    )


def test_replay_mismatch_returns_false_and_loud(tmp_path, monkeypatch, capsys):
    """写入 116 条但回读 0 条(可见性/清空竞态) ⇒ False, stderr 有显式 ERROR。"""
    from data.seed_data import seed_retrieval

    store = _CountingStore(replay_count=0)
    _patch(monkeypatch, tmp_path, store)

    ok = seed_retrieval()
    assert ok is False, "回读 != 写入 必须如实返回 False (成功日志掩盖失败的同族事故)"
    assert store.get_all_called, "必须真的回读, 不是只写不验"
    err = capsys.readouterr().err
    assert "faqs 回读" in err and "ERROR" in err, f"stderr 缺显式 ERROR: {err!r}"


def test_add_failure_returns_false_not_warn_and_true(tmp_path, monkeypatch):
    """add_documents 抛异常(嵌入模型未加载) ⇒ False, 不许 WARN 后照样 True。"""
    from data.seed_data import seed_retrieval

    store = _CountingStore(fail_add=RuntimeError("embedding model not_started"))
    _patch(monkeypatch, tmp_path, store)

    ok = seed_retrieval()
    assert ok is False, "向量路异常必须让 seed_retrieval 返回 False"


def test_matching_replay_still_returns_true(tmp_path, monkeypatch):
    """写入=回读 ⇒ True (正常路径不误伤)。"""
    from data.seed_data import seed_retrieval

    store = _CountingStore()
    _patch(monkeypatch, tmp_path, store)

    ok = seed_retrieval()
    assert ok is True, "写入=回读的正常路径不得被误判失败"
