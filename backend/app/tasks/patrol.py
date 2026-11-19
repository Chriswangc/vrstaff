"""
============================================================
模块名: app/tasks/patrol.py
作用: 巡检(patrol)的**可观测读侧** —— 巡检是否在跑 / 上次巡检时间 /
      上次巡检是否有产出（AI 应用工程师 差距表②-1 / 增量规约 V2-1）。
级别: Super-agent 架构对齐 批次 B0-1
对应 SPEC: specs/super-agent-alignment-spec.md §7（观测端点）
对应测试: tests/tasks/test_autonomy_endpoint.py

设计思路:
  1. 为什么"巡检是否在跑"必须是**快照里的一个字段**, 而不是让人猜?
     → 四个 super-agent 开关的**共同前置**就是"巡检在跑"
       (watchdog 扫描 / Trigger 二筛 / 投机执行全在巡检轮里,
        `app/tasks/runner.py:run_due_tasks` 是它们**唯一**的生效点)。
       ⇒ 管理页把四个开关全打开而巡检没跑 ⇒ 面板给的是**假承诺**。
       ⇒ 快照必须**说真话**: 巡检没跑就说没跑, 并说清"哪个机制因此不会生效"。
  2. 为什么"巡检在跑"要拆成三个字段, 而不是合成一个布尔?
     → `scheduler_enabled`（配置层：该跑吗）/ `loop_alive`（进程层：真在跑吗）
       / `running`（两者皆真）。合成一个布尔会丢掉"该跑但没跑"这个**故障形态**
       —— 那恰恰是最该被看见的那种。
  3. 为什么心跳只在**有机制开启时**落盘?
     → 本批纪律: 四个开关默认值全 False, 且**开关关闭时行为与现状逐字一致**
       (连日志行数都不多) ⇒ 开关全关时落心跳就是新增写入 ⇒ 违反纪律。
       ⇒ 代价是"全关期间的巡检不落时间戳" —— 这是**如实**的: 那些轮次里
         没有任何机制在跑, 对观测没有信息量; 真要看, 面板会显示"未开启"。
  4. 为什么心跳存 app_settings 表而不是另开一张表?
     → 见 `app/settings_store.py` 的说明: 表已存在、读写口径同源、不新增
       schema 变更; 内部键带 `internal.` 前缀 ⇒ 用户接口看不见它们。

运行方式: 无独立入口; 由 app/tasks/runner.py（落心跳）、app/main.py（标记
          协程存活）、app/api/autonomy.py（读快照）调用。
"""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

#: 心跳键（内部键 ⇒ 存 app_settings 表, 用户接口看不见）
HEARTBEAT_KEY = "internal.patrol.last_round"

#: 进程内标志: 常驻巡检协程是否活着。
#:
#: ⚠️ 进程内状态 = **单进程语义**（spec §9 已知限制: 不上多 worker）。
#:   多进程部署时这个标志只反映**本进程** ⇒ 面板可能说"巡检没在跑",
#:   而另一个进程其实在跑 ⇒ 那时必须换 DB 级租约（本批不做）。
_LOOP_ALIVE = False


def mark_loop_alive() -> None:
    """常驻巡检协程起来了（由 app/main.py 的调度循环调用）。"""
    global _LOOP_ALIVE
    _LOOP_ALIVE = True


def mark_loop_stopped() -> None:
    """常驻巡检协程退出了（协程结束/被取消时调用）。"""
    global _LOOP_ALIVE
    _LOOP_ALIVE = False


def loop_alive() -> bool:
    """本进程的常驻巡检协程此刻是否活着。"""
    return _LOOP_ALIVE


def any_switch_enabled() -> bool:
    """四个 super-agent 开关里有没有开着的。

    ⚠️ 走 `get_all_switches`（一次查询）而不是逐个 `is_switch_enabled` ——
       后者各自带 5s TTL 缓存, 四个开关就是四份可能不一致的快照。
    """
    from app import settings_store

    try:
        return any(settings_store.get_all_switches().values())
    except Exception as exc:  # noqa: BLE001 - 观测层不该炸（降级不崩但吭声）
        logger.warning("[patrol] 读开关快照失败: %s: %s", type(exc).__name__, exc)
        return False


def record_round(*, produced: bool, detail: dict[str, Any] | None = None) -> bool:
    """落一条巡检心跳。返回 True = 真落了。

    ⚠️ **开关全关 ⇒ 不落盘**（见设计思路 3）: 本批纪律要求"开关关闭时
      行为与现状逐字一致", 多一行写入就是多一行差异。
    ⚠️ 落盘失败**不抛**: 心跳是观测, 巡检轮是业务 ⇒ 观测失败不许把
      业务轮次带崩（与项目降级哲学一致）。
    """
    if not any_switch_enabled():
        return False
    from app import settings_store

    payload = {
        "at": _now_iso(),
        "produced": bool(produced),
        "detail": dict(detail or {}),
    }
    try:
        ok = settings_store.set_internal_value(
            HEARTBEAT_KEY, json.dumps(payload, ensure_ascii=False, default=str)
        )
    except Exception as exc:  # noqa: BLE001 - 观测失败不炸业务
        logger.warning("[patrol] 巡检心跳落盘失败: %s: %s", type(exc).__name__, exc)
        return False
    return ok


def last_round() -> dict[str, Any]:
    """读上一条心跳。取不到 ⇒ 空字典（不是 None —— 调用方只判有没有）。"""
    from app import settings_store

    try:
        raw = settings_store.get_internal_value(HEARTBEAT_KEY)
    except Exception as exc:  # noqa: BLE001 - 读不到就是读不到（降级）
        logger.warning("[patrol] 读巡检心跳失败: %s: %s", type(exc).__name__, exc)
        return {}
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def status() -> dict[str, Any]:
    """巡检状态快照（autonomy 端点的 patrol 段）。

    字段口径:
      · `running`          —— 此刻巡检是否真在跑（配置开 **且** 协程活着）
      · `last_patrol_at`   —— 上次**落过心跳**的巡检时间（全关期间不落盘）
      · `last_patrol_produced` —— 上次巡检有没有产出（None = 从没落过心跳）
      · `blockers`         —— 机制为什么不会生效（空数组 = 前置满足）
    """
    from app import settings_store
    from app.config import settings

    switches = settings_store.get_all_switches()
    switches_on = sorted(key for key, value in switches.items() if value)
    scheduler_enabled = bool(settings.TASK_SCHEDULER_ENABLED)
    alive = loop_alive()
    running = scheduler_enabled and alive

    blockers: list[str] = []
    if switches_on and not running:
        blockers.append(
            "巡检未运行: super-agent 机制的共同前置是「巡检在跑」"
            "（TASK_SCHEDULER_ENABLED 未开或调度协程未运行）"
            "⇒ 已开启的机制不会生效"
        )

    heartbeat = last_round()
    return {
        "scheduler_enabled": scheduler_enabled,
        "loop_alive": alive,
        "running": running,
        "last_patrol_at": heartbeat.get("at") or None,
        "last_patrol_produced": heartbeat.get("produced") if heartbeat else None,
        "last_patrol_detail": heartbeat.get("detail") or {},
        "switches_on": switches_on,
        "blockers": blockers,
        "degraded": False,
    }


def _now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()
