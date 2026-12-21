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
  2. ⭐ 采集机制分成两半 (2026-10-21 重构, 依据是生产库实测):
     → **节点与工具** span: LangChain BaseCallbackHandler —
       graph.astream_events(..., config={"callbacks": [handler]}) 自动触发。
     → **LLM** span: utils/llm.py::chat_invoke (业务调用的唯一出口) 自己写。
       为什么不交给回调: 实测生产库 691 个 node span 配 **1** 个真实 llm span
       (同期 253 次 intent 节点执行, 每次都含一次 LLM 调用) ——
       on_chat_model_start/end 对"图节点内部直接调用的 llm.invoke()"基本不触发。
       交给 chat_invoke 之后, **覆盖率由构造保证**。
       同时避免双写: handler 与 chat_invoke 都写会让同一个调用有两行,
       token 与耗时直接翻倍。
  3. 表设计 (⭐ 切片 5.5 起在 PostgreSQL, 与业务表同库):
     agent_traces(run_id, thread_id, kind, name, duration_ms, status,
                  tokens_in, tokens_out, meta, token_source, created_at)
     - ⭐ DDL 的唯一真相源是 **Alembic**（alembic/versions/0001_baseline.py），
       启动期由 `app.storage.migrations.upgrade_head()` 建 ⇒ 本模块**不再**
       自己 CREATE TABLE（两处 DDL 迟早漂）。
     - run_id: 一次对话请求 (uuid) — 一个 run 多个 span
     - kind: node / llm / tool
     - ⭐ token_source: 这一行 token 的口径 (usage=精确 / estimate=估算 /
       unknown)。**必须有它**: 流式下端点默认不回 usage, 此前 tokens 恒为
       NULL, 聚合里的 SUM(COALESCE(...,0)) 恒为 0 —— 大盘显示的 token 是
       假的, 而每一层自检都是绿的。现在没 usage 就写**估算值**并标注口径,
       聚合把两种口径分开报, 前端显示"估算"角标。
  4. 写入策略: span 结束即写 (单行 insert, 频率低); handler 异常
     静默 — 可观测故障不能反噬业务链路

LangChain/LangGraph 抽象映射:
  - BaseCallbackHandler.on_chain_start/end: 节点级生命周期
  - utils/llm.py::chat_invoke: LLM 级生命周期 (自建, 不依赖回调传播)
  - config.callbacks: 运行时注入, 与图结构解耦
  - contextvars.ContextVar: 请求级 trace 上下文 (run_id/thread_id)

运行方式:
  python -m app.observability.tracer                  (建表 + 自检)
  python -m app.observability.tracer --estimate "文本"  (估算 token 数)
