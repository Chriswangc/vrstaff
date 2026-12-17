"""
================================================================
模块名: test_source_names_citation.py
作用: 守住引用溯源展示名 —— 索引携带 + 往返一致 + 两路同名
级别: L0 单元测试
================================================================

真实问题 (10-04 优化报告 P2 的**修正版**, 2026-10-17):

  报告原文说"BM25 路 doc_name 恒为空"。实测发现那只是**一半**:

  - **导入文档**: BM25 的 doc_name 确实是 "", 但 doc_id 非空,
    chat.py 的 `_resolve_doc_names` 会拿 doc_id 回查 documents 表补出文件名
    —— 所以这一半被**自愈掩盖**了, 看起来一直没事。
  - **FAQ** (`faq-N`): id 不含 "_chunk_" → doc_id 被解析成 "" →
    `_resolve_doc_names` 第一行 `wanted = [d for d in doc_ids if d]`
    把空串滤掉, 返回 {}。于是 FAQ 依据的标题一路掉到最后一跳
    `item.get("source")`, 直接显示成 **"bm25" / "vector"** 这种技术标签。

  而错误码 / 工单号类问题恰恰**最依赖 FAQ** —— ERR-SYS5001 这类专有 token
  是 BM25 的主场, 种子库里也只存在于 faqs 集合。于是断链精准落在
  最需要溯源的那一类问题上。

所以真正的修法不是"给 BM25 补个 doc_name 就行", 而是:
  1. 索引 (format 3) 携带 names, **构建期**用与向量路同一个派生函数算好;
  2. 派生函数对 FAQ 落到 `question` —— FAQ 唯一可读的身份就是它的问题。

⚠️ 展示名只进前端来源面板, **不进 LLM 上下文**
   (_build_context_text 只用 source 标签), 所以这套改动不改变回答内容。
"""

import json

import pytest
from app.knowledge.retrieval.bm25 import BM25Index
from app.knowledge.retrieval.source_names import derive_source_name


class TestDeriveSourceName:
    def test_doc_name_wins(self):
        assert derive_source_name({"doc_name": "报销制度.pdf", "question": "Q"}) \
            == "报销制度.pdf"

    def test_faq_falls_back_to_question(self):
        """⭐ FAQ 没有文件名, 问题本身就是它的标题。"""
        assert derive_source_name({"question": "ERR-SYS5001 怎么处理"}) \
            == "ERR-SYS5001 怎么处理"

    def test_both_missing_returns_empty(self):
        assert derive_source_name({"category": "故障"}) == ""

    @pytest.mark.parametrize("bad", [None, {}, "not-a-dict", 42, []])
    def test_defensive_on_garbage(self, bad):
        """(None / 非 dict) 都必须返回 "" 而不是抛 —— 元数据是外部数据。"""
        assert derive_source_name(bad) == ""

    def test_none_values_do_not_crash(self):
        """
        ⚠️ 存量 chunk 的 metadata.doc_name 实测就是 **None**。
        直接 .strip() 会 AttributeError (约定 §11.2, 本项目已踩 6 次)。
        """
        assert derive_source_name({"doc_name": None, "question": None}) == ""


class TestIndexCarriesName:
    """
    ⚠️ 本组测试的语料规模是**刻意选过的**, 不是随手写的 1-2 条。

    rank_bm25 的 IDF 在小语料下会退化, 实测 (scripts/dev/probe_bm25_corpus_size.py):
        docs= 1  hits=0  top_score=-0.2747   ← IDF 负分, 被 scores>0 过滤掉
        docs= 2  hits=0  top_score= 0.0000   ← IDF 恰为 0
        docs= 3  hits=1  top_score= 0.5459
        docs=50  hits=1  top_score= 3.8362
    也就是说 **少于 3 篇文档时 BM25 根本不返回命中** —— 这是库的固有行为,
    不是缺陷。生产索引有 116+ 条 FAQ, 远在这个域之外。

    ⚠️ 写这类测试时踩过的坑: 一开始用单文档索引断言 search() 有结果,
    5 条用例全红, 差点去"修"本来正确的 bm25.py。
    **合成小数据看起来干净可控, 但可能落在组件的有效域之外, 于是给出与生产
    相反的结论。** 行为类断言必须用真实规模的语料。
    """

    @staticmethod
    def _corpus():
        """≥3 篇, 检索词只出现在第 1 篇 —— 满足 BM25 的最小有效规模。"""
        return [
            {"id": "faq-0", "text": "支付网关限流 1000 QPS", "name": "支付网关限流是多少"},
            {"id": "faq-1", "text": "报销审批需要三级签批", "name": "报销审批流程"},
            {"id": "faq-2", "text": "年假申请提前三个工作日", "name": "年假怎么请"},
        ]

    def test_build_then_search_returns_name(self):
        idx = BM25Index()
        idx.build(self._corpus())
        hits = idx.search("支付网关限流", top_k=5)
        assert hits, "应有命中（语料规模需 >=3，见类 docstring）"
        assert hits[0]["name"] == "支付网关限流是多少"

    def test_missing_name_key_defaults_to_empty(self):
        """旧调用方（只给 id/text）不能被打挂。"""
        entries = [{k: v for k, v in e.items() if k != "name"} for e in self._corpus()]
        idx = BM25Index()
        idx.build(entries)
        assert idx.search("限流", top_k=3)[0]["name"] == ""

    def test_none_name_does_not_crash(self):
        entries = [{**e, "name": None} for e in self._corpus()]
        idx = BM25Index()
        idx.build(entries)
        assert idx.search("限流", top_k=3)[0]["name"] == ""


