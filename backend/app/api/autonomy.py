"""
============================================================
模块名: autonomy.py
作用: 「自主运行」观测端点 —— Watchdog 事件流 / Trigger 过滤漏斗 /
      投机任务列表（**已退役**）/ 机制开关 / **巡检状态**的汇总读侧
      (specs/super-agent-alignment-spec.md §7)。
级别: Super-agent 架构对齐 批次 6
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/api/test_autonomy_endpoint.py

设计思路:
  1. 为什么五个源聚到一个端点?
     → 面板一次拉取, 多块数据同源同时刻, 不会出现"漏斗是 10:00 的、
       看门狗是 10:01 的"这种拼贴时间线。
  2. ⭐ 状态码纪律: 这是**部分失败的数据端点**, 不是二元就绪端点 ——
     降级必须 **200 + body 说真话**(各源独立 degraded 标记), 503 会把
     整页变成错误页, 用户连"哪一路挂了"都看不到。判据只有一条:
     "这个端点的答案是不是二元的" —— 不是(与 GET /api/office 同款)。
  3. 为什么每个源独立 try/except?
     → SQLite 整体不可达时全站都挂, 那时 /api/health 报 503 才对;
       单源(如 trigger_inbox 表还没建)失败不该拖垮另外几块真话。
  4. ⭐ B0-1 为什么多出「巡检」这一源?
     → 四个 super-agent 开关的**共同前置**就是"巡检在跑"
       (watchdog 扫描 / Trigger 二筛 / 投机执行全在巡检轮里)。
       ⇒ 快照必须回传"巡检是否在跑 + 上次巡检时间 + 上次巡检有无产出",
         否则管理页给的是**假承诺**(开关开了但机制一次都不会触发)。
  5. ⭐ B0-3 为什么投机段带 counters / delivery?
     → "建了多少 / 判据命中率"是投机机制的**反馈闭环**; 而"结果有没有被
       用户引用"依赖尚未实现的交付链 ⇒ 如实标 implemented=false 且
       referenced_count=None(**未知**不是 0) —— 说成 0 就是谎报。
  6. ⭐ B3 为什么投机段还带 read_policy?
     → 投机闸门只放行 READ 档动作, 而 risk 是 **server 级**的 ⇒ 员工名下
       没有 READ 档 server 时, 投机任务拿到的每个工具都会被 DENY ⇒
       "投机在跑"是个空壳。面板必须能说清**它在跑, 但跑不出东西**。
============================================================
"""

import logging
import sqlite3

from fastapi import APIRouter, Depends

from app.api.deps import UserContext, require_permission
from app.config import settings

router = APIRouter(prefix="/api/observability", tags=["observability"])

logger = logging.getLogger(__name__)