================================================================
"""

import json
import logging
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

from app.config import settings
from app.observability.cost import cost_summary, estimate_cost, price_config
from app.storage import dbx

#: ⛔ 切片 5.5：表由 Alembic 建（唯一真相源）⇒ 本模块**不再**自己 CREATE TABLE。
#:   保留这个标志位只为让「表是否就绪」的语义有个落点（写侧不再依赖它）。
_TABLE_READY = False

# ============================================================
# token 口径 (2026-10-21)
# ============================================================
# ⭐ 为什么要有"口径"这个概念:
#   流式下 OpenAI 兼容端点**默认不回 usage** → tokens_in/tokens_out 恒为 NULL
#   → 聚合里的 SUM(COALESCE(tokens_in,0)) 恒为 0 → **大盘显示的 token 是假的**,
#   而每一层的自检都是绿的(接口 200、界面有数字)。
#   修法不是"把 NULL 当 0", 而是:
#     ① 有 usage 就写精确值, 没有就写**估算值**(绝不写 NULL/0 冒充精确);
#     ② 每一行都带 token_source 标明这一行的口径;
#     ③ 聚合把两种口径**分开报**, 前端必须显示"估算"角标。
TOKEN_SOURCE_USAGE = "usage"       # 端点回了 usage → 精确
TOKEN_SOURCE_ESTIMATE = "estimate"  # 按字符数估算
TOKEN_SOURCE_UNKNOWN = "unknown"   # 拿不到任何输出(如调用前就失败)


#: span 结构版本 —— 写进节点 span 的 meta。
#:
#: v2 = 节点 span **按 langgraph_node 去重**(嵌套链不再重复写)。
#: 生产库实测(2026-10-22): 去重前一次 intent_recognition 节点执行写 11 行,
#: 其中 3 行 ~6.4 秒 → 大盘 node_ms 把 6.4 秒算了 3 遍(虚高 ~2.7 倍)。
#: ⭐ 为什么要有版本号: 老行没有这个标记, 聚合时能把"去重前"与"去重后"分开看 ——
#:   不必假装历史数据也是准的(那正是本项目反复吃的"数字看起来对但含义不明")。
SPAN_VERSION = 2


# ============================================================
# 请求级 trace 上下文
# ============================================================
# ⭐ 为什么需要它: chat_invoke (utils/llm.py) 是 LLM 调用的唯一出口, 它要落
#   一条 llm span, 但**不知道**自己属于哪一次请求 (agent 节点签名只有 state)。
#   过去靠 LangChain callback 传 run_id —— 而实测那个通道在图节点内部
#   直接调用的 llm.invoke() 上基本不触发 (生产库 691 个 node span 配 1 个
#   llm span)。于是改成: 请求入口把 (run_id, thread_id) 放进 contextvar,
#   chat_invoke 读出来写自己的 span。**覆盖率由构造保证, 不依赖回调传播。**
_TRACE_CONTEXT: ContextVar[dict | None] = ContextVar("vrstaff_trace_context", default=None)


def set_trace_context(
    run_id: str,
    thread_id: str = "",
) -> Token:
    """设置当前请求的 trace 上下文。返回 token 供 reset 用。

    ⛔ 切片 5.5：原来的 `db_path` 形参**已删除** ——
       PostgreSQL 下一个进程只有一个库 ⇒ "这次请求写哪个库"根本不是问题。
       （SQLite 时代它是真问题：回调与 chat_invoke 可能写进不同文件。）
    """
    return _TRACE_CONTEXT.set({
        "run_id": run_id,
        "thread_id": thread_id,
    })


def reset_trace_context(token: Token) -> None:
    """复位 trace 上下文。

    ⚠️ 必须在 finally 里调: contextvar 泄漏到同进程的后续请求上,
    就会把 A 用户的 span 记到 B 用户的 run_id 下 (与 chat.py 里
    action_sink 的泄漏是同一类问题, 那里已经踩过)。
    """
    try:
        _TRACE_CONTEXT.reset(token)
    except Exception:
        # token 属于别的 Context (例如在别的线程里 reset) → 忽略,
        # 但不能让它把整个请求打断
        pass


def current_trace_context() -> dict | None:
    """当前请求的 trace 上下文 (没有则 None)。"""
    return _TRACE_CONTEXT.get()


def current_run_identity() -> tuple[str, str]:
    """找出本次请求的 (run_id, thread_id)。

    ⭐ 为什么要从**回调上下文**里反查, 而不是只靠 contextvar:
      图节点是**同步函数**, LangGraph 会把它们丢到线程池里跑。contextvar
      是否随线程传递取决于 LangGraph 用的是 copy_context() 还是裸
      run_in_executor —— 后者就丢了。而"回调能不能送达"与"线程上下文
      有没有传过去"是**同一条通路**: 回调送达了, 说明上下文传过去了。
      所以从 var_child_runnable_config 里找我们的 handler, 拿它的 run_id,
      与回调自己写的 span 天然落在同一个 run 下。
      contextvar 只作为兜底 (CLI / 测试等没有回调上下文的场景)。

    ⛔ 切片 5.5：原来还返回第三个元素 `db_path`（"写哪个库"）——
       PG 下一个进程只有一个库 ⇒ 那个问题不存在了 ⇒ 形参直接删掉。
    """
    try:
        from langchain_core.runnables.config import var_child_runnable_config

        config = var_child_runnable_config.get()
    except Exception:
        config = None

    if config:
        for cb in _iter_handlers(config):
            run_id = getattr(cb, "run_id", None)
            if run_id:
                return (
                    str(run_id),
                    str(getattr(cb, "thread_id", "") or ""),
                )

    ctx = current_trace_context() or {}
    return (
        str(ctx.get("run_id") or ""),
        str(ctx.get("thread_id") or ""),
    )


def _iter_handlers(config: Any) -> list:
    """从 runnable config 里取出 callback handler 列表。

    ⚠️ `config["callbacks"]` 有**三种**形状, 踩过其中一种就会静默取不到:
      - list[BaseCallbackHandler]      —— 入口直接传 list 时
      - CallbackManager                 —— **运行期**的形状。CallbackManager
        **没有 __iter__**(实测 langchain-core 1.6.9), 直接 for 会抛
        TypeError; 它的 handler 列表在 `.handlers` 属性上。
      - None / 空
    只认 list 会导致"运行期永远找不到自己的 handler" → chat_invoke 的
    span 全部落到本地 run_id, 大盘按 run 聚合时对不上。
    """
    try:
        callbacks = config.get("callbacks")
    except Exception:
        return []
    if callbacks is None:
        return []
    # CallbackManager: 取 .handlers
    handlers = getattr(callbacks, "handlers", None)
    if handlers is not None:
        return list(handlers)
    if isinstance(callbacks, (list, tuple)):
        return list(callbacks)
    return []


# ============================================================
# LLM span 的"去重闸" (2026-10-21)
# ============================================================
# ⭐ 为什么需要它: LLM span 有**两个**可能的写入方 ——
#   ① utils/llm.py::chat_invoke (业务调用的唯一出口, 覆盖率由构造保证)
#   ② TraceCallbackHandler (回调链路, 覆盖"框架内部自己调的模型")
#   两者都写 → 同一个调用两行 → token 与耗时双计, 大盘数字直接失真。
#   规则: **chat_invoke 负责的那次调用, 回调不再写**; 回调只补 chat_invoke
#   没覆盖到的路径。两边用同一个 contextvar 协调, 不靠猜。
_LLM_SPAN_SUPPRESSED: ContextVar[bool] = ContextVar(
    "vrstaff_llm_span_suppressed", default=False
)


@contextmanager
def suppress_callback_llm_span():
    """在上下文里禁止回调写 llm span (由 chat_invoke 亲自写)。"""
    token = _LLM_SPAN_SUPPRESSED.set(True)
    try:
        yield
    finally:
        try:
            _LLM_SPAN_SUPPRESSED.reset(token)
        except Exception:
            pass


# ============================================================
# "已计量"标记 —— 防双写的第二道闸 (2026-10-21)
# ============================================================
# ⭐ 为什么需要第二道闸: suppress_callback_llm_span 只能覆盖
#   "被它包住的那次 invoke"。而 MeteredChatModel 这种**套壳**场景里,
#   外层模型自己的 on_chat_model_start/on_chat_model_end 发生在
#   _generate **之外**(框架先派发 start, 再调 _generate), 抑制不到 →
#   外层回调会写一行, chat_invoke 也会写一行 → 同一个调用两行。
#
#   标记法: chat_invoke 写完 span 后在响应上盖一个章, 回调看到章就
#   **只弹栈不写**。这与"谁写的"无关, 只与"这次调用已经有人写过了"有关,
#   比"猜回调会不会触发"可靠。
_METERED_MARKER = "_vrstaff_metered"


def mark_metered(response: Any) -> Any:
    """给响应盖"已计量"章 (原地改, 返回同一对象)。"""
    try:
        meta = getattr(response, "response_metadata", None)
        if isinstance(meta, dict):
            meta[_METERED_MARKER] = True
    except Exception:
        pass
    return response


def is_metered(response: Any) -> bool:
    """这个响应是否已经被 chat_invoke 计量过。

    ⚠️ 回调收到的**不是** AIMessage 而是 LLMResult —— 所以要同时看
      ① 响应对象自身 ② 它的 generations[].message (那才是真正的 AIMessage)。
      只看 ① 的话, 套壳场景永远判不出"已计量" → 双写照旧。
    """
    try:
        meta = getattr(response, "response_metadata", None) or {}
        if meta.get(_METERED_MARKER):
            return True
    except Exception:
        pass
    try:
        for gens in (getattr(response, "generations", None) or []):
            for g in gens:
                msg = getattr(g, "message", None)
                m = getattr(msg, "response_metadata", None) or {}
                if m.get(_METERED_MARKER):
                    return True
    except Exception:
        pass
    return False


def estimate_tokens(text: str) -> int:
    """按字符数估算 token 数。

    ⭐ 口径: 中日韩字符按 1 token/字, 其余按 4 字符/token (英文经验值)。
    这个系数是**粗估**, 所以估算值必须带 token_source="estimate" 标签,
    不许与端点给的精确值混在一起不加区分地展示。

    运行方式:
      python -m app.observability.tracer --estimate "一段中文文本"
    """
    if not text:
        return 0
    cjk = 0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff":
            cjk += 1
    other = len(text) - cjk
    return int(cjk + other / 4) + 1


def _ensure_table() -> None:
    """确保 `agent_traces` 表就绪 —— ⛔ 切片 5.5 起**退役**（no-op）。

    ⭐ 为什么不再自己建表:
       → DDL 的唯一真相源是 **Alembic**（`alembic/versions/0001_baseline.py`），
         启动期由 `app.storage.migrations.upgrade_head()` 跑。
       → 两处 DDL 迟早会漂（SQLite 时代就靠"CREATE TABLE IF NOT EXISTS +
         ALTER 补列"打补丁，那正是漂移的开始）。

    ⚠️ 保留这个函数（而不是删掉）: 调用点（测试 / 探针）不必改调用形状。
    """
    global _TABLE_READY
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
    token_source: str = TOKEN_SOURCE_UNKNOWN,
):
    """写入一个 span (节点/工具/LLM 调用)。失败静默 — 可观测不反噬业务。

    ⚠️ 切片 5.5：`db_path` 形参**已退役**（PostgreSQL 没有"库文件路径"这回事）。
       隔离靠**换库**（单测 `<库名>_test` / E2E `<库名>_e2e`），
       由 `tests/conftest.py` 在 import 期把 `PG_DSN` 指到测试库。

    token_source: 这一行 token 的口径 (usage / estimate / unknown)。
    ⚠️ 必须传 —— 不传就落成 'unknown', 聚合会把精确值与估算值混在一起加总,
    那正是本模块要消灭的"数字看起来对但含义不明"。
    """
    try:
        conn = dbx.connect()
        try:
            conn.execute(
                "INSERT INTO agent_traces (run_id, thread_id, kind, name, duration_ms,"
                " status, tokens_in, tokens_out, meta, token_source)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    run_id, thread_id, kind, name, round(duration_ms, 1), status,
                    tokens_in, tokens_out,
                    json.dumps(meta or {}, ensure_ascii=False),
                    token_source,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def purge_traces_older_than(days: int = 7) -> int:
    """删除 N 天前的 trace 行, 返回删除行数。

    ⭐ 2026-10-22 (B-4): agent_traces 是**纯增长表** —— 一次对话写十几行
      (节点 + LLM + 工具), 而 /api/traces 的聚合还要按时间窗扫它。
      没有保留期时, 库会随使用量线性膨胀, 且越旧的行越没人看。

    ⚠️ days <= 0 一律拒绝执行: 0 天的语义是"删掉所有不是今天的数据",
      而参数写错 (0 / 负数) 就会变成"清空整个可观测历史" —— 这类误删
      不可逆, 所以在入口挡住, 而不是靠调用方自觉。
    """
    try:
        days = int(days)
    except (TypeError, ValueError):
        return 0
    if days <= 0:
        return 0
    try:
        conn = dbx.connect()
        try:
            cur = conn.execute(
                "DELETE FROM agent_traces WHERE created_at < now() - make_interval(days => %s)",
                (days,),
            )
            conn.commit()
            return cur.rowcount or 0
        finally:
            conn.close()
    except Exception:
        # 清理失败不该影响服务 (返回 0 = 本轮没删东西)
        return 0


def _query_recent_traces(limit: int) -> tuple[list[dict], bool]:
    """最近 run 摘要的内部实现 —— 返回 (行, 是否降级)。

    ⚠️ 为什么要把"降级"单独拿出来: `query_recent_traces` 的老契约是
      "取不到就返回空列表"(调用方拿到的就是一个 list) ⇒ **读不出来**与
      **真的没有运行**在数据上完全一样 ⇒ 观测面板会把一次数据库故障
      显示成"这段时间一次都没跑过"。
      ⇒ API 层用 `recent_traces_snapshot`(带 degraded), 老函数保持原样。
    """
    try:
        conn = dbx.connect()
        try:
            rows = conn.execute(
                """
                -- ⭐⭐ `thread_id` 必须**显式聚合**: SQLite 允许"GROUP BY run_id
                --   时顺带 select 裸列 thread_id"（取任意一行），
                --   而 PG **直接报错**（column must appear in the GROUP BY clause）
                --   ⇒ 这条查询在 PG 时代恒失败 ⇒ 被 except 吞成"降级"
                --   ⇒ 观测面板永远显示"取不到"而没人知道是 SQL 语法问题。
                --   ⇒ 取 MIN(thread_id)：同一 run 的 thread_id 本就一致，
                --     取聚合只是为了让 PG 接受这条 SQL。
                SELECT run_id, MIN(thread_id) AS thread_id,
                       MIN(created_at) AS started_at,
                       MAX(created_at) AS created_at,
                       COUNT(*) AS span_count,
                       SUM(CASE WHEN kind='node' THEN duration_ms ELSE 0 END) AS node_ms,
                       SUM(CASE WHEN kind='tool' THEN duration_ms ELSE 0 END) AS tool_ms,
                       SUM(CASE WHEN kind='llm' THEN duration_ms ELSE 0 END) AS llm_ms,
                       SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors,
                       SUM(COALESCE(tokens_in,0)) AS tokens_in,
                       SUM(COALESCE(tokens_out,0)) AS tokens_out,
                       SUM(CASE WHEN kind='llm' AND token_source='usage' THEN 1 ELSE 0 END)
                           AS llm_calls_exact,
                       SUM(CASE WHEN kind='llm' AND token_source='estimate' THEN 1 ELSE 0 END)
                           AS llm_calls_estimated,
                       -- ⭐ 口径与 SQLite 时代**逐字一致**: 秒级截断再乘 1000
                       --   (旧写法是 strftime('%s', ...) 截断到整秒)。
                       --   ⚠️ 别改成带小数: 前端按秒级粒度展示, 改了会出现
                       --   "同一份数据两个界面显示不同耗时"。
                       (FLOOR(EXTRACT(EPOCH FROM (MAX(created_at) - MIN(created_at))))
                        ::bigint * 1000) AS duration_ms,
                       CASE WHEN SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) > 0
                            THEN 'error' ELSE 'ok' END AS status
                FROM agent_traces
                GROUP BY run_id
                ORDER BY MAX(created_at) DESC
                LIMIT %s
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows], False
        finally:
            conn.close()
    except Exception:
        return [], True


