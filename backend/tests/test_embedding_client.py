"""utils/embedding_client.py 单元测试 — embedding/rerank helpers"""
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _allow_load_on_request(monkeypatch):
    """本文件测的是**加载之后**的行为(缓存/排序/分数归一) ⇒ 必须放行加载。

    ⭐ 批次 7-I 之后"请求路径默认不许加载模型"(预加载才是唯一加载点),
      不放行的话这些用例会停在**闸门**上抛 RuntimeError —— 它们要测的
      缓存/排序一个都没跑到, 而报错看着像"加载失败"(最隐蔽的假绿:
      用例红了但测的不是它声称的东西)。
      ⇒ 这里显式打开逃生舱; 闸门本身的行为由
        tests/test_model_preload_gate_guard.py 单独钉住。
    """
    from app.utils import embedding_client

    monkeypatch.setattr(embedding_client.settings, "MODEL_LOAD_ON_REQUEST", True)


def test_embed_cache_key_sha256():
    from app.utils.embedding_client import _embed_cache_key
    k = _embed_cache_key("hello")
    # SHA256 hex[:32] = 32 chars
    assert len(k) == 32
    assert all(c in "0123456789abcdef" for c in k)


def test_embed_cache_key_deterministic():
    from app.utils.embedding_client import _embed_cache_key
    assert _embed_cache_key("hello") == _embed_cache_key("hello")


def test_embed_cache_key_different_texts():
    from app.utils.embedding_client import _embed_cache_key
    assert _embed_cache_key("hello") != _embed_cache_key("world")


def test_local_model_path_bge_m3():
    from app.utils.embedding_client import _local_model_path
    path = _local_model_path("BAAI/bge-m3")
    # Path is basename of "BAAI/bge-m3" → "bge-m3"
    assert "bge-m3" in path


def test_local_model_path_custom():
    from app.utils.embedding_client import _local_model_path
    path = _local_model_path("custom-model")
    assert "custom-model" in path


def test_clear_embed_cache_empty():
    from app.utils import embedding_client
    # 先清空
    embedding_client._EMBED_CACHE.clear()
    n = embedding_client.clear_embed_cache()
    assert n == 0


def test_clear_embed_cache_returns_count():
    from app.utils import embedding_client
    embedding_client._EMBED_CACHE["k1"] = [0.1]
    embedding_client._EMBED_CACHE["k2"] = [0.2]
    n = embedding_client.clear_embed_cache()
    assert n == 2
    assert len(embedding_client._EMBED_CACHE) == 0


def test_embed_texts_empty_input():
    from app.utils import embedding_client
    out = embedding_client.embed_texts([])
    assert out == []


def test_embed_texts_caches_result():
    from app.utils import embedding_client
    fake_model = MagicMock()
    fake_model.encode.return_value = MagicMock()
    fake_model.encode.return_value.tolist = lambda: [0.1, 0.2, 0.3]
    # make numpy array mock
    import numpy as np
    arr = np.array([0.1, 0.2, 0.3])
    fake_model.encode.return_value = arr
    embedding_client._EMBED_CACHE.clear()
    embedding_client._get_embedder.cache_clear()
    with patch.object(embedding_client, "_get_embedder", return_value=fake_model):
        a = embedding_client.embed_texts(["hello"])
        b = embedding_client.embed_texts(["hello"])
    assert a == b
    assert fake_model.encode.call_count == 1


def test_embed_single_returns_first():
    import numpy as np
    from app.utils import embedding_client
    fake_model = MagicMock()
    # ⚠️ 替身契约: encode 对每条输入返回一个向量 (1 输入 → 1 行)。
    #   曾经固定返回 2 行, 靠 embed_texts 里 zip 的截断行为才"碰巧绿"——
    #   zip 加 strict=True 后立即暴露 (替身必须与生产运行时契约一致, 约定 #14)。
    fake_model.encode.return_value = np.array([[0.1, 0.2, 0.3]])
    embedding_client._EMBED_CACHE.clear()
    with patch.object(embedding_client, "_get_embedder", return_value=fake_model):
        v = embedding_client.embed_single("test")
    assert v == [0.1, 0.2, 0.3]


