"""
================================================================
模块名: app/tasks/office.py
作用: 虚拟办公室的「工作态」推导 —— **纯函数**, 不碰 DB, 不调 LLM
级别: 数字员工 · 办公室视图 (只读派生层)
对应 SPEC: 虚拟办公室实施计划 §目标架构 (1)
对应测试: tests/test_office_derivation.py

设计思路:
  1. ⭐ 为什么单独一个模块, 而不是写在 API 层?
     → 与 app/tasks/handoff.py / app/graph/escalation.py 同款分层:
       **推导是纯函数, SQL 在 repo**。API 层手写 `SELECT ... FROM tasks`
       等于给表的契约造第二份副本(见 api/tasks.py:443-446 的注释),
       改列名时它会静默失效。
     → 而且"四态怎么算"是**判据**, 判据必须能被独立测试: 不能测一个
       需要起 HTTP 客户端才能验的东西。

  2. ⭐ 四态为什么是「执行中 / 等审批 / 排队待跑 / 空闲」而不是 busy/idle?
     → busy 的判据是"存在非终态任务"(repo.employee_task_stats), 但
       WAITING_APPROVAL 也满足这个条件 —— 那个员工其实**什么都没在做**,
       他只是被审批闸挡住了。把他标成"工作中"是本仓库反复警告的
       "降级把故障伪装成正常"的同族错误: 用户以为系统在自动推进,
       实际它在等人批。
     → 所以 WAITING_APPROVAL 必须是**独立的一态**, 且在界面上
       长成"卡住了"的样子(琥珀脉冲), 不是"在忙"的样子。

  3. ⭐⭐ 为什么 `waiting_approval_count` 是**独立计数**, 不被主状态吞掉?
     → 一个员工完全可能同时有一个任务在执行、另一个卡在等人批。
       如果只留一个状态, 这两件事里必然丢一件:
         · 把"等审批"排前面 → 丢掉"他还在动"(扫动动画消失)
         · 把"执行中"排前面 → 丢掉"他卡住了"(等审批信息消失)
       所以判定结果返回**两个值**: 主状态回答"在不在动",
       独立计数回答"有没有卡住"。界面把后者画成一枚独立徽标。

  4. ⚠️ 终态集**不在这里另写一份**: 从 state_machine.TERMINAL_STATES 取。
     四态分组是**状态机之外的第二份状态名单**, 于是必须有一条锚点一致性
     守卫(见 tests/test_office_derivation.py):
     分组 ∪ 终态集 == 全部 TaskStatus。状态机新增一个状态而忘了归类,
     守卫立刻变红 —— 而不是等到界面上有人显示成"空闲"。

  5. ⭐ 为什么认不出的状态会让整个工作态变成 UNKNOWN 而不是"忽略它"?
     → "忽略它"的后果是: 员工明明有一个进行中的任务, 界面上却显示"空闲" ——
       这正是本模块存在的目的(让忙闲可见)被自己破坏。
       而 UNKNOWN 会让界面显示"状态未知", 用户知道**这里有东西不对**。
       宁可吵, 不可静默。

LangChain/LangGraph 抽象映射:
  - 本模块与 LangGraph 无耦合: 它只认识任务状态字符串
================================================================
"""

from __future__ import annotations

from app.tasks.state_machine import TERMINAL_STATES, TaskStatus, normalize_status

# ============================================================
# 工作态取值
# ============================================================
# ⭐ 这些是**状态值**, 不是展示文案 —— 前端负责把状态值映射成中文名与颜色
#   (与 stores/workforce.ts 里 STATUS_LABELS 的既有纪律一致:
#    "状态机的取值是内核契约, 但'徽标长什么样'是展示层的事")。