def query_recent_traces(limit: int = 50) -> list[dict]:
    """最近的 run 摘要 (每个 run_id 聚一行)

    ⭐ 2026-11-19 (批次 B2 · P2-5 观测页「最近运行」列表) 补了三个**行级**字段:
      · `started_at`  —— 本次运行的**第一条** span 时间。
        原来只有 `created_at`, 而它是 `MAX(created_at)` = **最后**一条 span 的时间
        ⇒ 把它当"开始时间"显示是**错的**(顺序反了)。
      · `duration_ms` —— 本次运行的**墙钟耗时** (last - first)。
        与 `node_ms/tool_ms/llm_ms` 的区别: 那三个是**各段耗时之和**
        (可含嵌套), 这一项是这次运行**跨了多久**。
      · `status`      —— 本次运行的状态: 任一 span 报错 ⇒ `error`, 否则 `ok`。

    ⚠️ **只增不改**: `created_at` 的语义 (MAX) 一个字没动, 老调用方不受影响。
    ⚠️ `created_at` 的时区/精度: 列默认是 `datetime('now','localtime')`
       ⇒ **服务器本地时间**、**秒级**精度 ⇒ `duration_ms` 也是秒级粒度
       (亚秒的运行会显示 0)。前端展示"耗时"时按秒读即可。
    ⚠️ 降级时返回**空列表**(老契约): API 层要用降级标志请走
       `recent_traces_snapshot`。
    """
    rows, _degraded = _query_recent_traces(limit)
    return rows