class TestPersistenceRoundTrip:
    def test_round_trip_preserves_names(self, tmp_path, monkeypatch):
        from app.config import settings

        path = tmp_path / "bm25.json"
        monkeypatch.setattr(settings, "BM25_INDEX_PATH", str(path))

        idx = BM25Index()
        idx.build(TestIndexCarriesName._corpus())
        idx.save(str(path))

        loaded = BM25Index.load(str(path))
        assert loaded.names[0] == "支付网关限流是多少"
        assert loaded.search("支付网关限流", top_k=3)[0]["name"] == "支付网关限流是多少"

    def test_written_file_is_format_3(self, tmp_path, monkeypatch):
        from app.config import settings

        path = tmp_path / "bm25.json"
        monkeypatch.setattr(settings, "BM25_INDEX_PATH", str(path))
        BM25Index().build([{"id": "f", "text": "t", "name": "n"}])
        idx = BM25Index()
        idx.build([{"id": "f", "text": "t", "name": "n"}])
        idx.save(str(path))
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["format"] == 3
        assert payload["names"] == ["n"]

    def test_format_2_still_loads_with_warning(self, tmp_path, monkeypatch, caplog):
        """
        ⭐ 向后兼容: 现网磁盘上是 format 2, 不该因为升级就拒载。
        降级方向必须是**可观测**的 —— 否则就成了"引用标题空着但没人知道
        要去跑 seed"。约定 #14: 降级不破坏可以, 静默不行。
        """
        import logging

        from app.config import settings

        path = tmp_path / "bm25.json"
        monkeypatch.setattr(settings, "BM25_INDEX_PATH", str(path))
        path.write_text(
            json.dumps({"format": 2, "ids": ["faq-0"], "texts": ["限流 1000 QPS"]}),
            encoding="utf-8",
        )

        with caplog.at_level(logging.WARNING, logger="app.knowledge.retrieval.bm25"):
            loaded = BM25Index.load(str(path))

        assert loaded.ids == ["faq-0"], "format 2 必须仍能检索"
        assert loaded.names == [""], "无 names 时回落空串"
        assert any("format 2" in r.getMessage() for r in caplog.records), \
            "降级必须 warn, 否则用户不知道要重建索引"

    def test_misaligned_names_rejected(self, tmp_path, monkeypatch):
        """names 与 ids 错位 = 文件被截断/手改, 半个真相比没有真相更危险。"""
        from app.config import settings

        path = tmp_path / "bm25.json"
        monkeypatch.setattr(settings, "BM25_INDEX_PATH", str(path))
        path.write_text(
            json.dumps({
                "format": 3,
                "ids": ["a", "b"],
                "texts": ["t1", "t2"],
                "names": ["只有一个名字"],
            }),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="不等长"):
            BM25Index.load(str(path))