#: 执行中 —— 真的在推进
WORK_STATE_RUNNING = "running"
#: 等审批 —— 卡在审批闸上, **等人批** (不是"在忙")
WORK_STATE_AWAITING_APPROVAL = "awaiting_approval"
#: 排队待跑 —— 有活但还没开工
WORK_STATE_QUEUED = "queued"
#: 空闲 —— 没有任何非终态任务
WORK_STATE_IDLE = "idle"
#: 状态未知 —— 判据本身不可信(认不出的状态 / 上游降级)
#: ⭐ 它存在的唯一理由: 让"算不出来"与"算出来是空闲"在界面上**可区分**。
WORK_STATE_UNKNOWN = "unknown"

#: 任务状态 → 工作态的分组。
#: ⚠️ 这是状态机之外的第二份状态名单 → 必须有锚点一致性守卫盯着。
WORK_STATE_GROUPS: dict[str, frozenset[str]] = {
    WORK_STATE_RUNNING: frozenset(
        {
            TaskStatus.EXECUTING.value,
            TaskStatus.PLANNING.value,
            TaskStatus.VERIFYING.value,
        }
    ),
    WORK_STATE_AWAITING_APPROVAL: frozenset({TaskStatus.WAITING_APPROVAL.value}),
    WORK_STATE_QUEUED: frozenset({TaskStatus.PENDING.value, TaskStatus.PLANNED.value}),
}

#: 主状态优先级 —— **从高到低**。先命中谁就是主状态。
#: ⭐ 顺序即语义: "真的在动" > "卡着等人" > "排着队"。
WORK_STATE_PRIORITY: tuple[str, ...] = (
    WORK_STATE_RUNNING,
    WORK_STATE_AWAITING_APPROVAL,
    WORK_STATE_QUEUED,
)

#: 状态 → 所属分组的反查表(推导时用, 避免每次线性扫)。
_STATUS_TO_GROUP: dict[str, str] = {
    status: group for group, statuses in WORK_STATE_GROUPS.items() for status in statuses
}

#: 终态集(从状态机取, 不另写一份)。
_TERMINAL_VALUES = frozenset(s.value for s in TERMINAL_STATES)


def _classify_status(raw: object) -> tuple[str | None, bool]:
    """单个任务状态 → (工作态分组, 是否"认不出")。

    ⭐⭐ 这是**判据本身** —— 只有这一处知道"哪些状态算在跑、哪些算等审批、
      哪些算排队、哪些算终态"。两个入口(按任务行推导 / 按聚合条数推导)
      都走它 ⇒ 规则只写一处(设计思路 2/4/5 的落点)。

    Returns:
        (group, unclassified)
        group ∈ {running, awaiting_approval, queued} 或 None(终态)
        unclassified=True ⇒ 状态认不出(或是**非终态却没归类**)
    """
    status = normalize_status(raw)
    if status is None:
        # ⚠️ 认不出的状态值 —— 不猜, 不忽略 (见设计思路 5)
        return None, True
    if status.value in _TERMINAL_VALUES:
        # 终态不参与忙闲判定
        return None, False
    group = _STATUS_TO_GROUP.get(status.value)
    if group is None:
        # 非终态却没归类 —— 说明状态机新增了状态而这里没跟上
        return None, True
    return group, False


def _state_from_groups(hit_groups: set[str], waiting: int, unclassified: bool) -> tuple[str, int]:
    """分组命中集 → (work_state, waiting_approval_count)。**主状态优先级在这里**。"""
    if unclassified:
        return WORK_STATE_UNKNOWN, waiting
    for state in WORK_STATE_PRIORITY:
        if state in hit_groups:
            return state, waiting
    return WORK_STATE_IDLE, waiting


def derive_work_state(tasks: list[dict]) -> tuple[str, int]:
    """→ (work_state, waiting_approval_count)

    ⭐ 返回**两个**值, 因为"在不在动"与"有没有卡住"是两个独立事实,
       一个状态值表达不了(见设计思路 3)。

    Args:
        tasks: 任务 dict 列表。只需要每个 dict 有 "status" 字段;
               其余字段不参与判定。

    Returns:
        (work_state, waiting_approval_count)
        work_state ∈ {running, awaiting_approval, queued, idle, unknown}
        waiting_approval_count = 处于 WAITING_APPROVAL 的任务数
    """
    hit_groups: set[str] = set()
    waiting = 0
    unclassified = False

    for task in tasks:
        group, bad = _classify_status(task.get("status"))
        if bad:
            unclassified = True
            continue
        if group is None:
            continue  # 终态
        hit_groups.add(group)
        if normalize_status(task.get("status")) is TaskStatus.WAITING_APPROVAL:
            waiting += 1

    return _state_from_groups(hit_groups, waiting, unclassified)


