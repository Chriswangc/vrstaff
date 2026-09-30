"""
================================================================
模块名: test_entity_linker_degradation.py
作用: 实体链接的降级路径可观测性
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
"""

import logging

import pytest
from app.retrieval import entity_linker as el


class _StoreOK:
    def search(self, **kwargs):
        return {
            "ids": [["支付网关"]],
            "distances": [[0.05]],
            "documents": [["支付网关"]],
            "metadatas": [[{"label": "Product"}]],
        }


class _StoreRaises:
    def search(self, **kwargs):
        raise RuntimeError("chroma unavailable")


class _StoreEmpty:
    def search(self, **kwargs):
        return {"ids": [], "distances": [], "documents": [], "metadatas": []}


@pytest.fixture
def neo4j_down(monkeypatch):
    """模拟 Neo4j 不可达 —— 这是最需要被看见的降级"""
    def _boom(*args, **kwargs):
        raise RuntimeError("neo4j unreachable")

    monkeypatch.setattr(el, "get_neo4j_driver", lambda: object())
    monkeypatch.setattr(el, "get_entity_by_name", _boom)
    monkeypatch.setattr(el, "search_entities", _boom)


class TestVectorStoreFailure:
    def test_never_raises(self, monkeypatch):
        """降级契约: 整体不抛, 检索链路不能被向量库故障打断"""
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreRaises())
        monkeypatch.setattr(el, "search_entities", lambda *a, **k: [])
        assert el.link_entity("支付网关") is None

    def test_logs_warning(self, monkeypatch, caplog):
        """
        ⭐ 核心断言: "向量库挂了" 不能被伪装成 "没找到实体"。
        必须留下 WARNING 级别的记录。
        """
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreRaises())
        monkeypatch.setattr(el, "search_entities", lambda *a, **k: [])
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            el.link_entity("支付网关")
        assert any("向量检索不可用" in r.message for r in caplog.records)


class TestNeo4jFailure:
    def test_returns_none_without_raising(self, neo4j_down, monkeypatch):
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreOK())
        assert el.link_entity("支付网关") is None

    def test_logs_warning_naming_the_entity(self, neo4j_down, monkeypatch, caplog):
        """
        ⭐ 断言日志要能定位到具体实体 —— 排障时"图谱链路在降级"只是现象,
        真正要回答的是"哪些实体没链接上"。
        """
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreOK())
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
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreOK())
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
    def test_all_failed_batch_is_reported(self, neo4j_down, monkeypatch, caplog):
        """
        ⭐ 全部未链接成功几乎不可能是正常情况, 通常意味着依赖故障。
        不汇总的话, N 个实体就是 N 行零散日志, 没人会看出"整条图谱链路已降级"。
        """
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreRaises())
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            out = el.link_entities_batch([
                {"value": "支付网关", "type": "system"},
                {"value": "ERR-SYS5001", "type": "error_code"},
            ])
        assert [e["linked"] for e in out] == [False, False]
        assert any("图谱检索疑似已降级" in r.message for r in caplog.records)

    def test_partial_failure_does_not_warn_all(self, neo4j_down, monkeypatch, caplog):
        """部分成功是常态 (有些词确实没建过实体), 不该刷"疑似已降级"告警"""
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreOK())
        monkeypatch.setattr(el, "get_entity_by_name", lambda *a, **k: {"name": "支付网关"})
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            out = el.link_entities_batch([{"value": "支付网关", "type": "system"}])
        assert out[0]["linked"] is True
        assert not any("图谱检索疑似已降级" in r.message for r in caplog.records)

    def test_empty_batch_is_silent(self, neo4j_down, monkeypatch, caplog):
        """空输入不该产生任何降级告警 (否则闲聊会刷屏)"""
        with caplog.at_level(logging.WARNING, logger="app.retrieval.entity_linker"):
            assert el.link_entities_batch([]) == []
        assert not caplog.records

    def test_shape_preserved_on_degradation(self, neo4j_down, monkeypatch):
        """
        降级时 canonical 退回原值、label 退回 type —— 下游 graph_rag 仍能拿到
        可用输入, 这才是"降级"而不是"断链"。
        """
        monkeypatch.setattr(el, "get_chroma_store", lambda: _StoreEmpty())
        out = el.link_entities_batch([{"value": "支付网关", "type": "system"}])
        assert out[0] == {
            "value": "支付网关", "type": "system",
            "canonical": "支付网关", "label": "system",
            "linked": False, "score": 0,
        }
