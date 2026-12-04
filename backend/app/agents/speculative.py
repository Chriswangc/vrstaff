"""
================================================================
模块名: app/agents/speculative.py
作用: 投机执行·受限版 —— 对话中可独立跟进的问题, 后台建只读任务预跑
      （specs/super-agent-alignment-spec.md §5, 支撑「高效/主动」特征）。
级别: Super-agent 架构对齐 批次 4
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/agents/test_speculative.py

设计思路:
  1. 为什么判据是纯函数、放在图执行**之后**?
     → spec 承诺"复用 route_after_intent 产出, 零额外 LLM" —— 而意图在
       图内才被分类出来, 所以挂钩点在图跑完、意图已知的位置。判据纯函数
       (意图 ∈ {troubleshoot, claim} + 消息含可独立跟进的问题特征 +
       会话无进行中投机), 与回环判据"纯函数不调 LLM"的既有决策同源。
       ⭐ 宁可漏判不可误判: 漏判 = 少个后台任务; 误判 = 浪费算力且污染
       任务列表。
  2. 为什么建任务走 create_task + mark_due, 不走 queue.enqueue?
     → enqueue 内部自己 create_task, 拿不到 conversation_id / 谱系;
       mark_due 让下一轮 scan_due 自然入队 —— 与看门狗重试子任务同一条
       既有通路, 零新入队语义。
  3. READ 白名单为什么钉在 ActionBus 而不是 prompt 里?
     → ActionBus 是**所有副作用的唯一收口点** —— 在收口点挡, 工具循环
       怎么被 LLM 说服都逃不掉; prompt 约束只是愿望。实现:
       speculative_read_only_guard 挂进 bus.invoke 的闸门序列, 投机任务
       的非 READ 动作一律 DENIED。变异守卫钉住"白名单不可逃逸"。
  4. 打扰纪律: 投机任务的结果**永不主动外发** —— 只落任务域, 用户再次
     问起时经现有 fusion 引用交付。fire-and-forget 失败只记日志
     (降级不崩但吭声), 不影响对话主链路。

LangChain/LangGraph 抽象映射:
  - 意图来自图 state(AgentState.intent), 本模块不调 LLM、不进图
运行方式: python -m app.agents.speculative   (自检)
================================================================
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any

from app.tasks.state_machine import TaskStatus

logger = logging.getLogger(__name__)

#: 投机任务的 source(与 watchdog 的投机超时扫描、ActionBus 的 READ 闸共用)
SPECULATIVE_SOURCE = "speculative"

#: 投机判据覆盖的意图(与 spec §5 一致; 纯函数钉死, 不放开)
SPECULATIVE_INTENTS: frozenset[str] = frozenset({"troubleshoot", "claim"})

#: 可独立跟进的问题特征词。集合刻意保守 —— 宁可漏判不可误判(设计思路 1)。
FOLLOWUP_MARKERS: tuple[str, ...] = (
    "故障",
    "报错",
    "异常",
    "失败",
    "卡住",
    "连不上",
    "打不开",
    "崩溃",
    "超时",
    "无法",
    "错误",
    "工单",
    "报修",
    "提单",
)

#: 意图 → 受理员工。troubleshoot/claim 都归 IT 工程师(检索+诊断路径),
#: 前台是分流型不承接执行 —— 这个映射是**事实声明**, 不是配置。
_EMPLOYEE_BY_INTENT = {"troubleshoot": "it_support", "claim": "it_support"}

#: 消息最短长度: 太短的一句话(如"报错了")信息量不足以独立跟进
_MIN_MESSAGE_LEN = 8

#: ⭐⭐ B0-3: 判据计数键（内部键 ⇒ 存 app_settings 表, 用户接口看不见）。
#:
#: 为什么要有这两个数（AI 应用工程师 §4.2 的前置）:
#:   "投机任务创建数 / 判据命中率 / 结果是否被用户引用"三个数不进面板,
#:   投机机制就只是个**没有反馈的开关** —— 建得更多也白建。
#:   ⇒ 本批先落前两个数（第三个需要交付链, 见下）。
COUNTERS_KEY = "internal.speculative.counters"

#: 计数是「读-改-写」⇒ 并发下会丢计数 ⇒ 加一把进程内锁。
#: ⚠️ 单进程语义（spec §9 已知限制: 不上多 worker）⇒ 进程内锁够用。
_COUNTER_LOCK = threading.Lock()


def _read_counters() -> dict[str, int]:
    """读判据计数。取不到/坏了 ⇒ 全 0（不是崩: 计数是观测, 不是业务）。"""
    from app import settings_store

    try:
        raw = settings_store.get_internal_value(COUNTERS_KEY)
    except Exception as exc:  # noqa: BLE001 - 读不到就是读不到
        logger.warning("[speculative] 读判据计数失败: %s: %s", type(exc).__name__, exc)
        return {"judge_hit": 0, "judge_miss": 0}
    if not raw:
        return {"judge_hit": 0, "judge_miss": 0}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {"judge_hit": 0, "judge_miss": 0}
    if not isinstance(data, dict):
        return {"judge_hit": 0, "judge_miss": 0}
    return {
        "judge_hit": int(data.get("judge_hit") or 0),
        "judge_miss": int(data.get("judge_miss") or 0),
    }


def _bump_counter(name: str) -> None:
    """给判据计数 +1。失败只记日志（计数丢了不该把对话主链路带崩）。"""
    from app import settings_store

    with _COUNTER_LOCK:
        counters = _read_counters()
        counters[name] = counters.get(name, 0) + 1
        try:
            settings_store.set_internal_value(
                COUNTERS_KEY, json.dumps(counters, ensure_ascii=False)
            )
        except Exception as exc:  # noqa: BLE001 - 计数失败不炸主链路
            logger.warning("[speculative] 写判据计数失败: %s: %s", type(exc).__name__, exc)


def judge_counters() -> dict[str, int]:
    """判据计数（面板读侧）。"""
    return _read_counters()


@dataclass(frozen=True)
class SpeculativeDecision:
    action: str  # "create" | "skip"
    reason: str


def should_speculate(
    *, intent: str, message: str, has_active_speculative: bool
) -> SpeculativeDecision:
    """纯函数判据: 这条消息值不值得开投机任务?"""
    if intent not in SPECULATIVE_INTENTS:
        return SpeculativeDecision("skip", f"意图 {intent} 不在投机范围")
    msg = (message or "").strip()
    if len(msg) < _MIN_MESSAGE_LEN:
        return SpeculativeDecision("skip", "消息太短, 信息量不足以独立跟进")
    if not any(marker in msg for marker in FOLLOWUP_MARKERS):
        return SpeculativeDecision("skip", "消息不含可独立跟进的问题特征")
    if has_active_speculative:
        return SpeculativeDecision("skip", "该会话已有进行中的投机任务")
    return SpeculativeDecision("create", "意图与问题特征均命中")


def employee_for_intent(intent: str) -> str:
    """投机任务受理员工。未知意图返回空串(调用方跳过)。"""
    return _EMPLOYEE_BY_INTENT.get(intent, "")


def speculative_read_only_guard(*, task_source: str | None, risk_level: str | None) -> str | None:
    """ActionBus 闸门: 投机任务只允许 READ 档动作。

    返回 None = 放行; 返回 str = DENIED 原因。**唯一收口点**上挡 ——
    非 READ 动作(写文件/shell/外部调用)对投机任务是零容忍。
    """
    from app.actions.risk import normalize_risk

    if task_source != SPECULATIVE_SOURCE:
        return None
    if normalize_risk(risk_level) == "READ":
        return None
    return "投机任务为只读预跑, 禁止执行非 READ 动作; 正式执行请人工建任务"


def _task_row_to_source(task: dict | None) -> str | None:
    return (task or {}).get("source")


# ============================================================
# 只读预跑可用性诊断(事实陈述, 不含建议)
# ============================================================

#: 风险档位顺序(与 app/actions/risk.py 的 RiskLevel 一致)。
_RISK_ORDER: tuple[str, ...] = ("READ", "WRITE", "EXTERNAL", "DESTRUCTIVE")


def speculative_employee_ids() -> tuple[str, ...]:
    """投机判据可能落到哪些员工(判据覆盖的意图 → 受理员工的并集)。

    ⚠️ 这是**判据本身**的映射(见 _EMPLOYEE_BY_INTENT), 不是注册表 ——
      投机任务永远由这几个员工受理, 诊断必须以它为准。
    """
    return tuple(sorted({eid for eid in _EMPLOYEE_BY_INTENT.values() if eid}))


def read_policy(employee_id: str) -> dict[str, Any]:
    """投机只读预跑对这个员工**可用吗**(事实, 不含建议)。

    为什么必须有它: 投机任务的闸门只放行 risk=READ 的动作
    (app/actions/bus.py 的投机 READ 闸), 而 risk 是 **server 级**的
    (extensions.config.risk) ⇒ 员工名下没有一个 READ 档 server, 该员工的
    任务拿到的**每个**工具都会被 DENY ⇒ "投机在跑"其实是个空壳。

    ⚠️ 只读 extensions 表, **不做 MCP 工具发现**: tools/list 要拉起子进程
    (实测 ~1.2s/server), 放进观测端点会让每次打开面板都等几秒。
      ⇒ 没有 READ server 时"可用工具数"是**确定的 0**;
        有 READ server 时工具名是**未知**(None) —— 未知就说未知。

    ⚠️ 这条**不改 profile 的意图-工具声明**: 哪个意图拿哪些工具是产品裁定,
      本函数只报告现状。
    """
    from app.actions.risk import normalize_risk
    from app.config import settings

    conn = sqlite3.connect(settings.SQLITE_PATH)
    try:
        rows = conn.execute(
            "SELECT id, config FROM extensions WHERE type = 'mcp' AND enabled = 1"
        ).fetchall()
    except sqlite3.Error:
        return {
            "employee_id": employee_id,
            "read_servers": None,
            "write_servers": None,
            "external_servers": None,
            "destructive_servers": None,
            "servers": [],
            "allowed_tools": None,
            "usable": None,
            "blocked_reason": "读不到扩展源表 ⇒ 无法判断只读预跑可用性(未知, 不是不可用)",
            "degraded": True,
        }
    finally:
        conn.close()

    counts = dict.fromkeys(_RISK_ORDER, 0)
    servers: list[dict[str, str]] = []
    for ext_id, cfg_blob in rows:
        try:
            cfg = json.loads(cfg_blob or "{}")
        except (TypeError, ValueError):
            cfg = {}
        if not isinstance(cfg, dict):
            cfg = {}
        if (cfg.get("employee_id") or "").strip() != employee_id:
            continue
        level = normalize_risk(cfg.get("risk"))
        counts[level.value] = counts.get(level.value, 0) + 1
        servers.append({"id": str(ext_id), "risk": level.value})
    servers.sort(key=lambda s: s["id"])

    read_servers = counts["READ"]
    usable = read_servers > 0
    blocked_reason = None
    if not usable:
        detail = "、".join(f"{s['id']}({s['risk']})" for s in servers) or "无"
        blocked_reason = (
            f"员工 {employee_id} 名下没有 READ 档 MCP server(现有: {detail})"
            " ⇒ 投机只读预跑拿到的每个工具都会被投机 READ 闸 DENY, 跑不出结果"
        )
    return {
        "employee_id": employee_id,
        "read_servers": read_servers,
        "write_servers": counts["WRITE"],
        "external_servers": counts["EXTERNAL"],
        "destructive_servers": counts["DESTRUCTIVE"],
        "servers": servers,
        # 无 READ server ⇒ 可用工具**确定**为空; 有 READ server 但本次没做
        # MCP 工具发现 ⇒ 工具名是**未知**(None), 不猜。
        "allowed_tools": [] if read_servers == 0 else None,
        "usable": usable,
        "blocked_reason": blocked_reason,
        "degraded": False,
    }


def speculative_read_policy() -> dict[str, Any]:
    """投机只读预跑可用性(面板读侧: 投机判据覆盖的那些员工)。

    返回形状:
      employee_ids   —— 投机受理员工
      usable         —— 这些员工**全部**有 READ 档工具才为 True
                       (读不到时为 None = 未知, 不是 False)
      allowed_tools  —— 可用只读工具名(无 READ server ⇒ 确定为空数组;
                        有 READ server 但未做工具发现 ⇒ None = 未知)
      blocked_reason —— 不可用时的人话原因(前端可原文展示)
      risk_counts    —— 每个员工的 server 风险档分布(事实表)
      servers        —— 每个员工名下 server 的 id + 风险档
      degraded       —— 读不到扩展源表时为 True
    """
    employee_ids = speculative_employee_ids()
    by_employee = {eid: read_policy(eid) for eid in employee_ids}
    degraded = any(p["degraded"] for p in by_employee.values())
    usable_values = [p["usable"] for p in by_employee.values()]
    if not usable_values or any(v is None for v in usable_values):
        usable = None
    else:
        usable = all(usable_values)
    allowed: list[str] | None = []
    for policy in by_employee.values():
        tools = policy.get("allowed_tools")
        if tools is None:
            allowed = None
            break
        if allowed is not None:
            allowed.extend(tools)
    reasons = [p["blocked_reason"] for p in by_employee.values() if p.get("blocked_reason")]
    return {
        "employee_ids": list(employee_ids),
        "usable": usable,
        "allowed_tools": allowed,
        "blocked_reason": "；".join(reasons) if reasons else None,
        "risk_counts": {
            eid: {
                "READ": p["read_servers"],
                "WRITE": p["write_servers"],
                "EXTERNAL": p["external_servers"],
                "DESTRUCTIVE": p["destructive_servers"],
            }
            for eid, p in by_employee.items()
        },
        "servers": [
            {"employee_id": eid, "id": s["id"], "risk": s["risk"]}
            for eid, p in by_employee.items()
            for s in p["servers"]
        ],
        "degraded": degraded,
    }


# ============================================================
# 执行层(碰 DB; 判据来自 should_speculate)
# ============================================================


def has_active_speculative(conversation_id: str) -> bool:
    """该会话是否已有进行中(PENDING/EXECUTING 及中间态)的投机任务。"""
    if not conversation_id:
        return False
    from app.tasks import repo

    repo.ensure_schema()
    active = {
        TaskStatus.PENDING.value,
        TaskStatus.PLANNING.value,
        TaskStatus.PLANNED.value,
        TaskStatus.EXECUTING.value,
        TaskStatus.WAITING_APPROVAL.value,
        TaskStatus.VERIFYING.value,
    }
    for task in repo.list_tasks(source=SPECULATIVE_SOURCE, limit=200):
        if task.get("conversation_id") == conversation_id and task.get("status") in active:
            return True
    return False


def maybe_create_speculative_task(
    *,
    intent: str,
    message: str,
    conversation_id: str,
    created_by: str = "",
) -> str | None:
    """建投机任务(若判据命中)。返回 task_id 或 None(附日志说明原因)。

    逃生舱: super_agent.speculative 关闭 → 恒 None(零行为)。
    生命周期: PENDING + mark_due(即刻) → 下一轮 scan_due 入队执行 →
    超时(SPECULATIVE_TTL_HOURS)由 watchdog 扫描 CANCELLED。
    """
    from app import settings_store

    if not settings_store.is_switch_enabled("super_agent.speculative"):
        return None
    employee_id = employee_for_intent(intent)
    if not employee_id:
        return None
    from app.tasks import repo

    decision = should_speculate(
        intent=intent,
        message=message,
        has_active_speculative=has_active_speculative(conversation_id),
    )
    if decision.action != "create":
        _bump_counter("judge_miss")
        logger.info("[speculative] 跳过投机: %s", decision.reason)
        return None
    # ⭐ B0-3: 判据命中计数（**在建任务之前**记: 记的是「判据怎么说」,
    #   不是「建没建成功」—— 建失败由任务表里的条数如实反映）。
    _bump_counter("judge_hit")
    task_id = repo.create_task(
        title=f"[投机] {(message or '').strip()[:40]}",
        goal=(message or "").strip(),
        employee_id=employee_id,
        source=SPECULATIVE_SOURCE,
        created_by=created_by,
        conversation_id=conversation_id or None,
    )
    # 即刻到期 ⇒ 下一轮 scan_due 入队执行(与看门狗重试子任务同一条通路)
    repo.mark_due(task_id, repo._now())
    logger.info("[speculative] 已建投机任务 %s (intent=%s)", task_id, intent)
    return task_id


def maybe_create_speculative_task_async(
    *, intent: str, message: str, conversation_id: str, created_by: str = ""
) -> asyncio.Task | None:
    """fire-and-forget 包装(对话主链路调用): 失败只记日志, 不炸流式响应。

    ⚠️ 同步 DB 写挪进线程(不阻塞事件循环 —— chat.py 的同步写纪律)。
    """

    async def _run() -> None:
        try:
            await asyncio.to_thread(
                maybe_create_speculative_task,
                intent=intent,
                message=message,
                conversation_id=conversation_id,
                created_by=created_by,
            )
        except Exception as exc:  # noqa: BLE001 - 降级不崩但吭声
            logger.error(
                "[speculative] 投机任务创建失败(不影响对话): %s: %s",
                type(exc).__name__,
                exc,
            )

    from app import settings_store

    if not settings_store.is_switch_enabled("super_agent.speculative"):
        return None
    return asyncio.create_task(_run())


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys

    # Windows 控制台默认 cp936, 打印 "⇒" 这类符号会 UnicodeEncodeError。
    # 输出是给人读的诊断文本 ⇒ 统一走 UTF-8。
    _reconfigure = getattr(sys.stdout, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

    problems: list[str] = []
    d = should_speculate(
        intent="troubleshoot",
        message="打印服务器连不上, 报错 timeout",
        has_active_speculative=False,
    )
    if d.action != "create":
        problems.append(f"典型故障应 create, 实际 {d}")
    d = should_speculate(
        intent="knowledge", message="支付网关有哪些配置项?", has_active_speculative=False
    )
    if d.action != "skip":
        problems.append(f"knowledge 意图应 skip, 实际 {d}")
    d = should_speculate(
        intent="troubleshoot", message="支付网关的 SLA 是多少?", has_active_speculative=False
    )
    if d.action != "skip":
        problems.append(f"无问题特征应 skip, 实际 {d}")
    d = should_speculate(
        intent="troubleshoot", message="数据库连不上报错了", has_active_speculative=True
    )
    if d.action != "skip":
        problems.append(f"已有投机应 skip, 实际 {d}")
    g = speculative_read_only_guard(task_source="speculative", risk_level="DESTRUCTIVE")
    if g is None:
        problems.append("投机任务 DESTRUCTIVE 应被拒")
    g = speculative_read_only_guard(task_source="speculative", risk_level="READ")
    if g is not None:
        problems.append("投机任务 READ 应放行")
    g = speculative_read_only_guard(task_source="manual", risk_level="DESTRUCTIVE")
    if g is not None:
        problems.append("普通任务不受投机闸影响")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: speculative 纯函数判据 全部通过")

    # ⭐ 事实表(读**当前库**, 不是建议): 投机判据覆盖的每个意图 → 受理员工 →
    #   名下 server 的风险档分布 ⇒ 投机只读预跑到底能不能跑出东西。
    #   改了扩展源绑定后重跑本命令即可刷新。
    print("")
    print("投机只读预跑可用性(事实表):")
    for intent in sorted(SPECULATIVE_INTENTS):
        emp = employee_for_intent(intent)
        pol = read_policy(emp)
        print(
            f"  intent={intent:<12} employee={emp:<12} "
            f"READ={pol['read_servers']} WRITE={pol['write_servers']} "
            f"EXTERNAL={pol['external_servers']} DESTRUCTIVE={pol['destructive_servers']} "
            f"usable={pol['usable']}"
        )
    agg = speculative_read_policy()
    if agg.get("blocked_reason"):
        print(f"  [DENY] {agg['blocked_reason']}")
