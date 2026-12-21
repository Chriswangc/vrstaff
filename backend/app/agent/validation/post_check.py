"""
================================================================
模块名: app/agent/validation/post_check.py
作用: 执行后复核（比对契约 `effects` 与实际状态，写 `ops.verification_events`）
级别: L4 · 智能体层（验证系统第三处）
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.6.2 / S4
================================================================

设计思路:
  1. ⭐ 动作执行成功后读回**真实状态**（设备 `ops.device_state` / 工单 /
     报警），与契约动作声明的 `effects`（如 `equipment.state: maintenance`）
     比对，结论落 `ops.verification_events`（复核证据真相源）。
  2. verdict 四值：
     · `ok`        期望 = 实际
     · `mismatch`  期望 ≠ 实际（→ 升级任务 FAILED + 动作标 verification: failed）
     · `unverified` 读不到实际状态（不冒充通过）
     · `skipped`   动作没有状态类后置条件（无可复核项）
  3. ⭐ 崩溃恢复：进程若在「执行后 / 复核前」退出，下次巡检调用
     `reconcile_verifications()` 按幂等键补跑复核（只读状态 + 写事件，
     **不重复执行副作用**）；已存在事件的动作不会重复写。
  4. 领域无关：动作 id / scope / 后置条件全部来自契约。

运行方式:
  from app.agent.validation import post_check
  r = post_check.run_post_check("shutdown_for_maintenance", action_row_id=12,
                                task_id="t1", params={"asset_no": "EQ-0001"})
================================================================
"""

from __future__ import annotations

import json
import logging
from typing import Any, Mapping

from app.storage import dbx

logger = logging.getLogger(__name__)

VERDICT_OK = "ok"
VERDICT_MISMATCH = "mismatch"
VERDICT_UNVERIFIED = "unverified"
VERDICT_SKIPPED = "skipped"

VERIFICATION_FAILED_TAG = "verification: failed"


# ============================================================
# 事件表读写
# ============================================================


def record_verification_event(
    *,
    task_id: str = "",
    action_id: str = "",
    expected: Mapping[str, Any] | None = None,
    actual: Mapping[str, Any] | None = None,
    verdict: str = VERDICT_SKIPPED,
) -> int:
    """写一条复核事件（`ops.verification_events`），返回事件 id。"""
    conn = dbx.connect()
    try:
        cur = conn.execute(
            "INSERT INTO ops.verification_events(task_id, action_id, expected, actual, verdict) "
            "VALUES (?, ?, ?, ?, ?) RETURNING id",
            (
                str(task_id or ""),
                str(action_id or ""),
                json.dumps(dict(expected or {}), ensure_ascii=False, default=str),
                json.dumps(dict(actual or {}), ensure_ascii=False, default=str),
                str(verdict or VERDICT_SKIPPED),
            ),
        )
        row = cur.fetchone()
        conn.commit()
        return int(row["id"] if row is not None else 0)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _event_row(row: Any) -> dict[str, Any]:
    out = {}
    for key in ("id", "task_id", "action_id", "expected", "actual", "verdict", "at"):
        value = row[key] if key in row.keys() else None
        if key == "at" and value is not None and hasattr(value, "isoformat"):
            value = value.isoformat()
        out[key] = value
    return out


def latest_verification(action_id: str | int) -> dict[str, Any] | None:
    """取某动作最新一条复核事件（没有返回 None）。"""
    conn = dbx.connect()
    try:
        cur = conn.execute(
            "SELECT id, task_id, action_id, expected, actual, verdict, at "
            "FROM ops.verification_events WHERE action_id = ? ORDER BY id DESC LIMIT 1",
            (str(action_id),),
        )
        row = cur.fetchone()
        return _event_row(row) if row is not None else None
    finally:
        conn.close()


