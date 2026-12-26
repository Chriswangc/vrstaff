"""
================================================================
模块名: app/agent/validation/scope.py
作用: 动作 scope 适配与工具→契约动作解析（动作闸 / 复核 / ActionBus 共用）
级别: L4 · 智能体层（验证系统公共适配）
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.6.2 / S4
================================================================

设计思路:
  1. ⭐ 动作前领域闸（`action_gate`）、执行后复核（`post_check`）与
     `ActionBus` 都需要同一套「scope → 对象引用 → L1 行/状态」「工具名 →
     契约动作 id」映射；此前三处各写一份，语义容易漂移。
  2. 领域无关：scope 标签与字段名来自契约（equipment / work_order / alarm），
     不写任何具体包术语。
  3. `conversation:` 伪任务前缀只在这里定义一次（`is_conversation_task`）。

运行方式:
  from app.agent.validation import scope
  ref = scope.resolve_subject_ref("equipment", {"asset_no": "EQ-0001"})
  row = scope.load_scope_row("equipment", {"asset_no": "EQ-0001"})
================================================================
"""

from __future__ import annotations

import json
import logging
from typing import Any, Mapping

logger = logging.getLogger(__name__)

#: 会话作用域动作的归属 id 前缀（`conversation:<会话 id>`，不是真任务）
CONVERSATION_TASK_PREFIX = "conversation:"


def is_conversation_task(task_id: str | None) -> bool:
    """归属 id 是会话伪 id（`conversation:` 前缀）⇒ 不参与任务级联。"""
    return str(task_id or "").startswith(CONVERSATION_TASK_PREFIX)


def _parse_result(result_text: str) -> dict[str, Any]:
    try:
        data = json.loads(result_text or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def resolve_subject_ref(
    scope: str, params: Mapping[str, Any], result_text: str = ""
) -> str:
    """从动作参数（必要时回退到执行结果）解析目标对象引用；解析不到返回空串。"""
    if scope == "equipment":
        return str(params.get("asset_no") or params.get("device_ref") or "")
    if scope == "work_order":
        ref = params.get("work_order_id") or params.get("id")
        if ref is None and result_text:
            payload = _parse_result(result_text)
            ref = payload.get("work_order_id") or payload.get("id")
        return "" if ref is None else str(ref)
    if scope == "alarm":
        ref = params.get("alarm_id") or params.get("id")
        if ref is None and result_text:
            payload = _parse_result(result_text)
            ref = payload.get("alarm_id") or payload.get("id")
        return "" if ref is None else str(ref)
    return ""


def load_scope_row(
    scope: str, params: Mapping[str, Any], result_text: str = ""
) -> dict[str, Any] | None:
    """按 scope 从 L1 读取目标对象当前行；读不到 / 异常 ⇒ None（不填 0）。"""
    ref = resolve_subject_ref(scope, params, result_text)
    if not ref:
        return None
    try:
        from app.data import db
    except Exception:  # noqa: BLE001 - 数据层不可用 ⇒ 缺值
        return None
    try:
        if scope == "equipment":
            row = db.get_device_state(ref)
            return dict(row) if row else None
        if scope == "work_order":
            row = db.get_work_order(int(ref))
            if not row:
                return None
            out = dict(row)
            out["state"] = row.get("status")
            return out
        if scope == "alarm":
            row = db.get_alarm(int(ref))
            if not row:
                return None
            out = dict(row)
            out["state"] = row.get("status")
            return out
    except Exception as exc:  # noqa: BLE001 - 缺值交给调用方处理
        logger.debug(
            "[scope] 读取对象失败 scope=%s ref=%s: %s: %s",
            scope,
            ref,
            type(exc).__name__,
            exc,
        )
        return None
    return None


def load_scope_values(scope: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """动作前取值：对象状态 + 观测值（设备含最新测点读数）；读不到 ⇒ 空。"""
    values: dict[str, Any] = {}
    row = load_scope_row(scope, params)
    if row:
        if scope == "equipment":
            values["state"] = row.get("state")
        else:
            values.update(row)
    if scope == "equipment":
        ref = resolve_subject_ref(scope, params)
        if ref:
            try:
                from app.data import db

                values.update(db.latest_equipment_values(ref) or {})
            except Exception as exc:  # noqa: BLE001 - 缺值交给规则层 fail-closed
                logger.debug(
                    "[scope] 读取观测值失败 ref=%s: %s: %s", ref, type(exc).__name__, exc
                )
    return values


def load_actual_state(
    scope: str, params: Mapping[str, Any], result_text: str = ""
) -> tuple[bool, Any]:
    """执行后复核用：返回 `(读到了没有, 实际状态)`。"""
    row = load_scope_row(scope, params, result_text)
    if row is None:
        return False, None
    return True, row.get("state")


def contract_action_for_tool(pack: Any, tool_name: str) -> str:
    """由工具名找到其声明的本体动作 id（工具声明缺 action / 找不到 ⇒ 空串）。"""
    if pack is None or not tool_name:
        return ""
    for srv in getattr(pack, "mcp_servers", ()) or ():
        tmap = getattr(srv, "tool_map", {}) or {}
        decl = tmap.get(tool_name)
        if decl is None:
            for name, d in tmap.items():
                if tool_name == name or tool_name.endswith(f"_{name}"):
                    decl = d
                    break
        if decl is not None:
            return str(getattr(decl, "action", "") or "")
    return ""