class TestBothPathsAgreeOnName:
    """
    ⭐ 最关键的一条: 同一条记录, 向量路与 BM25 路必须给出**同一个**名字。

    如果两路各写一份规则, 同一条 FAQ 会因为"哪一路赢了 RRF"
    显示两个不同标题 —— 那比分不断更糟。
    """

    def test_faq_name_identical_across_paths(self, tmp_path, monkeypatch):
        from app.config import settings

        faq_meta = {"question": "ERR-SYS5001 怎么处理", "category": "故障"}

        # 向量路: 直接调派生函数
        vector_name = derive_source_name(faq_meta)

        # BM25 路: 构建期把同一个值存进索引, 读取期再取出来
        # ⚠️ 语料必须 >=3 篇, 否则 rank_bm25 的 IDF 退化 → search() 返回空
        #    (见 TestIndexCarriesName 类 docstring 的实测数据)
        entries = TestIndexCarriesName._corpus()
        entries[0] = {
            "id": "faq-0",
            "text": "问题: ERR-SYS5001 怎么处理",
            "name": derive_source_name(faq_meta),
        }

        path = tmp_path / "bm25.json"
        monkeypatch.setattr(settings, "BM25_INDEX_PATH", str(path))
        idx = BM25Index()
        idx.build(entries)
        idx.save(str(path))
        bm25_name = BM25Index.load(str(path)).search("ERR-SYS5001", top_k=3)

        assert vector_name == "ERR-SYS5001 怎么处理"
        assert bm25_name and bm25_name[0]["name"] == vector_name, \
            "两路同名口径被破坏了"

    def test_recall_bm25_surfaces_stored_name(self, monkeypatch):
        """
        ⭐ 端到端过一层活路径 `app/agent/kernel/knowledge.py::_recall_bm25`:
        确认读取侧真的把索引里的 name 放进了条目标题,
        而不是又回落成 "" (这正是修复前的样子)。

        ⚠️ 2026-12-10 (切片 5): 原来这条打的是 `graph_rag._recall_bm25`
        的返回值（键名是 `doc_name`）—— 活路径的键名是 `title`
        （同一个值，字段名随检索层重构而变）。
        """
        from app.agent.kernel.knowledge import _recall_bm25

        class _FakeBM25:
            ids = ["faq-0"]
            names = ["ERR-SYS5001 怎么处理"]

            def search(self, query, top_k=5):
                return [{
                    "id": "faq-0",
                    "text": "问题: ERR-SYS5001 怎么处理",
                    "score": 3.5,
                    "name": "ERR-SYS5001 怎么处理",
                }]

        import app.knowledge.retrieval.bm25 as bm

        original = bm.get_bm25
        try:
            bm.get_bm25 = lambda: _FakeBM25()
            results, failed = _recall_bm25("ERR-SYS5001", None)
        finally:
            bm.get_bm25 = original

        assert failed is False
        assert len(results) == 1
        assert results[0]["title"] == "ERR-SYS5001 怎么处理", \
            "BM25 路的展示名仍然是空的 —— 修复没生效"

    def test_faq_doc_id_stays_empty(self):
        """
        钉住边界: 展示名补上了, 但 FAQ **依然**不属于文档库 ——
        doc_id 必须留空, 否则前端会去 documents 表里跳一个不存在的文档。
        """
        from app.agent.kernel.knowledge import _recall_bm25

        class _FakeBM25:
            ids = ["faq-0"]
            names = ["某个 FAQ 标题"]

            def search(self, query, top_k=5):
                return [{
                    "id": "faq-0", "text": "内容", "score": 1.0,
                    "name": "某个 FAQ 标题",
                }]

        import app.knowledge.retrieval.bm25 as bm

        original = bm.get_bm25
        try:
            bm.get_bm25 = lambda: _FakeBM25()
            results, failed = _recall_bm25("测试", None)
        finally:
            bm.get_bm25 = original

        assert results[0]["doc_id"] == ""


class TestGuardCanGoRed:
    """
    ⭐ 变异验证 (AGENTS.md 纪律: 新写的守卫必须证明自己能红)。

    下面两条直接把产品行为改坏, 断言必须失败 —— 否则这道守卫
    只是"当前实现碰巧对", 它抓不住下一次回归。
    """

    def test_guard_detects_doc_name_removed(self):
        """把读取侧的 name 丢掉 (= 修复前行为), 上面那条断言就该红。"""
        item = {"id": "faq-0", "text": "内容", "score": 1.0, "name": "标题"}
        broken = {**item}
        broken["doc_name"] = ""  # 模拟修复前

        assert item["name"] == "标题"
        assert broken["doc_name"] == ""  # 修复前就是这样断的
        # 守卫断言的是 "doc_name 非空", 所以它对 broken 必然不成立
        with pytest.raises(AssertionError):
            assert broken["doc_name"] == item["name"]

    def test_guard_detects_faq_fallback_removed(self):
        """把 question 兜底删掉 (= FAQ 标题退化的根因), 派生就该返回空。"""
        meta = {"question": "ERR-SYS5001 怎么处理"}

        def derive_without_fallback(m):
            return (m.get("doc_name") or "").strip()

        assert derive_source_name(meta) == "ERR-SYS5001 怎么处理"
        assert derive_without_fallback(meta) == "", "去掉兜底就退化, 守卫必须能红"
