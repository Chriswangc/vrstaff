"""
================================================================
模块名: tracer.py
作用: 自建轻量可观测 — agent 运行 trace (节点/工具/LLM 耗时 + token) 
级别: L0 工业基线 (Phase 4)

对应 SPEC: 可观测性与成本治理 (FinOps for Agents)
对应面试题: agent 可观测方案选型 / token 成本怎么核算
对比课程: l4_06_observability (LangSmith/Prometheus 教学版)

设计思路:
  1. 为什么自建而不用 LangSmith/Langfuse?
     → 离线可跑 (demo 无外网依赖) / 数据自主 (trace 与业务同域,
       直接进大盘) / 教学价值 (callback 机制亲手实现一遍)
     → 代价: 看板要自己做 — 本项目把聚合进 dashboard 正好闭环
  2. 采集机制: LangChain BaseCallbackHandler — LangGraph 节点内的
     每次 chain/LLM/tool 调用都会自动触发回调, 零业务代码侵入;
     handler 挂在 chat.py 的运行 config.callbacks 上
  3. 表设计 (sqlite, 与 conversations 同库):
     agent_traces(run_id, thread_id, kind, name, duration_ms, status,
                  tokens_in, tokens_out, meta, created_at)
     - run_id: 一次对话请求 (uuid) — 一个 run 多个 span
     - kind: node / llm / tool
     - tokens: streaming 模式下 openai 不回 usage, 记字符数估算
       (meta.char_count), usage 可用时记精确值 — 两者都存, 诚实标注
  4. 写入策略: span 结束即写 (单行 insert, 频率低); handler 异常
     静默 — 可观测故障不能反噬业务链路

LangChain/LangGraph 抽象映射:
  - BaseCallbackHandler.on_chain_start/end: 节点级生命周期
  - on_chat_model_end.llm_output.token_usage: 官方 token 通道
  - config.callbacks: 运行时注入, 与图结构解耦

运行方式:
  python -m app.observability.tracer   (建表 + 自检)
================================================================
"""

import json
import sqlite3
import time
import uuid
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

from app.config import settings

_TABLE_READY = False


def _ensure_table(db_path: str | None = None):
    global _TABLE_READY
    if _TABLE_READY and not db_path:
        return
    conn = sqlite3.connect(db_path or settings.SQLITE_PATH)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS agent_traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                thread_id TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL,
                name TEXT NOT NULL,
                duration_ms REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ok',
                tokens_in INTEGER,
                tokens_out INTEGER,
                meta TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_traces_run ON agent_traces(run_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_traces_created ON agent_traces(created_at)"
        )
        conn.commit()
    finally:
        conn.close()
    _TABLE_READY = True