def derive_work_state_from_counts(counts: dict[str, int]) -> tuple[str, int]:
    """→ (work_state, waiting_approval_count)，输入是**原始状态 → 条数**。

    ⭐⭐⭐ 2026-10-31 批次 8-U 新增: 与 derive_work_state **共用同一套判据**。

    为什么要有第二个入口:
      名册(``/api/employees``)拿不到任务**行**, 只拿得到**聚合计数**
      (repo.employee_status_counts) —— 名册要的是"这个人现在在干什么",
      而那个答案与办公室页的 work_state 是**同一件事**。
      ⇒ 两边各写一套推导 = 两份规则 = 迟早漂(8-U 实测: 名册把"等审批"
        的人算成"在忙", 办公室页却写着"等审批" ⇒ 界面自相矛盾)。

    ⚠️ 计数里的状态名必须是**原始状态值** —— "状态 → 分组"的映射只在
      _classify_status 里有一份(见 WORK_STATE_GROUPS 的注释)。
    """
    hit_groups: set[str] = set()
    waiting = 0
    unclassified = False

    for raw, n in counts.items():
        group, bad = _classify_status(raw)
        if bad:
            unclassified = True
            continue
        if group is None:
            continue  # 终态
        hit_groups.add(group)
        if normalize_status(raw) is TaskStatus.WAITING_APPROVAL:
            waiting += n

    return _state_from_groups(hit_groups, waiting, unclassified)


def _is_terminal(raw: object) -> bool:
    """原始状态值是否属于终态。

    ⭐ 为什么必须走 normalize_status, 不能直接拿字符串比:
       DB 里存的是大写状态值, 但"脏状态名"(旧库残留 / 人工改库)可能是
       小写或带空格。derive_work_state 走的是 normalize_status —— 如果这里
       直接比字符串, 同一条数据就会得到**矛盾**的结论:
       主状态说"空闲", 卡片却把一个早已完成的任务显示成"在办"。
       同一个模块里的两个函数对同一份数据各说各话, 比算错更糟。
    """
    status = normalize_status(raw)
    return status is not None and status.value in _TERMINAL_VALUES


def pick_current_task(tasks: list[dict]) -> dict | None:
    """当前任务 = 最近有更新的那个非终态任务。找不到返回 None。

    ⭐ 为什么按 updated_at 而不是 created_at: 用户关心的是"他**现在**在干哪件事",
       而不是"哪件事派得早"。一个派了两小时的老任务若刚被推进过,
       它才是这个人此刻的工作面。

    ⚠️ updated_at 缺失时退到 created_at; 两者都缺时退到列表顺序
       (调用方给的是已排序列表, 所以"最后一个"就是最新的)。
    """
    candidates = [t for t in tasks if not _is_terminal(t.get("status"))]
    if not candidates:
        return None

    def sort_key(t: dict) -> tuple[str, str, str]:
        return (
            str(t.get("updated_at") or ""),
            str(t.get("created_at") or ""),
            str(t.get("task_id") or ""),
        )

    return max(candidates, key=sort_key)


def count_by_status(tasks: list[dict]) -> dict[str, int]:
    """按任务状态计数(给详情端点用)。认不出的状态归到原样字符串键下,
    不丢 —— 计数器的职责是"如实数一遍", 不是"分类"。"""
    out: dict[str, int] = {}
    for t in tasks:
        raw = str(t.get("status") or "")
        if not raw:
            continue
        out[raw] = out.get(raw, 0) + 1
    return out