def _watchdog_events(limit: int = 20) -> dict:
    """看门狗事件流: task_events 里 actor='watchdog' 的最近判罚。"""
    from app.tasks import repo

    repo.ensure_schema()
    conn = sqlite3.connect(settings.SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT e.task_id, e.from_status, e.to_status, e.reason, e.created_at, "
            "t.title, t.source FROM task_events e "
            "LEFT JOIN tasks t ON t.task_id = e.task_id "
            "WHERE e.actor = 'watchdog' ORDER BY e.id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    finally:
        conn.close()
    return {"events": [dict(r) for r in rows], "degraded": False}


def _trigger_funnel() -> dict:
    """Trigger 漏斗段 —— **机制已退役**（切片 3 · 规约决策 39）。

    ⭐ 决策 39：「事件入口只留一条：webhook 验签 + 事件去重 → 建任务。
      LLM 二筛与投机执行删除。」⇒ 收件箱（`trigger_inbox`）与二筛**整族退场**。

    ⚠️ 为什么回「已退役」而不是空集合：
      空集合 = 「一条事件都没进过」⇒ 那是**谎报**（它压根不存在了）。
      ⇒ 与投机段同款口径：`retired=true` + 原因 + `funnel={}`。

    ⚠️ 前端必须能区分三件事：**退役**（机制不存在）/ **取不到**（degraded）
      / **没有**（0）。前端只渲染「—」或 0 都会把前两者说成后者。
    """
    return {
        "retired": True,
        "reason": "事件入口只留一条（webhook 验签 + 去重 → 建任务）；收件箱与 LLM 二筛已删除",
        "funnel": {},
        "degraded": False,
    }


def _speculative_tasks(limit: int = 20) -> dict:
    """投机任务段 —— **机制已退役**（切片 1.8-c）。

    ⭐ 为什么保留这个段而不是删掉:
      面板上这一块讲的是"投机执行"这个机制。机制随旧编排删除后, 若把这段
      从响应里抹掉 ⇒ 前端拿到 `undefined` ⇒ 渲染成"没有数据" ⇒ 用户以为
      "投机没跑过"（**事实错误**: 它压根不存在了）。
      ⇒ 正确说法是"**已退役**"，与"取不到 / 没有"区分开（AGENTS.md #14）。

    ⚠️ 计数一律给 None 而不是 0:
      "0 条投机任务"在机制已退役的前提下是**谎报**（说成 0 意味着"跑过、
      一条没建出来"）。`judge_hit_rate=None` 的语义仍是"未知"。
    """
    return {
        "retired": True,
        "reason": "投机执行已随旧编排删除（规约：投机执行不在本次重构范围内）",
        "tasks": [],
        "counters": {
            "created_total": None,
            "judge_hit": None,
            "judge_miss": None,
            # None = **未知**（不是 0%）—— 机制不存在, 不是"一次都没命中"
            "judge_hit_rate": None,
        },
        "delivery": {
            "implemented": False,
            "referenced_count": None,
            "note": "机制已退役 ⇒ 引用数未知(不是 0)",
        },
        "read_policy": dict(_READ_POLICY_RETIRED),
        "degraded": False,
    }


def _switch_snapshot() -> dict:
    from app import settings_store

    return {"values": settings_store.get_all_switches(), "degraded": False}


def _patrol_status() -> dict:
    """巡检状态(是否在跑 / 上次巡检时间 / 上次巡检有没有产出)。

    ⭐ B0-1: 四个 super-agent 开关的**共同前置**就是「巡检在跑」
      ⇒ 快照必须把它**说真话**, 否则面板给的是假承诺。
    """
    from app.tasks import patrol

    return patrol.status()


#: 巡检源降级时的占位。⚠️ "取不到" ≠ "没有" ⇒ 布尔字段用 None(未知),
#: 不写 False —— 否则面板会把"读不出来"显示成"巡检没在跑"。
_PATROL_DEGRADED: dict = {
    "scheduler_enabled": None,
    "loop_alive": None,
    "running": None,
    "last_patrol_at": None,
    "last_patrol_produced": None,
    "last_patrol_detail": {},
    "switches_on": [],
    "blockers": [],
    "degraded": True,
}


#: 投机源降级时的占位。⚠️ "取不到" ≠ "没有" ⇒ 布尔/计数字段用 None(未知),
#: 不写 False/0 —— 否则面板会把"读不出来"显示成"没有只读工具"。
_READ_POLICY_DEGRADED: dict = {
    "employee_ids": [],
    "usable": None,
    "allowed_tools": None,
    "blocked_reason": None,
    "risk_counts": {},
    "servers": [],
    "degraded": True,
}

#: 投机源**退役**时的占位（与"降级"分开: 降级=读不出来, 退役=机制不存在）。
_READ_POLICY_RETIRED: dict = {
    "employee_ids": [],
    "usable": None,
    "allowed_tools": None,
    "blocked_reason": "投机执行已退役（随旧编排删除）",
    "risk_counts": {},
    "servers": [],
    "degraded": False,
}


@router.get("/autonomy")
def autonomy_snapshot(
    _: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """自主运行快照(观测页「自主运行」面板数据源)。

    恒 200: 每源独立 degraded —— 单源失败在 body 里说真话, 不用状态码
    把整页打成错误(健康语义分界线: 本端点的答案不是二元的)。
    """
    watchdog: dict = {"events": [], "degraded": True}
    trigger: dict = {
        "retired": True,
        "reason": "Trigger 漏斗机制已退役",
        "funnel": {},
        "degraded": True,
    }
    speculative: dict = {"tasks": [], "read_policy": dict(_READ_POLICY_DEGRADED), "degraded": True}
    switches: dict = {"degraded": True}
    patrol: dict = dict(_PATROL_DEGRADED)
    for name, fn in (
        ("watchdog", _watchdog_events),
        ("trigger", _trigger_funnel),
        ("speculative", _speculative_tasks),
        ("switches", _switch_snapshot),
        ("patrol", _patrol_status),
    ):
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - 单源失败不拖垮真话(设计思路 3)
            logger.warning("[autonomy] %s 数据源失败: %s: %s", name, type(exc).__name__, exc)
            continue
        if name == "watchdog":
            watchdog = result
        elif name == "trigger":
            trigger = result
        elif name == "speculative":
            speculative = result
        elif name == "switches":
            switches = result
        else:
            patrol = result
    return {
        "watchdog": watchdog,
        "trigger": trigger,
        "speculative": speculative,
        # 机制开关快照(面板用它显示"当前哪些机制在跑", 不另开端点)
        "switches": switches,
        # ⭐ B0-1: 巡检状态(是否在跑 / 上次巡检时间 / 上次巡检有无产出)
        "patrol": patrol,
    }
