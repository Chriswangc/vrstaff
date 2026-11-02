"""
================================================================
模块名: app/tasks/display.py
作用: 把任务账本里的**原始标识**翻译成"人能读懂的名字"
级别: 数字员工重构 Slice 6 (2026-10-30 批次 8-N)
对应测试: tests/tasks/test_display_names.py
================================================================

设计思路:
  1. 为什么需要这一层?
     → 账本里存的是**标识**: user_xxx / admin / user:user_xxx / employee:hr。
       这些是机器标识, 不是人话。直接摆到界面上, 读者看到的是
       "user_a1b2c3d4e5f6" —— 认不出是谁, 也读不出这是谁干的。
       同表里"状态"列已经翻成中文了, "发起人"列却是裸 id ⇒ 同一张表两个口径。

  2. 为什么解析放**后端**而不是前端?
     → 前端没有用户表, 拿不到 id → 名字的映射; 要么把整张用户表塞给
       前端(权限泄漏 + 数据冗余), 要么让前端每个页面各查一次。
       后端本来就要拼响应, 在拼的时候顺手把名字带上, 一次到位。

  3. ⚠⭐ "解析不出来"与"解析出来是空"必须可区分:
     → 解析不出来的引用**不进映射**, 调用方据此回落到原始值。
       界面显示原始 id 是"诚实但难读"; 显示一个编出来的名字是"好读但撒谎"。
       宁可难读, 不可撒谎。

  4. ⚠ 保留标识(system / queue / unknown)不是"某个 id":
     → 它们是**非人类行为体**。翻译它们等于给一个系统起个人名,
       所以只做**直译**(系统 / 队列 / 未知), 不去 users 表里找。
================================================================
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 非人类行为体的保留标识 → 直译。
#:
#: ⚠ 这些**不是** id, 去用户表里找它们是徒劳(也危险: 万一某个人的
#:   username 恰好叫 "system", 就会把一个人显示成"系统")。
RESERVED_ACTOR_LABELS: dict[str, str] = {
    "system": "系统",
    "queue": "队列",
    "unknown": "未知",
}

#: actor 字段的前缀 → 命名空间。
#:   "user:<id|username>"   —— 人类, 去 users 表解析
#:   "employee:<employee_id>" —— 数字员工, 去员工名册解析
_USER_PREFIX = "user:"
_EMPLOYEE_PREFIX = "employee:"


def _employee_display_names() -> dict[str, str]:
    """employee_id → 员工显示名。名册读不到时降级成空映射(不抛)。"""
    try:
        from app.domain.employees import load_employees

        return {eid: spec.display_name for eid, spec in load_employees().items()}
    except Exception as exc:  # noqa: BLE001 - 名册读不到不该让整个账本 500
        logger.warning(
            "[display] 员工名册读取失败, employee actor 退回原始值: %s: %s",
            type(exc).__name__,
            exc,
        )
        return {}


def resolve_actor_names(refs: list[str]) -> dict[str, str]:
    """一批原始 actor 引用 → {引用: 显示名}。

    只返回**真的认出来了**的那些引用; 认不出来的压根不进映射。

    Args:
        refs: 原始引用, 混合三种形态:
            · 裸 user_id / username  (requested_by / approved_by / decided_by)
            · "user:<id|username>"    (状态流转里的操作者)
            · "employee:<employee_id>"(转交时的数字员工)
            · "system" / "queue" / "unknown" (非人类行为体)

    Returns:
        {原始引用: 显示名}。**没认出来的 key 不存在** —— 调用方必须
        拿 `map.get(ref)` 并回落到原始值, 不能假设每个 key 都在。
    """
    out: dict[str, str] = {}
    if not refs:
        return out

    # (原始引用, 拿去查的键) —— 两者不同的只有 "user:" 前缀那一种
    user_pairs: list[tuple[str, str]] = []
    employee_refs: list[str] = []

    for ref in refs:
        if not ref:
            continue
        if ref in RESERVED_ACTOR_LABELS:
            out[ref] = RESERVED_ACTOR_LABELS[ref]
        elif ref.startswith(_EMPLOYEE_PREFIX):
            employee_refs.append(ref)
        elif ref.startswith(_USER_PREFIX):
            user_pairs.append((ref, ref[len(_USER_PREFIX) :]))
        else:
            # 裸引用: 可能是 user_id, 也可能是 username —— 两种都试
            # (见 app/auth/user_repo.py::resolve_user_display_names)
            user_pairs.append((ref, ref))

    if user_pairs:
        from app.auth.user_repo import resolve_user_display_names

        try:
            resolved = resolve_user_display_names([value for _, value in user_pairs])
        except Exception as exc:  # noqa: BLE001 - 用户表读不到不该让账本 500
            logger.warning(
                "[display] 用户表读取失败, 用户 actor 退回原始值: %s: %s",
                type(exc).__name__,
                exc,
            )
            resolved = {}
        for original, value in user_pairs:
            name = resolved.get(value)
            if name:
                out[original] = name

    if employee_refs:
        names = _employee_display_names()
        for ref in employee_refs:
            eid = ref[len(_EMPLOYEE_PREFIX) :]
            display = names.get(eid)
            if display:
                out[ref] = display

    return out
