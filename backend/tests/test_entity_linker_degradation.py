"""
================================================================
模块名: test_entity_linker_degradation.py
作用: 实体链接的降级路径可观测性 + ⭐ "不再有向量那一步"的契约
级别: L0 单元测试
对应 SPEC: AGENTS.md #14 静默降级纪律的另一半
================================================================

纪律原文: "部分失败静默降级,整体不抛"。
本模块守的是这句话的**另一半**: 静默降级可以, 但不能**无声**降级。

曾经的真实问题: `link_entity` 把 ChromaDB 异常、Neo4j 不可达、阈值未达
三次失败全压成 `linked=False`。下游无法区分:
  - "图谱挂了,检索已退化成纯向量" —— 故障, 检索质量下降
  - "这个词确实没建过实体"        —— 正常未命中, 一切正常
生产环境 Neo4j 掉了, 图谱链路静默失效, 没有任何记录 (本机实测每次调用
还要重试 24~30s, 慢到不像话也被咽掉了)。

⭐ 2026-10-20: 实体链接**删掉了向量那一步**。
  原因: Milvus 的 `entities` 集合**从来没有写入方** —— 全仓 add_documents()
  只写 faqs / documents / diagnostic_memory。那一步恒"无命中", 实体链接一直
  走的是 Neo4j 模糊搜索, 而注释与文档宣称的那条向量路径从未生效。
  于是本文件里"向量库挂了要降级并告警"的两条用例失去被测对象, 换成了
  **"根本不再碰向量库"** 的契约守卫 —— 防止有人把它加回来(加回来就又
  是一次恒无命中的查询 + 一个空集合的写副作用)。
"""

import inspect
import logging

import pytest
from app.retrieval import entity_linker as el


@pytest.fixture
def neo4j_down(monkeypatch):
    """模拟 Neo4j 不可达 —— 这是最需要被看见的降级"""
    def _boom(*args, **kwargs):
        raise RuntimeError("neo4j unreachable")

    monkeypatch.setattr(el, "get_neo4j_driver", lambda: object())
    monkeypatch.setattr(el, "search_entities", _boom)


class TestNoVectorStepAnymore:
    """
    ⭐ 契约: 实体链接**只有** Neo4j 一条路径。

    这不是"实现细节"的断言, 是**行为契约**:
      - 曾经那步会在 `entities` 集合上做向量检索, 而那个集合恒空;
      - 更糟的是它带**写副作用** —— ChromaStore._get_or_create_collection
        会把那个空集合真的建出来(建 HNSW 索引 + load)。于是"集合存在却
        永远为空", 排障时极易被误读成"数据丢了"。
    """

    def test_module_does_not_reference_the_vector_store(self):
        """
        源码级守卫: entity_linker 不得再引用向量库。

        为什么用源码断言而不是行为断言: 行为上"不碰向量库"和"碰了但没报错"
        很难区分 —— 替身可以让任何实现都通过。源码断言直接钉住"没有这条路"。
        """
        src = inspect.getsource(el)
        assert "get_chroma_store" not in src, (
            "entity_linker 又开始引用向量库了 —— entities 集合从来没有写入方, "
            "那一步恒无命中, 且会建出一个永远为空的集合"
        )
        assert '"entities"' not in src and "'entities'" not in src, (
            "entity_linker 又开始查 entities 集合了 —— 那个集合没有任何写入方"
        )

    def test_link_entity_does_not_touch_any_store(self, monkeypatch):
        """
        行为级守卫: 即使把向量库的入口打成炸弹, 实体链接依然能走完。

        这条比源码断言更贴近运行真相: 它证明**运行期**没有任何路径会摸向量库。

        ⚠️ `raising=False` 不是可选的: entity_linker 若**重新**加回
          `from app.retrieval.chroma_store import get_chroma_store`,
          那个名字会在**导入时**绑定到 entity_linker 自己的命名空间 ——
          此时再 patch 源模块 `app.retrieval.chroma_store.get_chroma_store`
          **打不到它**(名字早已复制走)。所以必须 patch **entity_linker
          自己的那个名字**, 否则这条守卫会变成"永远绿的摆设"。
          `raising=False` 是为了"该属性现在不存在"时不报错 ——
          属性不存在恰恰说明向量那步已经删干净了。
        """
        def _bomb(*args, **kwargs):
            raise AssertionError("实体链接不该触碰向量库")

        monkeypatch.setattr(el, "get_chroma_store", _bomb, raising=False)

        monkeypatch.setattr(el, "get_neo4j_driver", lambda: object())
        monkeypatch.setattr(
            el, "search_entities",
            lambda *a, **k: [{"node": {"name": "支付网关"}, "labels": ["Product"]}],
        )

        out = el.link_entity("支付网关")
        assert out is not None, "实体链接必须成功 —— 它只有 Neo4j 一条路径了"
        assert out["name"] == "支付网关"

    def test_threshold_parameter_is_gone(self):
        """
        ⭐ 留着一个**被忽略**的参数比删掉更糟。

        `threshold` 原本只对向量相似度有意义; 向量那一步删掉后, 它就是个
        空转的参数 —— 而调用方会以为"0.85 还在生效"。
        """
        sig = inspect.signature(el.link_entity)
        assert "threshold" not in sig.parameters, (
            "link_entity 不该再接受 threshold —— 它已被忽略, 留着是假承诺"
        )
        sig_batch = inspect.signature(el.link_entities_batch)
        assert "threshold" not in sig_batch.parameters, (
            "link_entities_batch 不该再接受 threshold —— 它已被忽略, 留着是假承诺"
        )

    def test_caller_does_not_pass_threshold(self):
        """
        调用方也必须跟上 —— 传一个已经不存在的参数, 迟早有人把它加回去。
        """
        import app.agents.entity as entity_mod
        src = inspect.getsource(entity_mod)
        assert "link_entities_batch(filtered, threshold" not in src, (
            "entity.py 不该再给 link_entities_batch 传 threshold"
        )