def list_verifications(
    *, task_id: str | None = None, action_id: str | int | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if task_id:
        clauses.append("task_id = ?")
        params.append(task_id)
    if action_id is not None:
        clauses.append("action_id = ?")
        params.append(str(action_id))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(int(limit))
    conn = dbx.connect()
    try:
        cur = conn.execute(
            "SELECT id, task_id, action_id, expected, actual, verdict, at "
            f"FROM ops.verification_events{where} ORDER BY id DESC LIMIT ?",
            params,
        )
        return [_event_row(r) for r in cur.fetchall()]
    finally:
        conn.close()


# ============================================================
# 实际状态读取
# ============================================================


def _parse_result(result_text: str) -> dict[str, Any]:
    try:
        data = json.loads(result_text or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _actual_state(
    scope: str, params: Mapping[str, Any], result_text: str = ""
) -> tuple[bool, Any]:
    """返回 `(读到了没有, 实际状态)`。"""
    from app.data import db

    try:
        if scope == "equipment":
            asset_no = params.get("asset_no") or params.get("device_ref")
            if not asset_no:
                return False, None
            row = db.get_device_state(str(asset_no))
            return (True, row.get("state")) if row else (False, None)
        if scope == "work_order":
            wid = params.get("work_order_id") or params.get("id")
            if wid is None:
                payload = _parse_result(result_text)
                wid = payload.get("work_order_id") or payload.get("id")
            if wid is None:
                return False, None
            row = db.get_work_order(int(wid))
            return (True, row.get("status")) if row else (False, None)
        if scope == "alarm":
            aid = params.get("alarm_id") or params.get("id")
            if aid is None:
                payload = _parse_result(result_text)
                aid = payload.get("alarm_id") or payload.get("id")
            if aid is None:
                return False, None
            row = db.get_alarm(int(aid))
            return (True, row.get("status")) if row else (False, None)
    except Exception as exc:  # noqa: BLE001 - 读不到 ⇒ unverified（不冒充通过）
        logger.warning("[post_check] 读实际状态失败 scope=%s: %s: %s", scope, type(exc).__name__, exc)
        return False, None
    return False, None


# ============================================================
# 复核主入口
# ============================================================


def _resolve_contract(*, contract: Any = None, pack: Any = None, pack_root: Any = None):
    from app.agent.validation.action_gate import resolve_contract

    return resolve_contract(contract=contract, pack=pack, pack_root=pack_root)


def run_post_check(
    action_id: str,
    *,
    action_row_id: int | None = None,
    task_id: str = "",
    params: Mapping[str, Any] | None = None,
    result_text: str = "",
    contract: Any = None,
    pack: Any = None,
    pack_root: Any = None,
    record: bool = True,
) -> dict[str, Any]:
    """执行后复核：比对契约 `effects` 与实际状态，落 `ops.verification_events`。"""
    loaded = _resolve_contract(contract=contract, pack=pack, pack_root=pack_root)
    action = loaded.action(action_id) if loaded is not None and action_id else None
    if action is None:
        payload: dict[str, Any] = {
            "verdict": VERDICT_SKIPPED,
            "reason": "动作未在契约中声明，无可复核后置条件",
            "expected": {},
            "actual": {},
            "event_id": None,
        }
        if record and action_row_id is not None:
            payload["event_id"] = record_verification_event(
                task_id=task_id,
                action_id=str(action_row_id),
                expected={},
                actual={},
                verdict=VERDICT_SKIPPED,
            )
        return payload

    effects = dict(action.effects or {})
    expected_key = f"{action.scope}.state"
    if expected_key not in effects:
        payload = {
            "verdict": VERDICT_SKIPPED,
            "reason": "动作没有状态类后置条件",
            "expected": effects,
            "actual": {},
            "event_id": None,
            "action_id": action.id,
        }
        if record and action_row_id is not None:
            payload["event_id"] = record_verification_event(
                task_id=task_id,
                action_id=str(action_row_id),
                expected=effects,
                actual={},
                verdict=VERDICT_SKIPPED,
            )
        return payload

    expected_state = effects[expected_key]
    found, actual_state = _actual_state(action.scope, params or {}, result_text)
    if not found:
        verdict = VERDICT_UNVERIFIED
    elif str(actual_state) == str(expected_state):
        verdict = VERDICT_OK
    else:
        verdict = VERDICT_MISMATCH
    expected = {expected_key: expected_state}
    actual = {expected_key: actual_state}

    event_id = None
    if record and action_row_id is not None:
        event_id = record_verification_event(
            task_id=task_id,
            action_id=str(action_row_id),
            expected=expected,
            actual=actual,
            verdict=verdict,
        )
    payload = {
        "verdict": verdict,
        "reason": "",
        "expected": expected,
        "actual": actual,
        "event_id": event_id,
        "action_id": action.id,
    }
    if verdict == VERDICT_MISMATCH:
        payload["reason"] = VERIFICATION_FAILED_TAG
        if task_id and not task_id.startswith("conversation:"):
            escalate_task(task_id, f"{VERIFICATION_FAILED_TAG}: {action.id} expected={expected} actual={actual}")
    return payload


def escalate_task(task_id: str, reason: str) -> bool:
    """执行后复核不符 ⇒ 任务升级为 FAILED（只做合法状态迁移；已终态跳过）。"""
    try:
        from app.agent.tasks import repo, state_machine

        task = repo.get_task(task_id)
        if not task:
            return False
        current = task.get("status") or ""
        if not state_machine.can_transition(current, "FAILED"):
            return False
        return bool(
            repo.compare_and_set_status(
                task_id, from_status=current, to_status="FAILED", actor="post_check", reason=reason
            )
        )
    except Exception as exc:  # noqa: BLE001 - 升级失败不能吞掉已落库的复核事件
        logger.warning("[post_check] 任务升级失败 %s: %s: %s", task_id, type(exc).__name__, exc)
        return False


# ============================================================
# 崩溃恢复对账
# ============================================================


def _contract_action_for_tool(pack: Any, tool_name: str) -> str:
    """由工具名找到其声明的本体动作 id（工具声明缺 action ⇒ 空串）。"""
    if pack is None:
        return ""
    plain = tool_name
    for srv in getattr(pack, "mcp_servers", ()) or ():
        tmap = getattr(srv, "tool_map", {}) or {}
        decl = tmap.get(tool_name) or tmap.get(plain)
        if decl is None:
            # tool_name 可能带 mcp_{server}_ 前缀
            for name, d in tmap.items():
                if tool_name.endswith(f"_{name}") or tool_name == name:
                    decl = d
                    break
        if decl is not None:
            return str(getattr(decl, "action", "") or "")
    return ""


def reconcile_verifications(
    task_id: str | None = None, *, pack: Any = None, pack_root: Any = None, limit: int = 500
) -> dict[str, int]:
    """对已 EXECUTED 但缺复核事件的动作补跑复核（幂等：已有事件不重跑）。"""
    if pack is None:
        try:
            from app.packs.runtime import get_active_pack

            pack = get_active_pack()
        except Exception:  # noqa: BLE001
            pack = None
    clauses = ["a.status = 'EXECUTED'"]
    params: list[Any] = []
    if task_id:
        clauses.append("a.task_id = ?")
        params.append(task_id)
    params.append(int(limit))
    sql = (
        "SELECT a.id, a.task_id, a.tool_name, a.args_json, a.result_json "
        "FROM task_actions a "
        "WHERE " + " AND ".join(clauses) + " "
        "AND NOT EXISTS (SELECT 1 FROM ops.verification_events v "
        "WHERE v.action_id = a.id::text) "
        "ORDER BY a.id LIMIT ?"
    )
    conn = dbx.connect()
    try:
        rows = conn.execute(sql, params).fetchall()
        pending: list[dict[str, Any]] = [
            {
                "id": int(r["id"]),
                "task_id": r["task_id"] or "",
                "tool_name": r["tool_name"] or "",
                "args_json": r["args_json"] or "{}",
                "result_json": r["result_json"] or "{}",
            }
            for r in rows
        ]
    finally:
        conn.close()

    summary = {
        "checked": 0,
        VERDICT_OK: 0,
        VERDICT_MISMATCH: 0,
        VERDICT_UNVERIFIED: 0,
        VERDICT_SKIPPED: 0,
    }
    for row in pending:
        try:
            args = json.loads(row["args_json"] or "{}")
        except (TypeError, ValueError):
            args = {}
        try:
            result_blob = json.loads(row["result_json"] or "{}")
            result_text = result_blob.get("text", "") if isinstance(result_blob, dict) else str(result_blob)
        except (TypeError, ValueError):
            result_text = ""
        contract_action = _contract_action_for_tool(pack, row["tool_name"])
        outcome = run_post_check(
            contract_action,
            action_row_id=row["id"],
            task_id=row["task_id"],
            params=args if isinstance(args, dict) else {},
            result_text=result_text,
            pack=pack,
            pack_root=pack_root,
            record=True,
        )
        summary["checked"] += 1
        verdict = outcome.get("verdict", VERDICT_SKIPPED)
        summary[verdict] = summary.get(verdict, 0) + 1
    return summary
