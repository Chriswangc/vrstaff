"""
============================================================
模块名: autonomy.py
作用: 「自主运行」观测端点 —— Watchdog 事件流 / Trigger 过滤漏斗 /
      投机任务列表 / 机制开关 / **巡检状态**的汇总读侧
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
    from app.tasks import trigger_inbox

    return {"funnel": trigger_inbox.funnel_counts(), "degraded": False}


def _speculative_tasks(limit: int = 20) -> dict:
    from app.agents import speculative
    from app.tasks import repo
    from app.tasks.state_machine import TaskStatus

    repo.ensure_schema()
    tasks = repo.list_tasks(source="speculative", limit=limit)
    active = {
        TaskStatus.PENDING.value,
        TaskStatus.PLANNING.value,
        TaskStatus.PLANNED.value,
        TaskStatus.EXECUTING.value,
        TaskStatus.WAITING_APPROVAL.value,
        TaskStatus.VERIFYING.value,
    }
    # ⭐ B0-3: 判据计数(命中/未命中) + 实际建出来的条数。
    #   「建了多少」从**任务表**数(真事实); 「判据怎么说」从计数读
    #   (判据每被调用一次就记一次) ⇒ 两个数**口径不同, 不互相顶替**。
    counters = speculative.judge_counters()
    hit = int(counters.get("judge_hit") or 0)
    miss = int(counters.get("judge_miss") or 0)
    judged = hit + miss
    return {
        "tasks": [
            {
                "task_id": t.get("task_id"),
                "title": t.get("title"),
                "status": t.get("status"),
                "employee_id": t.get("employee_id"),
                "conversation_id": t.get("conversation_id"),
                "created_at": t.get("created_at"),
                "is_active": (t.get("status") or "") in active,
            }
            for t in tasks
        ],
        "counters": {
            "created_total": repo.count_tasks(source="speculative"),
            "judge_hit": hit,
            "judge_miss": miss,
            # None = 判据**一次都没被调用过** ⇒ 命中率未知(不是 0%)
            "judge_hit_rate": (hit / judged) if judged else None,
        },
        # ⭐ B0-3 占位: 投机结果的**交付链**(对话里以引用形式并入答案)尚未实现
        #   ⇒ 引用数是**未知**, 不是 0 —— 说成 0 就是谎报。
        "delivery": {
            "implemented": False,
            "referenced_count": None,
            "note": "投机结果的交付链尚未实现 ⇒ 引用数未知(不是 0)",
        },
        # ⭐ B3: 只读预跑可用性(事实)。投机闸门只放行 READ 档动作, 而 risk 是
        #   server 级的 ⇒ 员工名下没有 READ 档 server 时, 投机任务拿到的每个
        #   工具都会被 DENY ⇒ 面板必须能说清"它在跑, 但跑不出东西"。
        "read_policy": speculative.speculative_read_policy(),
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


@router.get("/autonomy")
def autonomy_snapshot(
    _: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """自主运行快照(观测页「自主运行」面板数据源)。

    恒 200: 每源独立 degraded —— 单源失败在 body 里说真话, 不用状态码
    把整页打成错误(健康语义分界线: 本端点的答案不是二元的)。
    """
    watchdog: dict = {"events": [], "degraded": True}
    trigger: dict = {"funnel": {}, "degraded": True}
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