def recent_traces_snapshot(limit: int = 50) -> dict:
    """最近 run 摘要 + **降级标志** (给 API 层用)。

    ⚠️ 为什么需要它: "读不出来"与"真的没有运行"在数据上完全一样 ——
       空列表会把一次数据库故障显示成"这段时间一次都没跑过"。
       ⇒ 返回 {"traces": [...], "degraded": bool}, degraded=True 时前端
       必须显示「取不到」而不是"没有运行"。
    """
    rows, degraded = _query_recent_traces(limit)
    return {"traces": rows, "degraded": degraded}


def effective_trace_window_days(requested_days: int) -> int:
    """trace 数据**实际能覆盖**的窗口天数 (2026-10-30 批次 8-L)。

    ⭐ 为什么需要这个纯函数:
      保留期 (TRACE_RETENTION_DAYS, 默认 7 天) 会把更早的 trace 行删掉。
      于是"查近 30 天"这个请求, 真实能拿到的**最多只有 7 天**的数据 ——
      界面上写「近 30 天」是不实的 (探针实测: 20 天前那行在 30 天窗口里
      能查到, 但保留期清理后就没了 ⇒ 23 天的窗口恒为空)。

    ⚠️ 保留期**关掉**时 (TRACE_RETENTION_ENABLED=False) 数据不会过期
      ⇒ 窗口就是请求的那个数。别在保留期关闭时还硬砍到 7 天。

    ⭐ 这个值必须**下发到前端**, 让界面自己说真话 ——
      前端写死"7 天"就是第二份真相源 (配置一改就漂)。
    """
    try:
        requested = int(requested_days)
    except (TypeError, ValueError):
        requested = 30
    requested = max(1, requested)
    if not settings.TRACE_RETENTION_ENABLED:
        return requested
    return max(1, min(requested, int(settings.TRACE_RETENTION_DAYS)))


def aggregate_traces(days: int = 30) -> dict:
    """大盘聚合: 近 N 天的运行量 / 平均耗时 / token 用量 / 错误率

    ⭐ token 口径分开报: tokens_in/tokens_out 是**合计值**(精确+估算),
    llm_calls_exact / llm_calls_estimated 说明这个合计里有多少是精确的、
    有多少是估出来的。**只有一个估算值时前端必须显示"估算"角标** ——
    把估算值当成精确值展示, 比不展示更糟。
    """
    # ⭐ 窗口按**保留期**收敛 (2026-10-30 批次 8-L): 查 30 天但只剩 7 天数据时,
    #   报出来的"近 30 天"是不实的 ⇒ 窗口取实际可覆盖的那个, 并下发下去。
    days = effective_trace_window_days(days)
    try:
        conn = dbx.connect()
        try:
            row = conn.execute(
                """
                SELECT COUNT(DISTINCT run_id) AS runs,
                       COALESCE(AVG(node_ms), 0) AS avg_node_ms,
                       COALESCE(AVG(llm_ms), 0) AS avg_llm_ms,
                       COALESCE(SUM(tokens_in), 0) AS tokens_in,
                       COALESCE(SUM(tokens_out), 0) AS tokens_out,
                       COALESCE(SUM(errors), 0) AS errors,
                       COALESCE(SUM(llm_calls), 0) AS llm_calls,
                       COALESCE(SUM(llm_exact), 0) AS llm_calls_exact,
                       COALESCE(SUM(llm_estimated), 0) AS llm_calls_estimated,
                       COALESCE(SUM(citation_cited), 0) AS citation_cited,
                       COALESCE(SUM(citation_unknown), 0) AS citation_unknown
                FROM (
                    SELECT run_id,
                           SUM(CASE WHEN kind='node' THEN duration_ms ELSE 0 END) AS node_ms,
                           SUM(CASE WHEN kind='llm' THEN duration_ms ELSE 0 END) AS llm_ms,
                           COALESCE(SUM(tokens_in), 0) AS tokens_in,
                           COALESCE(SUM(tokens_out), 0) AS tokens_out,
                           SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors,
                           SUM(CASE WHEN kind='llm' THEN 1 ELSE 0 END) AS llm_calls,
                           SUM(CASE WHEN kind='llm' AND token_source='usage' THEN 1 ELSE 0 END)
                               AS llm_exact,
                           SUM(CASE WHEN kind='llm' AND token_source='estimate' THEN 1 ELSE 0 END)
                               AS llm_estimated,
                           -- ⭐ B-5: 引用校验计数从 span meta 里取。
                           --   ⚠️ 坏行守卫: meta 是 TEXT, 理论上可能不是合法 JSON
                           --   (手改过的库 / 未来别的写入方) —— 而 `meta::jsonb`
                           --   遇到非法 JSON 会**直接抛错**, 于是整个聚合查询失败
                           --   → 大盘所有指标归零。一个坏行不该让整块大盘失明。
                           --   ⇒ `meta IS JSON` (PG 16+) 先判合法性, 再取数;
                           --     且只认 number 类型 (字符串数字不算)。
                           COALESCE(SUM(CASE
                               WHEN meta IS JSON
                                AND jsonb_typeof(meta::jsonb -> 'citation_cited') = 'number'
                               THEN (meta::jsonb ->> 'citation_cited')::numeric
                               ELSE 0 END), 0) AS citation_cited,
                           COALESCE(SUM(CASE
                               WHEN meta IS JSON
                                AND jsonb_typeof(meta::jsonb -> 'citation_unknown') = 'number'
                               THEN (meta::jsonb ->> 'citation_unknown')::numeric
                               ELSE 0 END), 0) AS citation_unknown
                    FROM agent_traces
                    WHERE created_at >= now() - make_interval(days => %s)
                    GROUP BY run_id
                )
                """,
                (days,),
            ).fetchone()
            assert row is not None
            # ⭐ 引用合规率 / 幻觉引用率 (B-5)。
            #   分母 = 合规引用 + 幻觉引用 (答案里总共引用了多少条)。
            #   ⚠️ 分母为 0 时返回 **None 而不是 0** ——
            #   "没有数据"与"0% 幻觉率"是两回事: 0% 是在断言"没有幻觉",
            #   而没有数据是"还没测过"。混为一谈会让大盘给出虚假的安心。
            # ⚠️ PG 的 numeric 回来是 Decimal ⇒ **必须转 float**:
            #   Decimal 不能被 JSON 序列化 ⇒ FastAPI 会 500,
            #   而症状看起来像"接口坏了"而不是"类型没转"。
            citation_cited = float(row[9] or 0)
            citation_unknown = float(row[10] or 0)
            citation_total = citation_cited + citation_unknown
            return {
                # ⭐ 降级标志 (2026-10-31 批次 8-T): 下面那个 except 分支会返回
                #   一堆 0 —— **0 与"账本读不出来"在界面上完全一样**。
                #   成功路径必须显式说 false, 前端才知道"0 是真的 0"。
                "degraded": False,
                "runs": row[0] or 0,
                # ⭐ 实际覆盖的窗口天数 (2026-10-30 批次 8-L):
                #   界面写「近 N 天」时, 这个 N 必须是**真的**那个 ——
                #   保留期 7 天时写「近 30 天」是撒谎(23 天的窗口恒为空)。
                #   前端据此渲染, 不许自己写死天数(那是第二份真相源)。
                "window_days": days,
                "avg_node_ms": round(row[1] or 0, 1),
                "avg_llm_ms": round(row[2] or 0, 1),
                "tokens_in": row[3] or 0,
                "tokens_out": row[4] or 0,
                "errors": row[5] or 0,
                "llm_calls": row[6] or 0,
                "llm_calls_exact": row[7] or 0,
                "llm_calls_estimated": row[8] or 0,
                # ⭐ 成本块随 summary 一起给: 前端**不需要**再发一次请求,
                #   而且两份数据来自同一次聚合 → 不会前后不一致。
                "cost": cost_summary(row[3] or 0, row[4] or 0),
                # ---- 引用质量 (B-5) ----
                "citation_cited": citation_cited,
                "citation_unknown": citation_unknown,
                "citation_total": citation_total,
                "citation_compliance_rate": (
                    round(citation_cited / citation_total, 4) if citation_total else None
                ),
                "hallucination_citation_rate": (
                    round(citation_unknown / citation_total, 4) if citation_total else None
                ),
            }
        finally:
            conn.close()
    except Exception as exc:
        # ⭐⭐ 降级标志 (2026-10-31 批次 8-T):
        #   下面这堆 0 以前是**静默**的 —— 账本读不出来时, 前端照样显示
        #   「运行数 0」「LLM 调用 0」, 配了单价还会显示「¥0.00」。
        #   ⇒ 一次 SQLite 故障被读成「我们没花钱」—— 而这个面板的**全部用途**
        #   就是控成本, 它给的假象恰恰是最贵的那个。
        #   ⇒ 现在显式带 degraded=True, 由前端显示「取不到」。
        #   ⚠️ 仍然返回 HTTP 200: 部分指标可能还是对的, 整页失败反而丢信息。
        logging.getLogger(__name__).warning(
            "[trace] 聚合 trace 账本失败, 降级为全 0: %s: %s", type(exc).__name__, exc
        )
        return {"degraded": True,
                "runs": 0, "window_days": days, "avg_node_ms": 0, "avg_llm_ms": 0,
                "tokens_in": 0, "tokens_out": 0, "errors": 0,
                "llm_calls": 0, "llm_calls_exact": 0, "llm_calls_estimated": 0,
                "cost": cost_summary(0, 0),
                # ⚠️ 降级路径同样要带这两个字段 (值=None = 没数据),
                #   否则前端会拿到 undefined 并显示成 NaN。
                "citation_cited": 0, "citation_unknown": 0, "citation_total": 0,
                "citation_compliance_rate": None,
                "hallucination_citation_rate": None}


