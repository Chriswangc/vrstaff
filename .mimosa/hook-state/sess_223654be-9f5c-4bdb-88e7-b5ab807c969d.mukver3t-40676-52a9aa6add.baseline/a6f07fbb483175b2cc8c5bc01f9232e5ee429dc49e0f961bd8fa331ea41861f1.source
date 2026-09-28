"""
================================================================
模块名: tests/learn_l3/test_l3_06_checkpoint.py
作用: L3.06 Checkpoint 持久化测试
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.06 seam

测试目标(red → green):
  - build_react_graph_with_checkpoint() 返回带 checkpointer 的图
  - resume_thread() 能从 checkpoint 恢复
  - 同一 thread_id 第二次调用应继承 iteration_count
================================================================
"""

import pytest


class TestBuildReactGraphWithCheckpoint:
    """Seam 1: build_react_graph_with_checkpoint()"""

    def test_returns_compiled_graph(self):
        """RED → GREEN: 应返回编译后的图"""
        from app.learn.l3_single_agent.l3_06_checkpoint_memory import (
            build_react_graph_with_checkpoint,
        )

        graph = build_react_graph_with_checkpoint()
        assert hasattr(graph, "invoke")


class TestResumeThread:
    """Seam 2: resume_thread(thread_id, new_input) -> dict"""

    def test_returns_dict(self):
        """应返回 dict(状态恢复结果)"""
        from app.learn.l3_single_agent.l3_06_checkpoint_memory import (
            resume_thread,
        )

        result = resume_thread("test-thread-1", {"input": "继续"})
        assert isinstance(result, dict)