def record_span(
    run_id: str,
    thread_id: str,
    kind: str,
    name: str,
    duration_ms: float,
    status: str = "ok",
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    meta: dict | None = None,
    db_path: str | None = None,
):
    """写入一个 span (节点/工具/LLM 调用)。失败静默 — 可观测不反噬业务。

    db_path: 显式指定库文件 (测试隔离用); 缺省用 settings.SQLITE_PATH。
    ⚠️ 测试必须传 db_path 而非 patch settings — conftest 每测试重建
    app.* 模块, settings 单例会被换掉, patch 打在旧对象上会失效。
    """
    try:
        _ensure_table(db_path)
        conn = sqlite3.connect(db_path or settings.SQLITE_PATH)
        try:
            conn.execute(
                "INSERT INTO agent_traces (run_id, thread_id, kind, name, duration_ms,"
                " status, tokens_in, tokens_out, meta) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    run_id, thread_id, kind, name, round(duration_ms, 1), status,
                    tokens_in, tokens_out,
                    json.dumps(meta or {}, ensure_ascii=False),
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def query_recent_traces(limit: int = 50, db_path: str | None = None) -> list[dict]:
    """最近的 run 摘要 (每个 run_id 聚一行)"""
    try:
        _ensure_table(db_path)
        conn = sqlite3.connect(db_path or settings.SQLITE_PATH)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT run_id, thread_id, MAX(created_at) AS created_at,
                       COUNT(*) AS span_count,
                       SUM(CASE WHEN kind='node' THEN duration_ms ELSE 0 END) AS node_ms,
                       SUM(CASE WHEN kind='tool' THEN duration_ms ELSE 0 END) AS tool_ms,
                       SUM(CASE WHEN kind='llm' THEN duration_ms ELSE 0 END) AS llm_ms,
                       SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors,
                       SUM(COALESCE(tokens_in,0)) AS tokens_in,
                       SUM(COALESCE(tokens_out,0)) AS tokens_out
                FROM agent_traces
                GROUP BY run_id
                ORDER BY MAX(created_at) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception:
        return []


def aggregate_traces(days: int = 30, db_path: str | None = None) -> dict:
    """大盘聚合: 近 N 天的运行量 / 平均耗时 / token 估算 / 错误率"""
    try:
        _ensure_table(db_path)
        conn = sqlite3.connect(db_path or settings.SQLITE_PATH)
        try:
            row = conn.execute(
                """
                SELECT COUNT(DISTINCT run_id) AS runs,
                       COALESCE(AVG(node_ms), 0) AS avg_node_ms,
                       COALESCE(AVG(llm_ms), 0) AS avg_llm_ms,
                       COALESCE(SUM(tokens_in), 0) AS tokens_in,
                       COALESCE(SUM(tokens_out), 0) AS tokens_out,
                       COALESCE(SUM(errors), 0) AS errors
                FROM (
                    SELECT run_id,
                           SUM(CASE WHEN kind='node' THEN duration_ms ELSE 0 END) AS node_ms,
                           SUM(CASE WHEN kind='llm' THEN duration_ms ELSE 0 END) AS llm_ms,
                           COALESCE(SUM(tokens_in), 0) AS tokens_in,
                           COALESCE(SUM(tokens_out), 0) AS tokens_out,
                           SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors
                    FROM agent_traces
                    WHERE created_at >= datetime('now', 'localtime', ?)
                    GROUP BY run_id
                )
                """,
                (f"-{days} days",),
            ).fetchone()
            return {
                "runs": row[0] or 0,
                "avg_node_ms": round(row[1] or 0, 1),
                "avg_llm_ms": round(row[2] or 0, 1),
                "tokens_in": row[3] or 0,
                "tokens_out": row[4] or 0,
                "errors": row[5] or 0,
            }
        finally:
            conn.close()
    except Exception:
        return {"runs": 0, "avg_node_ms": 0, "avg_llm_ms": 0,
                "tokens_in": 0, "tokens_out": 0, "errors": 0}


class TraceCallbackHandler(BaseCallbackHandler):
    """
    LangChain 回调 → trace span 采集器

    用法: graph.astream_events(..., config={"callbacks": [handler]})
    只记录真实图节点 (metadata.langgraph_node 存在) 的链路,
    LLM/tool 的 parent 链自然归属到所在节点。
    """

    def __init__(self, thread_id: str = "", run_id: str | None = None,
                 db_path: str | None = None):
        self.thread_id = thread_id
        self.run_id = run_id or f"run_{uuid.uuid4().hex[:12]}"
        self._db_path = db_path
        self._open: dict[Any, tuple[str, str, float]] = {}  # run_id -> (kind, name, t0)

    # ---- chain (graph 节点) ----
    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None,
                       tags=None, metadata=None, name=None, **kwargs):
        node = (metadata or {}).get("langgraph_node") or ""
        if node:
            self._open[run_id] = ("node", node, time.time())

    def on_chain_end(self, outputs, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "ok")

    def on_chain_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "error")

    # ---- LLM (token 用量) ----
    def on_chat_model_start(self, serialized, messages, *, run_id,
                            parent_run_id=None, metadata=None, name=None, **kwargs):
        self._open[run_id] = ("llm", name or "chat_model", time.time())

    def on_chat_model_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        tokens_in = tokens_out = None
        char_out = 0
        try:
            usage = (getattr(response, "llm_output", None) or {}).get("token_usage") or {}
            tokens_in = usage.get("prompt_tokens")
            tokens_out = usage.get("completion_tokens")
        except Exception:
            pass
        try:
            for gens in (getattr(response, "generations", None) or []):
                for g in gens:
                    char_out += len(getattr(g, "text", "") or "")
        except Exception:
            pass
        self._close(run_id, "ok", tokens_in=tokens_in, tokens_out=tokens_out,
                    meta={"char_out": char_out})

    def on_chat_model_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "error")

    # ---- tool ----
    def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None,
                      metadata=None, name=None, **kwargs):
        self._open[run_id] = ("tool", name or "tool", time.time())

    def on_tool_end(self, output, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "ok")

    def on_tool_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "error")

    # ---- 内部 ----
    def _close(self, run_id, status, tokens_in=None, tokens_out=None, meta=None):
        opened = self._open.pop(run_id, None)
        if not opened:
            return
        kind, name, t0 = opened
        record_span(
            run_id=self.run_id,
            thread_id=self.thread_id,
            kind=kind,
            name=name,
            duration_ms=(time.time() - t0) * 1000,
            status=status,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            meta=meta,
            db_path=self._db_path,
        )


if __name__ == "__main__":
    _ensure_table()
    print("agent_traces 表就绪:", settings.SQLITE_PATH)
    print("近 30 天聚合:", aggregate_traces())