def aggregate_llm_cost(days: int = 30) -> dict:
    """按节点聚合的 LLM 账目 —— "谁在烧钱"。

    ⭐ 按 `name` 聚合而不是按 run: LLM span 的 name 是调用点传入的节点名
      (utils/llm.py::chat_invoke 的 `node` 参数), 于是这张表直接回答
      "supervisor 烧了多少 / knowledge_agent 烧了多少"——
      而这正是回环 supervisor (方案 D1) 最需要盯的那个数:
      回环让第二轮多走一次 LLM, 成本会翻倍, **必须看得见**。

    ⚠️ estimated_cost 由 cost.estimate_cost 算, **后端唯一算钱的地方**。
       前端再乘一遍单价 = 两份真相源(改了后端单价大盘还显示旧价)。

    ⚠️ 未配单价时 estimated_cost 恒为 0, 且 summary 里的 priced=False ——
       前端据此显示"未配置单价", 绝不显示 ¥0.00。
    """
    empty = {
        "days": days,
        "rows": [],
        "totals": {
            "calls": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "duration_ms": 0.0,
            "estimated_cost": 0.0,
        },
    }
    # ⭐ 窗口按保留期收敛 (与 aggregate_traces 同一口径, 2026-10-30 批次 8-L):
    #   两个面板都写"近 N 天", N 必须是同一个, 否则同屏两个 N 对不上。
    days = effective_trace_window_days(days)
    empty["days"] = days
    try:
        conn = dbx.connect()
        try:
            rows = conn.execute(
                """
                SELECT name,
                       COUNT(*) AS calls,
                       SUM(CASE WHEN token_source='usage' THEN 1 ELSE 0 END) AS calls_exact,
                       SUM(CASE WHEN token_source='estimate' THEN 1 ELSE 0 END) AS calls_estimated,
                       COALESCE(SUM(tokens_in), 0) AS tokens_in,
                       COALESCE(SUM(tokens_out), 0) AS tokens_out,
                       COALESCE(SUM(duration_ms), 0) AS duration_ms
                FROM agent_traces
                WHERE kind='llm'
                  AND created_at >= now() - make_interval(days => %s)
                GROUP BY name
                ORDER BY (COALESCE(SUM(tokens_in),0) + COALESCE(SUM(tokens_out),0)) DESC
                """,
                (days,),
            ).fetchall()
        finally:
            conn.close()
    except Exception as exc:
        # ⭐ 降级标志 (2026-10-31 批次 8-T): 同 aggregate_traces ——
        #   账本读不出来时返回全 0, 前端会显示「¥0.00」(= "我们没花钱")。
        logging.getLogger(__name__).warning(
            "[trace] 聚合 LLM 账本失败, 降级为全 0: %s: %s", type(exc).__name__, exc
        )
        return {**empty, "degraded": True}

    prices = price_config()
    out_rows: list[dict] = []
    t_calls = t_in = t_out = 0
    t_ms = 0.0
    t_cost = 0.0
    for r in rows:
        name, calls, calls_exact, calls_estimated, tok_in, tok_out, dur = r
        cost = estimate_cost(tok_in, tok_out, prices)
        out_rows.append({
            "name": name or "llm",
            "calls": calls or 0,
            "calls_exact": calls_exact or 0,
            "calls_estimated": calls_estimated or 0,
            "tokens_in": tok_in or 0,
            "tokens_out": tok_out or 0,
            "duration_ms": round(dur or 0.0, 1),
            "estimated_cost": cost,
        })
        t_calls += calls or 0
        t_in += tok_in or 0
        t_out += tok_out or 0
        t_ms += dur or 0.0
        t_cost += cost

    return {
        "days": days,
        "degraded": False,
        "rows": out_rows,
        "totals": {
            "calls": t_calls,
            "tokens_in": t_in,
            "tokens_out": t_out,
            "duration_ms": round(t_ms, 1),
            "estimated_cost": round(t_cost, 6),
        },
    }


