"""
================================================================
测试: kg/queries.py — Neo4j 驱动必须带连接超时 (性能快赢包 TDD)
================================================================
事故背景 (2026-10-01 摸底):
  GraphDatabase.driver(URI, auth=...) 未配置任何超时 → Neo4j 不可达时
  底层按驱动默认重试, entity_linker docstring 实测单实体 24~30s;
  link_entities_batch 逐实体串行 + 单实体最坏两次查询 → 请求路径上
  可叠加 70~180s。graph_rag 图谱召回路同样暴露于该驱动。

不变量:
  1. 驱动创建必须显式传 connection_timeout / connection_acquisition_timeout
  2. 超时值来自 settings (单一真相源), 默认足够小 (连接问题应在秒级失败)
  3. 驱动单例语义不变
================================================================
"""

import os
import sys
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class _FakeGraphDatabase:
    """记录 driver() kwargs 的替身 (不连真实 Neo4j)"""

    captured: dict = {}

    @staticmethod
    def driver(uri, auth=None, **kwargs):
        _FakeGraphDatabase.captured = {"uri": uri, "auth": auth, **kwargs}
        return MagicMock()


def test_driver_created_with_connection_timeouts(monkeypatch):
    """驱动创建必须显式配置两个超时参数 (故障时秒级失败, 而非 24~30s 重试)"""
    import app.knowledge.kg.queries as queries

    monkeypatch.setattr(queries, "GraphDatabase", _FakeGraphDatabase)
    queries._driver = None
    try:
        queries.get_neo4j_driver()
    finally:
        captured = _FakeGraphDatabase.captured
        queries._driver = None

    assert "connection_timeout" in captured, (
        f"驱动必须配置 connection_timeout, 实际 kwargs: {captured!r}"
    )
    assert "connection_acquisition_timeout" in captured, (
        f"驱动必须配置 connection_acquisition_timeout, 实际 kwargs: {captured!r}"
    )
    assert captured["connection_timeout"] <= 5, (
        "connection_timeout 应在秒级 (3s 左右), 太大等于没有"
    )
    assert captured["connection_acquisition_timeout"] <= 10


def test_timeout_values_come_from_settings(monkeypatch):
    """超时值必须取自 settings (单一真相源), 不允许就地硬编码后无法调参"""
    import app.knowledge.kg.queries as queries
    from app.config import settings

    monkeypatch.setattr(queries, "GraphDatabase", _FakeGraphDatabase)
    monkeypatch.setattr(settings, "NEO4J_CONNECTION_TIMEOUT", 2.5)
    monkeypatch.setattr(settings, "NEO4J_CONNECTION_ACQUISITION_TIMEOUT", 4.0)

    queries._driver = None
    try:
        queries.get_neo4j_driver()
    finally:
        captured = _FakeGraphDatabase.captured
        queries._driver = None

    assert captured.get("connection_timeout") == 2.5
    assert captured.get("connection_acquisition_timeout") == 4.0


def test_settings_have_timeout_defaults():
    """config 必须声明超时字段且默认秒级 (约定 #14.1: 写配置字段的代码先确认存在)"""
    from app.config import settings

    assert float(settings.NEO4J_CONNECTION_TIMEOUT) <= 5.0
    assert float(settings.NEO4J_CONNECTION_ACQUISITION_TIMEOUT) <= 10.0


def test_driver_singleton_semantics_preserved(monkeypatch):
    """加超时不得破坏驱动单例语义 (进程级一个 driver)"""
    import app.knowledge.kg.queries as queries

    monkeypatch.setattr(queries, "GraphDatabase", _FakeGraphDatabase)
    queries._driver = None
    try:
        a = queries.get_neo4j_driver()
        b = queries.get_neo4j_driver()
        assert a is b
    finally:
        queries._driver = None
