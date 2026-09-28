"""
================================================================
模块名: tests/learn_l4/test_l4_01_agentic_rag.py
作用: L4.01 Agentic RAG 状态机驱动测试
级别: L4 单元测试
对应 SPEC: TDD 测试规范 — L4.01 seam

测试目标(red → green):
  - build_agentic_rag_graph() 返回 CompiledStateGraph
  - run_agentic_rag(query) 返回 dict(query_rewrites + retrieval_history + final_answer)
  - mock retriever 返回空时,触发 query 改写
================================================================
"""

import pytest


class TestBuildAgenticRAGGraph:
    """Seam 1: build_agentic_rag_graph()"""

    def test_returns_compiled_graph(self):
        """RED → GREEN: 应返回编译后的图"""
        from app.learn.l4_advanced.l4_01_agentic_rag import (
            build_agentic_rag_graph,
        )

        graph = build_agentic_rag_graph()
        assert hasattr(graph, "invoke")


class TestRunAgenticRAG:
    """Seam 2: run_agentic_rag(query) -> dict"""

    def test_returns_dict_with_required_fields(self):
        """应返回包含 query_rewrites / retrieval_history / final_answer 的 dict"""
        from app.learn.l4_advanced.l4_01_agentic_rag import (
            run_agentic_rag,
        )

        result = run_agentic_rag("支付回调延迟")
        assert isinstance(result, dict)
        assert "query_rewrites" in result
        assert "retrieval_history" in result
        assert "final_answer" in result

    def test_has_at_least_one_query_rewrite(self):
        """应有至少一次 query 改写"""
        from app.learn.l4_advanced.l4_01_agentic_rag import (
            run_agentic_rag,
        )

        result = run_agentic_rag("支付回调延迟")
        assert isinstance(result["query_rewrites"], list)
        assert len(result["query_rewrites"]) >= 1