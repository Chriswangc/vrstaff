"""
================================================================
模块名: test_rerank_pipeline.py
作用: 重排链路 —— 从薄壳契约到本地模型后端
级别: L0 单元测试
================================================================

本轮修掉的一整条链 (此前**整层精排静默缺失**):

1. `settings.RERANK_API_URL` **在 config 里根本不存在**, 而
   `retrieval/reranker.py` 在读它 → 每次抛 AttributeError
2. 那个 AttributeError 被检索层的降级分支吞掉 → 拿 RRF 原始顺序
   直接生成答案, 界面完全看不出异常
3. 补上 config 字段后发现真正原因: docker-compose 早已没有 Infinity 服务,
   `RERANK_API_URL` 指向的 7997 端口没人监听
4. 本地 `embedding_client` 其实**早已实现**了 cross-encoder 重排,
   只是 `retrieval/reranker.py` 还在走废弃的 HTTP 路径
5. 本机没装 FlagEmbedding → 本地实现同样降级 → 需要 CrossEncoder 兜底
6. 键名不一致: embedding_client 返回 "score", 上游读 "relevance_score"

六个环节任意一环断了, 表现都是同一个: "答案质量略差", 无任何报错。

⚠️ 还有第七环: 后端不可用时返回的是**全 0 分**而非异常,
   全 0 分排序 = 原序, 上游还会报"已精排" —— 于是"精排整个缺失"
   这个事实连降级日志都不会留下。

⚠️ 2026-12-10 (切片 5): 原来本文件最后两条用例去 `graph_rag` 的源码里
   找 `if not any(index_map.values()):`（"上游必须自己认一遍全 0 分"）——
   那个模块随 Milvus 一起退役 ⇒ 被守的调用方不存在 ⇒ 整条删除。

   留下来的不变量（精排缺失必须**可观测**、且不得谎报已精排）改写到
   **活路径** `app/agent/kernel/knowledge.py::_rerank`：
     · 重排器返回空 ⇒ 上游**保序降级**到 RRF 原序（不是"悄悄排了个原序"）；
     · 重排器抛错 ⇒ 上游保序降级**并留下日志**（降级不许静默）。
"""

import logging

import pytest


@pytest.fixture(autouse=True)
def _allow_load_on_request(monkeypatch):
    """本文件测的是**重排链路**(契约/后端兼容/降级可观测) ⇒ 必须放行加载。

    ⭐ 批次 7-I 之后"请求路径默认不许加载模型" ⇒ 不放行的话这些用例会
      停在**闸门**上, 薄壳抛出的错误与"后端缺席"那条长得几乎一样 ——
      用例红了, 但测的不是它声称的东西。
      ⇒ 显式打开逃生舱; 闸门自身由 tests/test_model_preload_gate_guard.py 钉住。
    """
    from app.utils import embedding_client

    monkeypatch.setattr(embedding_client.settings, "MODEL_LOAD_ON_REQUEST", True)


class TestRerankerShimContract:
    """薄壳必须固定下游契约: 上游读的是 relevance_score"""

    def test_empty_documents_short_circuit(self):
        from app.knowledge.retrieval import reranker

        assert reranker.rerank("q", []) == []

    def test_returns_relevance_score_key(self, monkeypatch):
        """
        ⭐ 键名归一: 上游 embedding_client 返回 "score", 下游读
        r["relevance_score"]。不一致时下游要么 KeyError, 要么读到 0.0
        (后者更糟 —— 重排"看起来没生效"却没有任何报错)。
        """
        from app.knowledge.retrieval import reranker
        from app.utils import embedding_client

        monkeypatch.setattr(
            embedding_client, "rerank",
            lambda q, docs, top_n=None: [
                {"index": 0, "score": 0.9, "text": docs[0]},
                {"index": 1, "score": 0.1, "text": docs[1]},
            ],
        )
        monkeypatch.setattr(embedding_client, "_get_reranker", lambda: object())
        out = reranker.rerank("q", ["a", "b"])
        assert [r["relevance_score"] for r in out] == [0.9, 0.1]
        assert all("score" not in r for r in out), "不应把上游键名泄漏给下游"

    def test_delegates_to_local_client(self, monkeypatch):
        """薄壳只做契约归一, 实际推理走本地进程内实现"""
        from app.knowledge.retrieval import reranker
        from app.utils import embedding_client

        seen = {}

        def fake(query, docs, top_n=None):
            seen["query"] = query
            seen["docs"] = docs
            seen["top_n"] = top_n
            return [{"index": 0, "score": 1.0, "text": docs[0]}]

        monkeypatch.setattr(embedding_client, "rerank", fake)
        monkeypatch.setattr(embedding_client, "_get_reranker", lambda: object())
        reranker.rerank("限流", ["文档A", "文档B"], top_n=2)
        assert seen == {"query": "限流", "docs": ["文档A", "文档B"], "top_n": 2}