class TestNeo4jFailure:
    def test_returns_none_without_raising(self, neo4j_down):
        assert el.link_entity("支付网关") is None

    def test_logs_warning_naming_the_entity(self, neo4j_down, caplog):
        """
        ⭐ 断言日志要能定位到具体实体 —— 排障时"图谱链路在降级"只是现象,
        真正要回答的是"哪些实体没链接上"。
        """
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            el.link_entity("支付网关")
        assert any("Neo4j" in r.message and "支付网关" in r.message
                   for r in caplog.records)

    def test_slow_link_is_reported(self, neo4j_down, monkeypatch, caplog):
        """
        ⭐ 耗时是"依赖挂了"最强的独立信号: 正常是百毫秒级, 挂了是 24~30s。
        即使异常本身被吞, 慢也必须打出来。

        用"第 1 次调用返回 0, 之后恒定返回一个很大的值"来模拟 —— 耗时是两次
        perf_counter 的差, 只改第一次会让差值为负, 改每次又依赖调用次数恰好
        是 2 (一旦重构加了一次打点, 测试就假绿/假红)。
        """
        calls = {"n": 0}

        def fake_perf():
            calls["n"] += 1
            return 0.0 if calls["n"] == 1 else 30_000.0

        # ⚠️ patch 模块自己的 `_now`, **不是** time.perf_counter。
        #   直接 patch 标准库的函数会把整个进程的时钟换掉 ——
        #   asyncio 调度、日志、覆盖率统计全都跟着变, 一个单测的行为
        #   溢出到整轮测试, 故障现场会变得极难复现。
        monkeypatch.setattr(el, "_now", fake_perf)
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            el.link_entities_batch([{"value": "支付网关", "type": "system"}])
        assert any("耗时异常" in r.message for r in caplog.records)


class TestBatchSummary:
    def test_all_failed_batch_is_reported(self, neo4j_down, caplog):
        """
        ⭐ 全部未链接成功几乎不可能是正常情况, 通常意味着依赖故障。
        不汇总的话, N 个实体就是 N 行零散日志, 没人会看出"整条图谱链路已降级"。
        """
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            out = el.link_entities_batch([
                {"value": "支付网关", "type": "system"},
                {"value": "ERR-SYS5001", "type": "error_code"},
            ])
        assert [e["linked"] for e in out] == [False, False]
        assert any("图谱检索疑似已降级" in r.message for r in caplog.records)

    def test_partial_failure_does_not_warn_all(self, neo4j_down, monkeypatch, caplog):
        """部分成功是常态 (有些词确实没建过实体), 不该刷"疑似已降级"告警"""
        monkeypatch.setattr(
            el, "search_entities",
            lambda *a, **k: [{"node": {"name": "支付网关"}, "labels": ["Product"]}],
        )
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            out = el.link_entities_batch([{"value": "支付网关", "type": "system"}])
        assert out[0]["linked"] is True
        assert not any("图谱检索疑似已降级" in r.message for r in caplog.records)

    def test_empty_batch_is_silent(self, neo4j_down, caplog):
        """空输入不该产生任何降级告警 (否则闲聊会刷屏)"""
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            assert el.link_entities_batch([]) == []
        assert not caplog.records

    def test_shape_preserved_on_degradation(self, neo4j_down, monkeypatch):
        """
        降级时 canonical 退回原值、label 退回 type —— 下游 graph_rag 仍能拿到
        可用输入, 这才是"降级"而不是"断链"。
        """
        monkeypatch.setattr(el, "search_entities", lambda *a, **k: [])
        out = el.link_entities_batch([{"value": "支付网关", "type": "system"}])
        assert out[0] == {
            "value": "支付网关", "type": "system",
            "canonical": "支付网关", "label": "system",
            "linked": False, "score": 0,
        }


class TestLinkShape:
    """链接成功时的返回形状 —— 下游 graph_rag 依赖 canonical / label / linked。"""

    def test_uses_neo4j_fuzzy_hit(self, monkeypatch):
        monkeypatch.setattr(el, "get_neo4j_driver", lambda: object())
        monkeypatch.setattr(
            el, "search_entities",
            lambda *a, **k: [{"node": {"name": "支付网关"}, "labels": ["Product"]}],
        )
        out = el.link_entity("支付网关")
        assert out == {"name": "支付网关", "label": "Product", "score": 0.5}

    def test_candidate_labels_are_derived_from_profile(self, monkeypatch):
        """
        候选标签必须来自 DomainProfile, 而不是硬编码清单 ——
        候选标签集与 kg/schema.py 的标签集曾是两份独立复制, 任一处新增类型
        而另一处漏改, 后果是"抽到了实体但连不上图谱"。
        """
        seen = {}

        def _capture(driver, labels=None, keyword=None, limit=None):
            seen["labels"] = labels
            return []

        monkeypatch.setattr(el, "get_neo4j_driver", lambda: object())
        monkeypatch.setattr(el, "search_entities", _capture)

        el.link_entity("支付网关")
        assert seen["labels"], "候选标签集不能为空"
        from app.domain.loader import get_profile
        expected = {et.kg_label for et in get_profile().entity_types}
        assert set(seen["labels"]) <= expected
