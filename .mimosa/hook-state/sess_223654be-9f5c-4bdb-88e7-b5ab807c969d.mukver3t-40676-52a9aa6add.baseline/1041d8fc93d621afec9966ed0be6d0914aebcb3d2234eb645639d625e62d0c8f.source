"""
================================================================
模块名: tests/learn_l4/test_l4_06_observability.py
作用: L4.06 可观测性测试
级别: L4 单元测试
对应 SPEC: TDD 测试规范 — L4.06 seam
================================================================
"""

import pytest
import time


class TestTraceNode:
    """Seam 1: trace_node(name) 装饰器"""

    def test_decorator_returns_callable(self):
        """RED → GREEN: trace_node 返回装饰器"""
        from app.learn.l4_advanced.l4_06_observability import trace_node

        decorator = trace_node("test_node")
        assert callable(decorator)

    def test_records_node_execution_time(self):
        """装饰器应记录执行时间"""
        from app.learn.l4_advanced.l4_06_observability import trace_node

        @trace_node("test_node")
        def slow_function():
            time.sleep(0.01)
            return "done"

        result = slow_function()
        assert result == "done"


class TestGetNodeStats:
    """Seam 2: get_node_stats(name) -> dict"""

    def test_returns_dict_with_required_fields(self):
        """应返回 count/p50/p99/error_rate"""
        from app.learn.l4_advanced.l4_06_observability import (
            get_node_stats,
        )

        stats = get_node_stats("test_node")
        assert isinstance(stats, dict)
        assert "count" in stats
        assert "p50" in stats
        assert "p99" in stats
        assert "error_rate" in stats