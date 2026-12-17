"""
============================================================
模块名: app/observability/tool_span.py
作用: **工具调用 span 的唯一写入点**（agent_traces.kind='tool'）
级别: L0 工业基线（与 app/observability/tracer.py 同族）
对应约定: AGENTS.md §14（降级必须吭声）/ §27（状态字段不许撒谎）

------------------------------------------------------------
为什么需要它（2026-12-04 · 补上「工具那一半」的计量）
------------------------------------------------------------
`agent_traces` 表从建表起就有 `kind` 列，聚合查询也早就按 `kind='tool'`
汇总 `tool_ms`（app/observability/tracer.py:448 / :567）—— 但**生产库里
kind='tool' 的行数是 0**：工具侧从来没有埋点。

⇒ 于是员工侧墙钟预算（单轮 30s / 总 60s，app/config.py:158-159/:194-195）
   里的「工具那一半」一直是**推断**，不是实测口径 —— app/config.py:156-157
   自己就写着这句话（"工具侧耗时**目前零实测**"）。

本模块补上这一半，并遵守四条纪律：

  1. **埋点只有一处**：写入点在 `ActionBus.invoke`
     （app/agent/actions/bus.py）—— 两条 ReAct 路径（普通员工 app/agents/
     employees.py / 研究员 app/agents/deep_employee.py）与审批恢复路径
     （app/agent/actions/resume.py）**全部**经由它
     ⇒ 不在两个 agent 里各写一份（那是最容易漂的做法）。
  2. **只记元数据，不记内容**：工具名 / 耗时 / 成败 / 风险档 /
     「参数与结果的**长度与类型**」/ 是否被预算掐断。
     ⚠️ 参数与结果的**正文一个字都不落库**（业务内容会被采集、长期留存；
       同族的日志纪律见 app/agents/diagnostic_budget.py::log_budget_exceeded）。
  3. **不碰预算闸门**：本模块**只读**预算配置、**只观察**耗时，
     不改 app/agents/employees.py / deep_employee.py / diagnostic_budget.py
     里任何一道闸的位置或语义。
  4. **失败静默**：可观测不许反噬业务（与 tracer.record_span 同一纪律）。

------------------------------------------------------------
「命中单轮预算阈值」这个字段是怎么判的（口径必须可审计）
------------------------------------------------------------
⚠️ 这里**没有**一个现成的"掐断信号"可以读：研究员路径的掐断发生在
  `DiagnosticBudget.call` 的 `worker.join(timeout)` 超时那一刻
  （app/agents/diagnostic_budget.py:279-291），而那次调用**发生在
  另一个线程里**（daemon worker），主线程直接抛异常走了 ——
  worker 线程**自己不知道**自己被放弃了。

⚠️⚠️ **2026-12-04 返工（技术总监评审）· 字段名不许承诺"被掐断"**：
  判据是「耗时超阈值」，而普通员工路径按 C2 批次方案 A
  **从不掐断在途工具**（检查点全在动作之间，掐断会造成重复写）
  ⇒ 在那条路径上「耗时超阈值」**≠**「被掐断」。
  ⇒ 原字段名 `budget_cut`（字面读作「被掐断」）会让人得出
    「这个动作被预算掐断了」的**错误结论**（实际上它是自己慢）
    —— 这正是"如实"纪律要防的事。
  ⇒ 因此字段改名为 **`budget_exceeded`**（含义 = 命中了单轮预算阈值），
    判定依据字段同步改名为 `budget_exceeded_basis`；
    **`budget_abandoned`（yes/no/unknown）保持不动** ——
    它表达的才是「是否真被放弃」，命名已经准确。

⇒ 所以本模块给的是**可证明的判定**，并把判定依据一起落库：

  · `budget_exceeded` = "yes" ⇔ 本次调用的**执行器耗时 ≥ 单轮预算**。
    ⚠️ 阈值取两条员工路径单轮预算里**较宽的那一条**（max）：
      `ActionBus` 是**公共层**，`ActionRequest` 里**没有 employee_id**
      ⇒ 埋点在这里**分不清**当前是研究员路径还是普通员工路径
      ⇒ 拿较紧的那条去判，会在较宽路径上把一个正常的慢动作**误标**
      ⇒ 宁可漏标也不误标 ⇒ 取 max（超过**所有**路径的上限才算命中）。
    ⚠️ 两条路径的上限值**都落库**（`budget_round_limit_agent_ms` /
      `budget_round_limit_tool_loop_ms`）⇒ 读数据的人能自己判断
      「这条到底超没超**它那条路径**的上限」。
  · `budget_exceeded_basis` = 判定依据（"duration_ge_round_limit" /
    "duration_lt_round_limit"）⇒ 事后能复核这条判定是怎么来的。
  · `budget_abandoned` = 三态：
      "yes"      —— **可证明**已被放弃（预算工作线程里 + 耗时 ≥ 单轮预算）
      "no"       —— **可证明**没被放弃（普通员工路径从不掐断在途工具，
                    见 app/agents/employees.py:697-720 的注释与代码）
      "unknown"  —— 判不了（预算工作线程里但耗时 < 单轮预算：join 的
                    超时是"剩余预算"，可能比耗时更小）
    ⚠️ 写 "unknown" 而不是猜一个 —— 这正是本项目反复吃的
      "数字看起来对但含义不明"的亏。
  · `in_budget_worker` = 本次调用是否跑在预算工作线程里
    （线程名前缀，见 BUDGET_WORKER_THREAD_PREFIX）。

运行方式:
  python -m app.observability.tool_span   (自检: 造一条 span 看看 meta)
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

from app.observability.tracer import current_run_identity, record_span

logger = logging.getLogger(__name__)

# ============================================================
# 常量（唯一真相源）
# ============================================================

#: span 的 kind —— 与 agent_traces.kind 列同族（tracer.py 的聚合按它分桶）
KIND_TOOL = "tool"

#: ⭐ 预算工作线程的线程名前缀。
#: ⚠️ 与 app/agents/diagnostic_budget.py:276 的
#:    `name=f"diagnostic-budget-{label or 'call'}"` 对齐 —— 那是**唯一**能
#:    区分"这次调用跑在预算工作线程里"与"跑在请求线程里"的外部可观察量。
#:    ⚠️ 改名会静默失效 ⇒ tests/observability/test_tool_span_metering.py
#:    有一条用例把这个前缀与源码里的写法**逐字**对齐，挪了就会红。
BUDGET_WORKER_THREAD_PREFIX = "diagnostic-budget-"

#: meta 字段名（一个都不许在外面另写一份字面量）
META_TOOL = "tool"
META_SERVER = "server"
META_RISK = "risk"
META_IS_WRITE = "is_write"
META_STATUS = "status"
META_OK = "ok"
META_EXECUTED = "executed"
META_EXEC_MS = "exec_ms"
META_TOTAL_MS = "total_ms"
META_ARGS_LEN = "args_len"
META_ARGS_COUNT = "args_count"
META_ARG_TYPES = "arg_types"
META_RESULT_LEN = "result_len"
META_RESULT_TYPE = "result_type"
META_ERROR_TYPE = "error_type"
META_BUDGET_EXCEEDED = "budget_exceeded"
META_BUDGET_EXCEEDED_BASIS = "budget_exceeded_basis"
META_BUDGET_ABANDONED = "budget_abandoned"
#: ⚠️ 判据用的那个阈值 = 两条路径里**较宽**的那一条（max，见 budget_limits_ms）
META_BUDGET_ROUND_LIMIT_MS = "budget_round_limit_ms"
#: 两条路径的单轮上限**都落库** ⇒ 读数据的人能自己判断「超没超它那条路径」
META_BUDGET_ROUND_LIMIT_AGENT_MS = "budget_round_limit_agent_ms"
META_BUDGET_ROUND_LIMIT_TOOL_LOOP_MS = "budget_round_limit_tool_loop_ms"
META_BUDGET_TOTAL_LIMIT_MS = "budget_total_limit_ms"
META_BUDGET_TOTAL_LIMIT_AGENT_MS = "budget_total_limit_agent_ms"
META_BUDGET_TOTAL_LIMIT_TOOL_LOOP_MS = "budget_total_limit_tool_loop_ms"
META_IN_BUDGET_WORKER = "in_budget_worker"
META_SPAN_VERSION = "tool_span_version"

#: 工具 span 的结构版本（meta 里带版本号 ⇒ 将来加字段时老行仍可读）
TOOL_SPAN_VERSION = 1

#: 三态判定的取值
VALUE_YES = "yes"
VALUE_NO = "no"
VALUE_UNKNOWN = "unknown"

#: 判定依据
BASIS_GE_ROUND_LIMIT = "duration_ge_round_limit"
BASIS_LT_ROUND_LIMIT = "duration_lt_round_limit"

#: 风险档：只读（唯一没有副作用的一档）
RISK_READ = "READ"


# ============================================================
# 纯函数：口径计算
# ============================================================


def is_write_risk(risk_level: object) -> bool:
    """这个风险档**是不是写操作**。

    ⚠️ 口径：除 READ 外**全部**算写（WRITE / EXTERNAL / DESTRUCTIVE）。
    理由：EXTERNAL（提交报销）与 DESTRUCTIVE（跑 shell）都会在目标系统
    留下**不可忽略的状态** ⇒ 按"写"计量才不会把最危险的档位漏出统计。
    """
    return str(getattr(risk_level, "value", risk_level) or "").upper() != RISK_READ


def measure_args(args: dict | None) -> dict[str, Any]:
    """量一下参数 —— **只量长度与类型，不留正文**。

    ⚠️ 为什么连参数名都不留：参数名本身就是业务语义
    （`employee_id` / `amount` / `path`），它在库里的留存期与正文一样长。
    ⇒ 只留「几个参数 / 序列化多长 / 各是什么类型」。
    """
    payload = args or {}
    if not isinstance(payload, dict):
        return {META_ARGS_LEN: 0, META_ARGS_COUNT: 0, META_ARG_TYPES: []}
    try:
        blob = json.dumps(payload, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001 - 量不出来就记 0, 不许把埋点带崩
        blob = ""
    return {
        META_ARGS_LEN: len(blob),
        META_ARGS_COUNT: len(payload),
        META_ARG_TYPES: sorted(type(v).__name__ for v in payload.values()),
    }


def budget_limits_ms() -> dict[str, float]:
    """两条员工路径的**单轮/总预算上限**（毫秒）—— **全部**返回。

    ⭐⭐ 为什么把**两条路径**的额度都读出来，而不是只留一个统一口径
    （2026-12-04 返工 · 技术总监评审）:
      `ActionBus` 是**公共层**，`ActionRequest` 里**没有 employee_id**
      （只有 task_id / tool_name / args / server_id / declared_risk …）
      ⇒ 埋点在这里**分不清**当前是研究员路径（EMPLOYEE_AGENT_*）
      还是普通员工路径（EMPLOYEE_TOOL_LOOP_*）
      ⇒ ① 判据取 **max**（较宽的那一条）：超过**所有**路径的上限
         才算命中 ⇒ **宁可漏标也不误标**（拿较紧的那条去判，会在
         较宽路径上把一个正常的慢动作误标成「超预算」）；
      ② 两条路径的上限值**都落库** ⇒ 读数据的人能自己判断
         「这条到底超没超**它那条路径**的上限」。

    ⚠️ 两条路径的额度是 C2 批次**故意拆开**的（app/config.py:158-159
      与 :194-195）—— 现在恰好都是 30s/60s，所以看不出差别；
      一旦不同，min 口径就会误标、max 口径只会漏标。

    Returns: 形如 ``{"budget_round_limit_ms": 30000.0, ...}`` 的字典。
    """
    try:
        from app.config import settings

        round_agent_ms = float(settings.EMPLOYEE_AGENT_ROUND_TIMEOUT) * 1000.0
        round_tool_loop_ms = float(settings.EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT) * 1000.0
        total_agent_ms = float(settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT) * 1000.0
        total_tool_loop_ms = float(settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT) * 1000.0
    except Exception:  # noqa: BLE001 - 读不到配置就退化成"不判定"
        return {
            META_BUDGET_ROUND_LIMIT_AGENT_MS: 0.0,
            META_BUDGET_ROUND_LIMIT_TOOL_LOOP_MS: 0.0,
            META_BUDGET_ROUND_LIMIT_MS: 0.0,
            META_BUDGET_TOTAL_LIMIT_AGENT_MS: 0.0,
            META_BUDGET_TOTAL_LIMIT_TOOL_LOOP_MS: 0.0,
            META_BUDGET_TOTAL_LIMIT_MS: 0.0,
        }
    return {
        META_BUDGET_ROUND_LIMIT_AGENT_MS: round(round_agent_ms, 1),
        META_BUDGET_ROUND_LIMIT_TOOL_LOOP_MS: round(round_tool_loop_ms, 1),
        # ⚠️ 判据用的那个 = **max**（公共层分不清路径 ⇒ 宁可漏标也不误标）
        META_BUDGET_ROUND_LIMIT_MS: round(max(round_agent_ms, round_tool_loop_ms), 1),
        META_BUDGET_TOTAL_LIMIT_AGENT_MS: round(total_agent_ms, 1),
        META_BUDGET_TOTAL_LIMIT_TOOL_LOOP_MS: round(total_tool_loop_ms, 1),
        META_BUDGET_TOTAL_LIMIT_MS: round(max(total_agent_ms, total_tool_loop_ms), 1),
    }


def in_budget_worker() -> bool:
    """当前线程是不是**预算工作线程**（研究员路径会把工具放进 daemon worker）。"""
    return threading.current_thread().name.startswith(BUDGET_WORKER_THREAD_PREFIX)


def budget_verdict(duration_ms: float, *, worker: bool | None = None) -> dict[str, Any]:
    """判定「这次工具调用是否**命中单轮预算阈值**」。**纯函数**（worker 传入即可测）。

    ⚠️ 字段名**不许**承诺"被掐断"（2026-12-04 返工）:
      普通员工路径从不掐断在途工具 ⇒ 「耗时超阈值」≠「被掐断」
      ⇒ 字段叫 `budget_exceeded`（命中阈值），
        真正表达"是否被放弃"的是 `budget_abandoned`。

    Returns: ``{budget_exceeded, budget_exceeded_basis, budget_abandoned, 四个上限值...}``
    """
    limits = budget_limits_ms()
    round_limit_ms = float(limits.get(META_BUDGET_ROUND_LIMIT_MS, 0.0))
    in_worker = in_budget_worker() if worker is None else bool(worker)
    hit = bool(round_limit_ms > 0 and duration_ms >= round_limit_ms)
    if hit:
        # 预算工作线程里 + 耗时 ≥ 单轮预算 ⇒ join 的超时(≤ 单轮预算)必然已到
        # ⇒ **可证明**这次调用被放弃了。
        abandoned = VALUE_YES if in_worker else VALUE_NO
    else:
        # 非预算工作线程 ⇒ 普通员工路径, 那里从不掐断在途工具（可证明没被放弃）。
        # 预算工作线程里但耗时 < 单轮预算 ⇒ join 超时是"剩余预算", 判不了。
        abandoned = VALUE_UNKNOWN if in_worker else VALUE_NO
    return {
        META_BUDGET_EXCEEDED: VALUE_YES if hit else VALUE_NO,
        META_BUDGET_EXCEEDED_BASIS: BASIS_GE_ROUND_LIMIT if hit else BASIS_LT_ROUND_LIMIT,
        META_BUDGET_ABANDONED: abandoned,
        META_IN_BUDGET_WORKER: in_worker,
        **limits,
    }


# ============================================================
# 写入
# ============================================================


def span_name(server_id: str, tool_name: str) -> str:
    """span 的 name —— 与模型看到的工具名**同款**（mcp_{server}_{tool}）。

    ⚠️ 为什么带 server 前缀：不同 server 可能有同名工具
    （`read` / `write`），不带前缀在按名字聚合时会糊成一团。
    """
    server = (server_id or "").strip()
    tool = (tool_name or "").strip() or "unknown_tool"
    return f"mcp_{server}_{tool}" if server else f"mcp_{tool}"


def build_meta(
    *,
    tool_name: str,
    server_id: str,
    risk_level: object,
    status: str,
    ok: bool,
    executed: bool,
    args: dict | None,
    result_text: str | None,
    error_type: str,
    exec_ms: float,
    total_ms: float,
) -> dict[str, Any]:
    """组装 span 的 meta（**只含元数据**）。纯函数，便于逐项断言。"""
    meta: dict[str, Any] = {
        META_TOOL: tool_name,
        META_SERVER: server_id,
        META_RISK: str(getattr(risk_level, "value", risk_level) or ""),
        META_IS_WRITE: is_write_risk(risk_level),
        META_STATUS: status,
        META_OK: bool(ok),
        META_EXECUTED: bool(executed),
        META_EXEC_MS: round(float(exec_ms), 1),
        META_TOTAL_MS: round(float(total_ms), 1),
        META_RESULT_LEN: len(result_text or ""),
        META_RESULT_TYPE: type(result_text).__name__ if result_text is not None else "",
        META_ERROR_TYPE: error_type or "",
        META_SPAN_VERSION: TOOL_SPAN_VERSION,
    }
    meta.update(measure_args(args))
    meta.update(budget_verdict(float(exec_ms)))
    return meta


def record_tool_span(
    *,
    tool_name: str,
    server_id: str = "",
    risk_level: object = "",
    status: str = "",
    ok: bool = False,
    executed: bool = False,
    args: dict | None = None,
    result_text: str | None = None,
    error_type: str = "",
    exec_ms: float = 0.0,
    total_ms: float = 0.0,
) -> str:
    """落一条 kind='tool' 的 span。**失败静默** —— 可观测不反噬业务。

    返回 span 的 name（便于调用方/测试断言）。

    ⛔ 切片 5.5：`db_path` 形参**已删除**（PostgreSQL 没有"库文件路径"这回事）。
       ⚠️ 删之前它还在这里 ⇒ `record_span(..., db_path=...)` 抛 TypeError、
          而本函数是 `except Exception` 静默吞掉的 ⇒ **工具 span 一直一条都没写进去**，
          而每层自检都是绿的（接口 200 / 面板有数字）。
       ⇒ 这类"静默失败"必须在**改签名时**一起清掉，不能只改被调用方。
    """
    name = span_name(server_id, tool_name)
    meta = build_meta(
        tool_name=tool_name,
        server_id=server_id,
        risk_level=risk_level,
        status=status,
        ok=ok,
        executed=executed,
        args=args,
        result_text=result_text,
        error_type=error_type,
        exec_ms=exec_ms,
        total_ms=total_ms,
    )
    try:
        run_id, thread_id = current_run_identity()
        record_span(
            run_id=run_id,
            thread_id=thread_id,
            kind=KIND_TOOL,
            name=name,
            duration_ms=float(exec_ms),
            status="ok" if ok else "error",
            meta=meta,
        )
    except Exception:  # noqa: BLE001 - 计量失败绝不能把动作带崩
        logger.debug("[tool-span] 写 span 失败, 已忽略", exc_info=True)
    return name


__all__ = [
    "KIND_TOOL",
    "TOOL_SPAN_VERSION",
    "BUDGET_WORKER_THREAD_PREFIX",
    "VALUE_YES",
    "VALUE_NO",
    "VALUE_UNKNOWN",
    "BASIS_GE_ROUND_LIMIT",
    "BASIS_LT_ROUND_LIMIT",
    "META_BUDGET_EXCEEDED",
    "META_BUDGET_EXCEEDED_BASIS",
    "META_BUDGET_ABANDONED",
    "META_BUDGET_ROUND_LIMIT_MS",
    "META_BUDGET_ROUND_LIMIT_AGENT_MS",
    "META_BUDGET_ROUND_LIMIT_TOOL_LOOP_MS",
    "META_BUDGET_TOTAL_LIMIT_MS",
    "META_BUDGET_TOTAL_LIMIT_AGENT_MS",
    "META_BUDGET_TOTAL_LIMIT_TOOL_LOOP_MS",
    "build_meta",
    "budget_limits_ms",
    "budget_verdict",
    "in_budget_worker",
    "is_write_risk",
    "measure_args",
    "record_tool_span",
    "span_name",
]


if __name__ == "__main__":  # pragma: no cover - 手工自检
    # ⚠️ 切片 5.5：自检不再造临时 SQLite 文件 —— span 现在落 **PostgreSQL**
    #   （`agent_traces` 表，连接串在 `settings.PG_DSN`）。
    #   ⚠️ 因此这个自检**会往当前 DSN 指向的库写一行** ⇒ 生产库上跑它会脏数据
    #   ⇒ 请指向测试库再跑（`PG_DSN=..._test`）。
    # ⚠️ 2026-12-07 切片 2 · 2e-3: 手工自检里的 server_id / tool_name 改用
    #   **中性夹具名** —— 原来的 "hr_server" / "create_onboarding_ticket" 指的是
    #   已随删除清单退场的演示 MCP server ⇒ 留着就是「产品代码里还记着它」。
    _meta = build_meta(
        tool_name="package_write_tool",
        server_id="pack_server",
        risk_level="WRITE",
        status="EXECUTED",
        ok=True,
        executed=True,
        args={"name": "张三", "department": "研发"},
        result_text="写入完成 RECORD-0001",
        error_type="",
        exec_ms=123.456,
        total_ms=130.0,
    )
    print(meta := _meta)
    assert "张三" not in str(meta), "meta 里不许出现参数正文"
    assert "RECORD-0001" not in str(meta), "meta 里不许出现结果正文"
    # ⚠️ 字段名不许承诺"被掐断"（2026-12-04 返工）：旧名 budget_cut 必须绝迹
    assert META_BUDGET_EXCEEDED in meta, "meta 里必须有 budget_exceeded"
    assert "budget_cut" not in meta, "旧字段名 budget_cut 必须绝迹（会让人误读成「被掐断」）"
    record_tool_span(
        tool_name="package_write_tool",
        server_id="pack_server",
        risk_level="WRITE",
        status="EXECUTED",
        ok=True,
        executed=True,
        args={"name": "张三"},
        result_text="写入完成 RECORD-0001",
        error_type="",
        exec_ms=123.456,
        total_ms=130.0,
    )
    print("自检 OK: span 已写入（PostgreSQL 的 agent_traces 表）")