def _citation_meta(outputs: Any) -> dict | None:
    """从节点输出里提取**引用校验**的计数, 作为节点 span 的 meta。

    ⭐ 为什么要落进 span (2026-10-22, B-5):
      引用合规率 / 幻觉引用率是大盘指标, 而它们的原始证据只存在于
      safety 节点的返回值里 (citations 侧车) —— 侧车不进 span 就等于
      "算过了但谁都不知道": 下一轮想复算/追责时, 数据已经随状态一起没了。

    ⭐ 三个计数的口径:
      · citation_cited     —— 指向**真实证据**的引用数 (合规)
      · citation_unknown   —— 指向**不存在**的证据的引用数 (幻觉)
      · citation_available —— 上下文里可用的证据条数 (分母参照)
    前两者相加 = 答案里总共引用了多少条。

    ⚠️ 返回 None (而不是全 0) 表示"这个节点没有引用信息" ——
      与"引用数为 0"是两回事, 聚合时不能把前者当成 0 计入分母。
    """
    if not isinstance(outputs, dict):
        return None
    entries = outputs.get("citations")
    if not isinstance(entries, list):
        return None
    cited = 0
    unknown = 0
    available = 0
    for e in entries:
        if not isinstance(e, dict):
            continue
        # ⭐ 2026-12-16 评审修复: 内核 extract_citations 产的字段是 `known`
        #   (entry 存在与否), 不是 `unknown` ⇒ 两种口径都认, 否则
        #   citation_unknown 恒为 0、未知编号引用被计入 available (指标说谎)。
        if e.get("unknown") or e.get("known") is False:
            unknown += 1
            continue
        available += 1
        if e.get("cited"):
            cited += 1
    return {
        "citation_cited": cited,
        "citation_unknown": unknown,
        "citation_available": available,
    }


def _dispatch_meta(outputs: Any) -> dict | None:
    """从节点输出里提取**派单摘要**(intent / 决策 / 是否与 intent 一致)。

    ⭐ 为什么要落进 span (2026-10-23, 批次 7-I · D-4 的可观测那一半):
      审计 D-4 指出"intent 与 supervisor 决策不一致时**无人观测**"。
      本批把 intent/entities 补进了派单记录(sidecar), 但 **sidecar 只存在于
      图状态里** —— 没有任何 API 暴露它 ⇒ 那只是"**可计算**", 不是"**看得见**"
      (这正是"算过了但谁都不知道"的老毛病)。⇒ 这里把**最后一跳**的派单摘要
      写进 span meta: `/api/traces` 的 span 明细能读到, 前端的 trace 视图也能显示。

    ⚠️ 返回 None = "这个节点没有派单记录" —— 与"决策为空"是两回事,
      聚合时不能把前者当成"没有分歧"。
    """
    if not isinstance(outputs, dict):
        return None
    log = outputs.get("dispatch_log")
    if not isinstance(log, list):
        return None
    for e in reversed(log):
        if not isinstance(e, dict):
            continue
        if e.get("type") not in ("dispatch", "employee_dispatch"):
            continue
        decision = e.get("decision") or ""
        intent_node = e.get("intent_node") or ""
        entities = e.get("entities") or []
        # ⭐ "direct"(直接作答)是**合法分支**, 不算分歧。
        mismatch = bool(
            intent_node and decision and decision != intent_node and decision != "direct"
        )
        return {
            "dispatch_decision": decision,
            "dispatch_intent": e.get("intent") or "",
            "dispatch_intent_node": intent_node,
            "dispatch_mismatch": mismatch,
            "dispatch_entity_count": len(entities) if isinstance(entities, list) else 0,
            "dispatch_source": e.get("source") or "",
        }
    return None


def _degradation_meta(outputs: Any) -> dict | None:
    """从节点输出里提取**降级摘要**(这一轮有哪些降级发生)。

    ⭐ 为什么要落进 span (2026-10-23, 批次 7-J · 审计 P7):
      降级侧车 `degradations` 此前**没有任何 API 暴露** ⇒ 降级只存在于图状态里
      ⇒ 那是"**可计算**"而不是"**看得见**"(7-I 的同款教训: 算过了但谁都不知道)。
      典型症状: 工具循环降级后, 用户的答案"看起来完全正常", 而这一轮一个
      工具都没调 —— 没有 trace 就**没有任何证据**支持"它没调"。

    ⚠️ 返回 None = "这个节点没有降级记录" —— 与"降级数为 0"是两回事,
      聚合时不能把前者当成"一切正常"。

    ⭐ 形状 (2026-10-23, 批次 7-M):
      - ``degradation_entries``: 配对记录 [{stage, reason}] —— **前端唯一可用的**,
        因为"哪个阶段因为什么原因降级"只有配对形态才说得清;
      - ``degradation_stages`` / ``degradation_reasons``: 由配对记录派生的扁平数组
        (聚合/统计用), **不许**下游按下标配对。
    """
    if not isinstance(outputs, dict):
        return None
    entries = outputs.get("degradations")
    if not isinstance(entries, list):
        return None
    # ⭐ 先建**配对**的记录, 再由它派生两个扁平数组 (2026-10-23, 批次 7-M):
    #   此前 stages 与 reasons 是**各自独立** append 的 ⇒ 一条只有 reason
    #   没有 stage 的记录会让两个数组**长度不同** ⇒ 下游把 reasons[i] 配到
    #   stages[i] 上就是**张冠李戴**的报错信息(说"派单降级"其实是"检索降级")。
    #   ⇒ 配对信息只从 `degradation_entries` 读。
    #   ⚠️ 注意: 派生之后两个扁平数组**仍然可能长度不等**(有记录只有 reason)
    #   ⇒ 它们只适合聚合统计, **依然不许**拿来配对。
    paired: list[dict] = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        stage = str(e.get("stage") or "")
        reason = str(e.get("reason") or "")
        if not stage and not reason:
            continue
        paired.append({"stage": stage, "reason": reason})
    if not paired:
        return None
    stages = [p["stage"] for p in paired if p["stage"]]
    reasons = [p["reason"] for p in paired if p["reason"]]
    return {
        "degradation_stages": stages,
        "degradation_reasons": reasons,
        # ⚠️ count 数的是**记录条数**, 不是 stage 的条数 ——
        #   "有几件事没走正常路径"才是这个数字要回答的问题。
        "degradation_count": len(paired),
        # ⭐ 配对记录: 下游要显示"哪个阶段因为什么原因降级"时**只能**用它,
        #   绝不能自己把两个扁平数组按下标配对 (旧库里没有这一项 ⇒ 前端要能退化)。
        "degradation_entries": paired,
    }


