"""
================================================================
模块名: traces.py
作用: Agent 运行 trace 查询 API (Phase 4 自建可观测)
级别: L0 工业基线

Public API:
  GET /api/traces/recent   最近 N 个 run 的摘要
  GET /api/traces/summary  近 30 天聚合 (runs/耗时/token/错误率/成本块)
  GET /api/traces/cost     近 N 天**按节点**聚合的 LLM 账目 (谁在烧钱)
  GET /api/traces/{run_id} 单次运行的 span 明细
================================================================
"""

import json
import sqlite3

from fastapi import APIRouter, Depends

from app.api.deps import UserContext, get_current_user
from app.config import settings
from app.observability.tracer import (
    aggregate_llm_cost,
    aggregate_traces,
    recent_traces_snapshot,
)

router = APIRouter(prefix="/api/traces", tags=["traces"])


def _run_spans(run_id: str) -> list[dict]:
    conn = sqlite3.connect(settings.SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT kind, name, duration_ms, status, tokens_in, tokens_out, meta, created_at"
            " FROM agent_traces WHERE run_id=? ORDER BY id",
            (run_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["meta"] = json.loads(d.get("meta") or "{}")
            except (ValueError, TypeError):
                d["meta"] = {}
            out.append(d)
        return out
    finally:
        conn.close()


@router.get("/recent")
def recent_traces(limit: int = 20, _: UserContext = Depends(get_current_user)):
    """最近运行摘要 (按 run_id 聚合)

    ⭐ 2026-11-19 (批次 B2 · P2-5): 这是观测页「最近运行」列表的**数据源** ——
      端点**不需要新造**, 只补齐了它缺的行级字段:
      · `started_at`  —— 本次运行的开始时间 (第一条 span 的时间)。
        ⚠️ 别拿 `created_at` 当开始时间 —— 它是 **MAX**(最后一条)。
      · `duration_ms` —— 本次运行的墙钟耗时 (秒级粒度)。
      · `status`      —— `error` / `ok` (任一 span 报错即 error)。
      · `errors`      —— 报错 span 条数。
    ⚠️ `degraded`: 读不出来时为 true 且 traces 为空 —— 前端必须显示
      「取不到」, 不能把空列表渲染成"这段时间一次都没跑过"。
    ⚠️ limit 下限 1: SQLite 里 `LIMIT -1` 是**不限制** ⇒ 负数会一次拉全表。
    """
    return recent_traces_snapshot(limit=max(1, min(limit, 100)))


@router.get("/summary")
def traces_summary(_: UserContext = Depends(get_current_user)):
    """近 30 天聚合: 运行量 / 平均节点与 LLM 耗时 / token 用量 / 错误数 / 成本块"""
    return aggregate_traces(days=30)


@router.get("/cost")
def traces_cost(days: int = 30, _: UserContext = Depends(get_current_user)):
    """近 N 天**按节点**聚合的 LLM 账目 (谁在烧钱)

    ⚠️ 路由顺序: 本端点必须注册在 `/{run_id}` **之前** ——
       FastAPI 按注册顺序匹配路径参数, 否则 "cost" 会被当成 run_id
       吃掉, 请求返回一个永远查不到数据的 404 形状。
       (与前端 `DELETE /api/conversations/{key}` 的 null key 是同一族陷阱:
       一个"看起来像路径"的字面量端点, 必须排在参数端点前面。)
    """
    return aggregate_llm_cost(days=max(1, min(days, 365)))


@router.get("/{run_id}")
def trace_detail(run_id: str, _: UserContext = Depends(get_current_user)):
    """单次运行的 span 明细 (节点/LLM/工具逐条耗时)"""
    return {"run_id": run_id, "spans": _run_spans(run_id)}