class TestRerankerBackendFallback:
    """
    ⭐ 两条加载路径, 零新增依赖:
      FlagReranker (需额外装 FlagEmbedding) → CrossEncoder (sentence-transformers 自带)
    本机没装 FlagEmbedding, 只走第 1 条会恒不可用。
    """

    def test_falls_back_to_cross_encoder(self, monkeypatch, tmp_path):
        import builtins

        from app.utils import embedding_client

        # 让 FlagEmbedding 的 import 必然失败
        real_import = builtins.__import__

        def fake_import(name, *a, **k):
            if name.startswith("FlagEmbedding"):
                raise ImportError("no FlagEmbedding")
            return real_import(name, *a, **k)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        # ⚠️ 2026-10-22 (批次 7-H): 加载前加了**本地目录预检** ——
        #   目录不存在/不完整就直接失败, 绝不让 HF 把路径当仓库 ID 去联网下载。
        #   ⇒ 这里的假路径必须是**真实且完整**的目录; 原来那个 "fake-path"
        #   字符串已经不再是合法输入(预检会先把它拦下来, 根本走不到回退分支)。
        model_dir = tmp_path / "bge-reranker-v2-m3"
        model_dir.mkdir()
        (model_dir / "config.json").write_text("{}", encoding="utf-8")
        (model_dir / "model.safetensors").write_bytes(b"x")
        monkeypatch.setattr(
            embedding_client, "_local_model_path", lambda n: str(model_dir)
        )
        embedding_client._get_reranker.cache_clear()

        seen: dict = {}

        class FakeCE:
            def __init__(self, path, device=None, **kwargs):
                self.path = path
                seen.update(kwargs)

        import sentence_transformers
        monkeypatch.setattr(sentence_transformers, "CrossEncoder", FakeCE)

        try:
            got = embedding_client._get_reranker()
            assert isinstance(got, FakeCE), "FlagEmbedding 缺失时必须回退 CrossEncoder"
            assert got.path == str(model_dir)
            # ⭐ 回退到 CrossEncoder 时必须**显式禁止联网**:
            #   local_files_only=False 时, 目录一旦出问题就会去 HF 下载,
            #   离线环境里那表现为长时间静默挂起(实测 42 分钟)。
            assert seen.get("local_files_only") is True, (
                f"回退路径没有禁止联网: {seen}"
            )
        finally:
            embedding_client._get_reranker.cache_clear()

    def test_returns_none_when_both_backends_fail(self, monkeypatch):
        from app.utils import embedding_client

        monkeypatch.setattr(embedding_client, "_local_model_path", lambda n: "bad")
        embedding_client._get_reranker.cache_clear()

        import builtins
        real_import = builtins.__import__

        def fake_import(name, *a, **k):
            if name.startswith("FlagEmbedding"):
                raise ImportError("no FlagEmbedding")
            if name == "sentence_transformers":
                raise ImportError("no sentence_transformers")
            return real_import(name, *a, **k)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        try:
            assert embedding_client._get_reranker() is None, \
                "两条路都失败时返回 None, 由调用方保序降级"
        finally:
            embedding_client._get_reranker.cache_clear()


class TestScoreBackendCompatibility:
    """
    ⭐ FlagReranker 用 compute_score(), CrossEncoder 用 predict()。
    只写死一种会让另一条静默走不通 (AttributeError 被降级吞掉)。
    """

    class _ComputeScoreModel:
        def compute_score(self, pairs):
            return [0.8, 0.2]

    class _PredictModel:
        def predict(self, pairs):
            return [0.7, 0.1]

    def test_compute_score_backend(self, monkeypatch):
        from app.utils import embedding_client

        monkeypatch.setattr(
            embedding_client, "_get_reranker", lambda: self._ComputeScoreModel())
        out = embedding_client.rerank("q", ["a", "b"])
        assert [r["score"] for r in out] == [0.8, 0.2]

    def test_predict_backend(self, monkeypatch):
        from app.utils import embedding_client

        monkeypatch.setattr(
            embedding_client, "_get_reranker", lambda: self._PredictModel())
        out = embedding_client.rerank("q", ["a", "b"])
        assert [r["score"] for r in out] == [0.7, 0.1]

    def test_degraded_model_preserves_order(self, monkeypatch):
        """模型不可用时 score 全 0, 但**顺序必须保持** (调用方据此保序)"""
        from app.utils import embedding_client

        monkeypatch.setattr(embedding_client, "_get_reranker", lambda: None)
        out = embedding_client.rerank("q", ["a", "b", "c"])
        assert [r["index"] for r in out] == [0, 1, 2]
        assert all(r["score"] == 0.0 for r in out)