def _span_meta(outputs: Any) -> dict | None:
    """节点 span 的 meta: 引用计数 + 派单摘要 + 降级摘要(有哪个算哪个)。

    ⚠️ 三类信息都是"**没有就是没有**", 不是"全 0" ⇒ 没有就整体返回 None
      (与 `_citation_meta` 的语义一致: 聚合时不能把 None 当 0 计入分母)。
    """
    meta = dict(_citation_meta(outputs) or {})
    dispatch = _dispatch_meta(outputs)
    if dispatch:
        meta.update(dispatch)
    degradation = _degradation_meta(outputs)
    if degradation:
        meta.update(degradation)
    return meta or None


class TraceCallbackHandler(BaseCallbackHandler):
    """
    LangChain 回调 → trace span 采集器

    用法: graph.astream_events(..., config={"callbacks": [handler]})
    只记录真实图节点 (metadata.langgraph_node 存在) 的链路,
    LLM/tool 的 parent 链自然归属到所在节点。

    ⭐⭐ 2026-10-21: 本 handler **不再写 llm span** —— LLM span 由
    utils/llm.py::chat_invoke (业务调用的唯一出口) 写。
    理由 (两条, 都是实测出来的):
      1. **覆盖不可靠**: 生产库 (C:/vrstaff-data/sqlite/conversations.db) 里
         691 个 node span 配 **1** 个真实 llm span —— 同期有 253 次
         intent_recognition 节点执行, 每次都含一次 LLM 调用。也就是说
         on_chat_model_start/end 对"图节点内部直接调用的 llm.invoke()"
         基本不触发 (回调上下文没下沉到那一层)。
      2. **双写会重复计数**: 如果 handler 与 chat_invoke 都写, 同一个
         LLM 调用会有两行 → token 翻倍、耗时翻倍, 大盘数字直接失真。
    所以这里的分工是: **handler 管节点与工具, chat_invoke 管 LLM**。
    handler 仍然接收 LLM 回调 (忽略即可), 以免上游移除这些事件导致报错。

    ⭐⭐⭐ 2026-10-22 (v2): 节点 span **去重**。
    生产库实测: 一次 intent_recognition 节点执行写了 **11 行** span, 其中
    3 行都是 ~6.4 秒 —— 大盘的 node_ms 把 6.4 秒的节点算了 3 遍(虚高 ~2.7 倍),
    span_count 同样虚高, 而每行一次同步 sqlite commit 也翻三倍。
    根因: LangGraph 把节点的 metadata 传给节点**内部**的每一条链, 于是
    "节点自身"与"节点内部的链"带着**同一个** langgraph_node。
    处置见 on_chain_start 的注释。
    """

    def __init__(
        self,
        thread_id: str = "",
        run_id: str | None = None,
        span_meta: dict | None = None,
    ):
        self.thread_id = thread_id
        self.run_id = run_id or f"run_{uuid.uuid4().hex[:12]}"
        # ⭐ 子智能体委派：agent_id / parent_agent / delegation_depth 等标签
        #   合入本 handler 写的每一条 span meta（供 trace 父子关系回查）。
        self.span_meta: dict = dict(span_meta or {})
        self._open: dict[Any, tuple[str, str, float]] = {}  # run_id -> (kind, name, t0)
        # ⭐ v2: 嵌套副本的 run_id (明确不写 span)
        self._skip: set[Any] = set()
        # ⭐ v2: run_id -> (节点根 run_id, 节点名)。
        #   为什么不能只看 _open: 被跳过的父链不在 _open 里, 那样第三层会
        #   把自己当成顶层 → 仍然重复。所以跳过时**继承**父链的根与名字。
        self._chain_node_root: dict[Any, tuple[Any, str]] = {}

    # ---- chain (graph 节点) ----
    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None,
                       tags=None, metadata=None, name=None, **kwargs):
        node = (metadata or {}).get("langgraph_node") or ""
        if not node:
            return
        # ⭐⭐ v2 去重 (2026-10-22, 生产库实测): **父链已经是同名节点**
        #   → 我是它内部的嵌套副本 → 不记。
        #   判据为什么是"父链同名"而不是"父链存在":
        #     · 父链是**别的**节点(子图) → 那是一次不同的节点执行, 该记;
        #     · 父链是**同名**节点 → 同一次执行的内层链, 不该记。
        parent_info = self._chain_node_root.get(parent_run_id) if parent_run_id else None
        if parent_info is not None and parent_info[1] == node:
            self._skip.add(run_id)
            self._chain_node_root[run_id] = parent_info
            return
        self._chain_node_root[run_id] = (run_id, node)
        self._open[run_id] = ("node", node, time.time())

    def on_chain_end(self, outputs, *, run_id, parent_run_id=None, **kwargs):
        # ⭐ 2026-10-22 (B-5): 把节点的引用校验计数写进 span meta。
        #   探针实测: LangGraph 的节点链 on_chain_end 收到的 outputs
        #   **就是节点的返回值** (safety 节点 = {"citations": [...], ...})。
        #   图级链也会触发 on_chain_end, 但它没有 langgraph_node 元数据 →
        #   on_chain_start 早退了 → _close 找不到开口 → 不会多写一行 span。
        self._close(run_id, "ok", meta=_span_meta(outputs))

    def on_chain_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "error")

    # ---- LLM span ----
    # ⭐⭐ 根因 (2026-10-21, 探针 scripts/dev/probe_llm_span_coverage.py 实测):
    #   langchain-core 1.6 把 LLM 调用的**结束**事件派发到 `on_llm_end`,
    #   而 `on_chat_model_end` 只在**开始**时还会被调用 (已废弃)。
    #   此前本类只实现了 on_chat_model_end → `on_llm_end` 无实现 →
    #   `self._open[run_id]` 永不弹出 → **一条 llm span 都不写**。
    #   生产库实测: 691 个 node span 配 1 个真实 llm span。
    #   修法: 新旧两套钩子都实现, 由 _open 的 pop 语义保证只写一行。
    #
    # ⚠️ 与 chat_invoke 的分工见 suppress_callback_llm_span 的注释:
    #   chat_invoke 亲自写的调用, 这里被 contextvar 抑制 → 不会双写。

    def on_chat_model_start(self, serialized, messages, *, run_id,
                            parent_run_id=None, metadata=None, name=None, **kwargs):
        self._open_llm(run_id, name)

    # ⭐ langchain 1.6 演进: 基类 on_llm_start 签名(参数名/顺序)与本实现
    #   漂移 —— 运行时以 kwargs 兜底, override 差异属外部库签名漂移
    def on_llm_start(self, serialized, messages, *, run_id,  # type: ignore[override]
                     parent_run_id=None, metadata=None, name=None, **kwargs):
        self._open_llm(run_id, name)

    def _open_llm(self, run_id: Any, name: str | None):
        if _LLM_SPAN_SUPPRESSED.get():
            return
        # on_chat_model_start 与 on_llm_start 可能都触发 → 已存在就不覆盖,
        # 否则 t0 会被后一个覆盖, 耗时算短了。
        if run_id in self._open:
            return
        self._open[run_id] = ("llm", name or "chat_model", time.time())

    def on_chat_model_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        self._close_llm(run_id, response)

    def on_llm_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        self._close_llm(run_id, response)

    def on_chat_model_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "error")

    def on_llm_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "error")

    def _close_llm(self, run_id: Any, response: Any):
        # ⭐ 先弹栈, 再决定写不写。必须弹: 不弹会让 _open 无限增长,
        #   而 _open 是按 run_id 索引的, 泄漏的条目永远等不到配对的 end。
        opened = self._open.pop(run_id, None)
        if not opened:
            return
        # ⚠️ 已被 chat_invoke 计量过的响应 → 不再写第二行。
        #   (套壳场景: 外层模型的回调事件在 _generate 之外发生, 抑制不到)
        if is_metered(response):
            return
        kind, name, t0 = opened
        tokens_in = tokens_out = None
        token_source = TOKEN_SOURCE_UNKNOWN
        char_out = 0
        try:
            usage = (getattr(response, "llm_output", None) or {}).get("token_usage") or {}
            tokens_in = usage.get("prompt_tokens")
            tokens_out = usage.get("completion_tokens")
            if tokens_in is not None or tokens_out is not None:
                token_source = TOKEN_SOURCE_USAGE
        except Exception:
            pass
        try:
            um = getattr(response, "usage_metadata", None) or {}
            if tokens_in is None and um.get("input_tokens") is not None:
                tokens_in = um.get("input_tokens")
                tokens_out = um.get("output_tokens")
                token_source = TOKEN_SOURCE_USAGE
        except Exception:
            pass
        try:
            for gens in (getattr(response, "generations", None) or []):
                for g in gens:
                    char_out += len(getattr(g, "text", "") or "")
        except Exception:
            pass
        # ⭐ 结构化输出(function_calling)时正文是空串, 真正的输出在
        #   tool_calls 的参数里 —— 不算它, tokens_out 会被估成 0,
        #   成本账目直接失真(结构化调用是最贵的一类调用)。
        try:
            for tc in (getattr(response, "tool_calls", None) or []):
                args = getattr(tc, "args", None)
                if args is not None:
                    char_out += len(str(args))
        except Exception:
            pass
        if tokens_in is None and tokens_out is None and char_out:
            # 回调这条路拿不到 usage 时也写估算值, 并标注口径 ——
            # 绝不写 NULL/0 冒充精确值 (那正是大盘 token 恒为 0 的成因)。
            tokens_out = estimate_tokens("x" * char_out)
            token_source = TOKEN_SOURCE_ESTIMATE
        self._write_span(run_id, "ok", kind=kind, name=name, t0=t0,
                         tokens_in=tokens_in, tokens_out=tokens_out,
                         meta={"char_out": char_out}, token_source=token_source)

    # ---- tool ----
    def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None,
                      metadata=None, name=None, **kwargs):
        # ⭐⭐ 2026-12-04: **MCP 工具的 span 由 ActionBus 写**
        #   (app/observability/tool_span.py) —— 只有它知道风险档/成败/
        #   「是否被预算掐断」; 回调这条链拿不到这些。
        #   ⇒ 同一个 MCP 调用**不许写两行**(否则 tool_ms 与 span_count 双计,
        #     大盘上的"工具耗时"直接翻倍 —— 正是本项目反复吃的
        #     「数字看起来对但含义不明」的亏)。
        #   ⚠️ 判据用 serialized["name"](工具真名): on_tool_start 的 name 参数
        #     传的是 run_name(通常为 None), 拿它判会把 MCP 工具漏成 "tool"。
        #   ⚠️ 非 MCP 工具(deepagents 自带的 read_file 等)**照旧**写 ——
        #     它们不经 ActionBus, 没有别的地方会替它们写。
        tool_name = str((serialized or {}).get("name") or name or "")
        if tool_name.startswith("mcp_"):
            return
        self._open[run_id] = ("tool", name or "tool", time.time())

    def on_tool_end(self, output, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "ok")

    def on_tool_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        self._close(run_id, "error")

    # ---- 内部 ----
    def _close(self, run_id, status, tokens_in=None, tokens_out=None, meta=None,
               token_source: str = TOKEN_SOURCE_UNKNOWN):
        self._chain_node_root.pop(run_id, None)
        if run_id in self._skip:
            # ⭐ v2: 嵌套副本 → 明确不写 span。
            #   以前它会跟外层链各写一行 → 同一次节点执行被算好几遍
            #   (生产库实测: 一次 intent_recognition 写了 11 行, 其中 3 行 ~6.4s)。
            self._skip.discard(run_id)
            return
        opened = self._open.pop(run_id, None)
        if not opened:
            return
        kind, name, t0 = opened
        if kind == "node":
            # ⭐ span_version: 标记这行是"去重后"写的。
            #   历史行没有这个标记 → 聚合时能把"去重前"与"去重后"分开看,
            #   不必假装老数据也是准的。
            meta = {**(meta or {}), "span_version": SPAN_VERSION}
        if self.span_meta:
            meta = {**self.span_meta, **(meta or {})}
        self._write_span(
            run_id, status,
            kind=kind, name=name, t0=t0,
            tokens_in=tokens_in, tokens_out=tokens_out, meta=meta,
            token_source=token_source,
        )

    def _write_span(self, run_id, status, *, kind=None, name=None, t0=None,
                    tokens_in=None, tokens_out=None, meta=None,
                    token_source: str = TOKEN_SOURCE_UNKNOWN):
        """写一行 span (不负责弹栈 —— 弹栈由调用方决定)。"""
        if kind is None or name is None:
            opened = self._open.get(run_id)
            if not opened:
                return
            kind, name, t0 = opened
        record_span(
            run_id=self.run_id,
            thread_id=self.thread_id,
            kind=kind,
            name=name,
            duration_ms=(time.time() - (t0 or time.time())) * 1000,
            status=status,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            meta=meta,
            token_source=token_source,
        )


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 2 and sys.argv[1] == "--estimate":
        text = " ".join(sys.argv[2:])
        print(f"估算 token 数: {estimate_tokens(text)}  (口径: 粗估, 非端点精确值)")
        sys.exit(0)

    _ensure_table()
    # ⚠️ 不打印 DSN（带凭据）⇒ 只报库名。
    print("agent_traces 表就绪:", settings.PG_DSN.split("@")[-1])
    print("近 30 天聚合:", aggregate_traces())
