"""守卫: 一次请求内的多次 LLM 调用必须落在**同一个 run_id** 下。

背景 (2026-10-21, 成本账目实跑时发现):
    跑完黄金集后查 agent_traces, 数字对不上:

        runs                 441
        llm_calls            441      ← 一模一样
        llm_calls_exact        0
        llm_calls_estimated  440

    ⭐ "runs == llm_calls" 是**不可能**的自然结果: 一次问答请求至少要调
    intent + supervisor + 业务 agent 三次 LLM, 它们本该属于**同一个 run**。

    根因: `current_run_identity()` 在**没有回调上下文**时返回空 run_id,
    而 `_record_llm_span` 的兜底是 `f"run_local_{uuid4}"` ——
    **每次 LLM 调用各生成一个 run_id**。于是:
      · runs(运行量) 被**高估**成 LLM 调用次数
      · avg_llm_ms 变成"单次调用耗时", 而不是"一次请求的 LLM 总耗时"
      · 按 run 聚合时节点与 LLM 对不上号

    ⚠️ 生产路径不受影响: api/chat.py 总是挂 trace handler, run_id 来自
    handler → 一个请求一个 run。**受影响的是评估/CLI 路径**
    (runner 直接调图, 没有回调)。

    处置: 由**知道请求边界的一方**设置 trace context
    (评估 runner 每次用例一个 run_id), 而不是让每个 LLM 调用自己造一个。
"""

from __future__ import annotations

import ast
import pathlib

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[2]


# ⭐ 切片 5.5: `trace_db` 夹具**统一由 `tests/conftest.py` 提供**
#   (每次用例前后 TRUNCATE agent_traces) ⇒ 本文件**不得**再定义一份。


def _llm_rows() -> list[tuple]:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT run_id, name FROM agent_traces WHERE kind='llm'"
            ).fetchall()
        ]
    finally:
        conn.close()


def _distinct_llm_runs() -> list[tuple]:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT DISTINCT run_id FROM agent_traces WHERE kind='llm'"
            ).fetchall()
        ]
    finally:
        conn.close()


class _FakeModel:
    """最小可用模型替身 —— 只关心"有没有被调用" """

    class _Msg:
        content = "ok"
        usage_metadata = {"input_tokens": 7, "output_tokens": 3}

    def invoke(self, messages, **kwargs):
        return self._Msg()

    def __call__(self, *a, **k):
        return self._Msg()


class TestRunAttributionMechanism:
    def test_same_context_shares_one_run_id(self, trace_db):
        """⭐ 核心机制: 同一个 trace context 下, 多次调用落同一个 run"""
        from app.observability.tracer import reset_trace_context, set_trace_context
        from app.utils.llm import chat_invoke
        from langchain_core.messages import HumanMessage

        token = set_trace_context("run_shared", "thread-1")
        try:
            for i in range(3):
                chat_invoke(
                    _FakeModel(),
                    [HumanMessage(content=f"问题 {i}")],
                    node="intent_recognition",
                )
        finally:
            reset_trace_context(token)

        rows = _llm_rows()

        assert len(rows) == 3, f"应有 3 条 llm span, 实际 {rows}"
        assert {r[0] for r in rows} == {"run_shared"}, (
            f"同一 context 下的 span 散到了不同 run: {rows}"
        )

    def test_different_contexts_are_separate_runs(self, trace_db):
        """两次请求 → 两个 run (不能把 A 请求的 span 记到 B 请求下)"""
        from app.observability.tracer import reset_trace_context, set_trace_context
        from app.utils.llm import chat_invoke
        from langchain_core.messages import HumanMessage

        for run_id in ("run_a", "run_b"):
            token = set_trace_context(run_id, "thread-1")
            try:
                chat_invoke(
                    _FakeModel(),
                    [HumanMessage(content="q")],
                    node="intent_recognition",
                )
            finally:
                reset_trace_context(token)

        rows = _distinct_llm_runs()

        assert {r[0] for r in rows} == {"run_a", "run_b"}, rows


class TestEvaluationRunnerSetsContext:
    """⭐ 评估 runner 必须自己设置 trace context (它知道请求边界)"""

    def test_runner_calls_set_trace_context(self):
        """结构守卫: runner 的评估路径里必须有 set_trace_context

        ⚠️ 为什么用 AST 而不是字符串扫描: 字符串扫描会被注释与
        docstring 里的同名函数骗过, 也会漏掉换行/别名调用。
        """
        path = BACKEND_ROOT / "app" / "evaluation" / "runner.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        called = {
            node.func.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert "set_trace_context" in called, (
            "evaluation/runner.py 没有设置 trace context —— "
            "于是每次 LLM 调用各自生成 run_id, 大盘的运行量/平均耗时全失真"
        )

    def test_runner_resets_context(self):
        """⚠️ 必须复位 —— contextvar 泄漏会把后一个请求的 span 记到前一个 run 下"""
        path = BACKEND_ROOT / "app" / "evaluation" / "runner.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        called = {
            node.func.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert "reset_trace_context" in called, (
            "evaluation/runner.py 设置了 trace context 却没复位 —— "
            "contextvar 泄漏会让不同用例的 span 混进同一个 run"
        )


class TestTraceContextLeakGuard:
    def test_reset_is_required_by_contract(self):
        """reset_trace_context 的契约: 必须能复位, 且复位后取不到旧值"""
        from app.observability.tracer import (
            current_trace_context,
            reset_trace_context,
            set_trace_context,
        )

        token = set_trace_context("run_leak", "t")
        assert (current_trace_context() or {}).get("run_id") == "run_leak"
        reset_trace_context(token)
        ctx = current_trace_context() or {}
        assert ctx.get("run_id") != "run_leak", "复位后仍能读到旧 run_id —— 会串号"