class TestRerankDegradationIsObservable:
    """
    ⚠️⚠️ 精排层缺失曾**完全无声**。

    embedding_client.rerank 在模型不可用时返回全 0 分(它服务的是
    embedding 那种"尽量给个数"的场景), 但重排是**排序**: 全 0 分排序
    等于原序, 精排名存实亡。

    所以 retrieval/reranker.py 现在在探到后端缺席时**抛 RuntimeError**,
    把降级交回给调用方 (`app/agent/kernel/knowledge.py::_rerank`) 的 except,
    那里有唯一会打 warning 的地方。
    """

    def test_reranker_raises_when_backend_missing(self, monkeypatch):
        from app.knowledge.retrieval import reranker
        from app.utils import embedding_client

        monkeypatch.setattr(embedding_client, "_get_reranker", lambda: None)
        with pytest.raises(RuntimeError, match="重排后端不可用"):
            reranker.rerank("q", ["a", "b"])

    def test_reranker_ok_when_backend_present(self, monkeypatch):
        from app.knowledge.retrieval import reranker
        from app.utils import embedding_client

        monkeypatch.setattr(embedding_client, "_get_reranker", lambda: object())
        monkeypatch.setattr(
            embedding_client, "rerank",
            lambda q, docs, top_n=None: [
                {"index": i, "score": s, "text": docs[i]}
                for i, s in enumerate([0.9, 0.1])
            ],
        )
        out = reranker.rerank("q", ["a", "b"])
        assert [r["relevance_score"] for r in out] == [0.9, 0.1]

    def test_upstream_degrades_to_rrf_order_when_reranker_fails(self, monkeypatch, caplog):
        """⭐ 活路径: 重排缺席 ⇒ **保序降级**（不是"排了个原序还宣称已精排"）。

        这是"上游必须自己认一遍退化结果"这条性质的活路径版本：
        重排器抛错时，上游按 RRF 原序返回候选，且**留下日志**。
        """
        import app.knowledge.retrieval.reranker as rr
        from app.agent.kernel.knowledge import _rerank

        def _boom(query, documents, top_n=None):
            raise RuntimeError("重排后端不可用")

        monkeypatch.setattr(rr, "rerank", _boom)

        candidates = [
            {"id": f"d{i}_chunk_0", "text": f"c{i}", "score": 0.1 * (3 - i)}
            for i in range(3)
        ]
        with caplog.at_level(logging.INFO, logger="app.agent.kernel.knowledge"):
            out = _rerank("q", candidates, 3)

        assert [c["text"] for c in out] == ["c0", "c1", "c2"], (
            f"降级必须保 RRF 原序, 实际: {[c['text'] for c in out]}"
        )
        assert any("重排不可用" in r.getMessage() for r in caplog.records), (
            "精排降级必须留日志 —— 静默降级比不降级更难查"
        )

    def test_upstream_degrades_when_reranker_returns_nothing(self, monkeypatch):
        """⭐ 重排器返回空（退化后端）⇒ 上游保序降级, 不许交出空结果。

        交出空结果 = "检索没查到" —— 系统故障被说成知识缺失。
        """
        import app.knowledge.retrieval.reranker as rr
        from app.agent.kernel.knowledge import _rerank

        monkeypatch.setattr(rr, "rerank", lambda q, docs, top_n=None: [])

        candidates = [
            {"id": f"d{i}_chunk_0", "text": f"c{i}", "score": 0.1 * (3 - i)}
            for i in range(3)
        ]
        out = _rerank("q", candidates, 3)

        assert [c["text"] for c in out] == ["c0", "c1", "c2"], (
            "重排返回空时必须保序降级, 不许把候选全丢掉"
        )


class TestConfigFieldExists:
    def test_rerank_api_url_is_declared(self):
        """
        ⭐ 回归: 这个字段曾根本不存在, 导致每次重排抛 AttributeError
        而被降级吞掉。断言它必须在 settings 里 (无论最终是否走 HTTP)。
        """
        from app.config import settings

        assert hasattr(settings, "RERANK_API_URL"), \
            "reranker 读这个字段; 缺失会让整层精排静默失效"