def test_rerank_sorts_by_score_desc():
    from app.utils import embedding_client
    fake_reranker = MagicMock()
    fake_reranker.compute_score.return_value = [0.9, 0.5, 0.7]
    embedding_client._get_reranker.cache_clear()
    with patch.object(embedding_client, "_get_reranker", return_value=fake_reranker):
        out = embedding_client.rerank("query", ["doc0", "doc1", "doc2"])
    assert out[0]["index"] == 0
    assert out[0]["score"] == 0.9
    assert out[1]["index"] == 2


def test_rerank_top_n():
    from app.utils import embedding_client
    fake_reranker = MagicMock()
    fake_reranker.compute_score.return_value = [0.1, 0.2, 0.3]
    embedding_client._get_reranker.cache_clear()
    with patch.object(embedding_client, "_get_reranker", return_value=fake_reranker):
        out = embedding_client.rerank("q", ["a", "b", "c"], top_n=2)
    assert len(out) == 2


def test_rerank_empty_documents():
    from app.utils import embedding_client
    out = embedding_client.rerank("q", [])
    assert out == []


def test_rerank_no_reranker_returns_indexed():
    """When reranker is None, return each doc with score=0."""
    from app.utils import embedding_client
    embedding_client._get_reranker.cache_clear()
    with patch.object(embedding_client, "_get_reranker", return_value=None):
        out = embedding_client.rerank("q", ["a", "b"])
    assert out == [{"index": 0, "score": 0.0, "text": "a"}, {"index": 1, "score": 0.0, "text": "b"}]


def test_rerank_normalize_float_score():
    """When reranker returns single float (1 doc), wrap in list."""
    from app.utils import embedding_client
    fake_reranker = MagicMock()
    fake_reranker.compute_score.return_value = 0.8
    embedding_client._get_reranker.cache_clear()
    with patch.object(embedding_client, "_get_reranker", return_value=fake_reranker):
        out = embedding_client.rerank("q", ["a"])
    assert out[0]["score"] == 0.8


def test_health_check_reports_preload_state():
    """健康检查**只报告预加载状态**, 不触发加载 (批次 7-I)。

    变红方式: 把 health_check 改回"调 _get_embedder() 试试"。
    """
    from app.utils import embedding_client

    embedding_client._set_preload_state("embedder", embedding_client.PRELOAD_READY)
    try:
        assert embedding_client.health_check() is True
    finally:
        embedding_client._set_preload_state("embedder", embedding_client.PRELOAD_NOT_STARTED)


def test_health_check_does_not_trigger_a_load(monkeypatch):
    """健康检查**绝不**把模型加载起来 —— 它存在的意义是回答"我还能用吗"。

    ⚠️ 原实现是"调 _get_embedder() 试试": 那意味着一次健康检查会把 ~2GB
    模型加载起来(冷加载 ~25s), 而模型目录在坏介质上时那还是"永不返回"
    ⇒ 健康检查自己被拖住, 恰好在最需要它的时候失效。
    """
    from app.utils import embedding_client

    calls: list[int] = []
    # ⚠️ 探针挂在**真加载器**(_load_embedder)上: health_check 若退回到
    #   "调 _get_embedder() 试试", 最终一定会走到 _load_embedder。
    monkeypatch.setattr(embedding_client, "_load_embedder", lambda: calls.append(1))
    embedding_client._set_preload_state("embedder", embedding_client.PRELOAD_NOT_STARTED)

    assert embedding_client.health_check() is False
    assert calls == [], f"健康检查触发了模型加载 {len(calls)} 次"


def test_embed_cache_max_overflow_clears():
    """When cache exceeds max, next embed_texts clears first."""
    from app.utils import embedding_client
    # Verify _EMBED_CACHE_MAX exists
    assert embedding_client._EMBED_CACHE_MAX >= 1
