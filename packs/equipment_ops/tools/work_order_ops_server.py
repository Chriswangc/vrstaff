"""
================================================================
检修工单与设备操作工具（包自带 · 写操作 MCP server · stdio）
================================================================
它做什么（全部写操作，必须经 ActionBus 双闸 + 领域校验闸）
----------------------------------------------------------
  · create_work_order          创建检修工单（work_order.state → open）
  · close_work_order           关闭检修工单（work_order.state → done）
  · acknowledge_alarm          确认活跃报警（alarm.state → acknowledged）
  · reset_alarm                复位已确认报警（alarm.state → closed）
  · set_load                   升负荷 / 启动运行（equipment.state → running）
  · continue_run               维持当前运行状态（equipment.state → running）
  · shutdown_for_maintenance   停机检修（equipment.state → maintenance）
  · restore_to_service         复机投运（equipment.state → standby）

设计边界:
  · ⚠️ 自足：只依赖 stdlib + psycopg + mcp，**不 import `app.*`**（包可整体搬走）。
  · ⚠️ 本 server **不做业务规则判定**：约束/前置/状态转移由 L2 契约规则与
    控制层联锁在 ActionBus 领域校验闸里判定；这里只执行已获准的写操作。
  · ⚠️ 参数签名与 `ontology.yaml` 各动作的 `params_schema` 精确对齐
    （动作闸会拒绝未知参数）。
  · ⚠️ 写操作返回包含主键 id 的 JSON —— 执行后复核（post_check）据此回读实际状态。
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from mcp.server.mcpserver import MCPServer

srv = MCPServer("work-order-ops")


def _dsn() -> str:
    dsn = (os.environ.get("PG_DSN") or "").strip()
    if not dsn:
        raise RuntimeError("PG_DSN 未配置（由产品代码在装配期注入）")
    return dsn


def _connect():
    return psycopg.connect(_dsn(), row_factory=dict_row, connect_timeout=5)


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return value


def _dump(payload: Any) -> str:
    return json.dumps(_jsonable(payload), ensure_ascii=False, indent=2)


def _err(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


def _command_id() -> str:
    return f"cmd_{uuid.uuid4().hex[:12]}"


def _set_device_state(asset_no: str, state: str) -> dict[str, Any]:
    """写 ops.device_state（UPSERT），返回新行。"""
    cmd = _command_id()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO ops.device_state (asset_no, state, last_command_id, updated_at) "
            "VALUES (%s, %s, %s, now()) "
            "ON CONFLICT (asset_no) DO UPDATE SET state = EXCLUDED.state, "
            "last_command_id = EXCLUDED.last_command_id, updated_at = now() "
            "RETURNING asset_no, state, last_command_id, updated_at",
            (asset_no, state, cmd),
        )
        row = cur.fetchone()
        conn.commit()
    return dict(row or {"asset_no": asset_no, "state": state, "last_command_id": cmd})


# ============================================================
# 检修工单
# ============================================================


@srv.tool()
def create_work_order(
    asset_no: str,
    type: str,
    priority: str = "P2",
    description: str = "",
) -> str:
    """创建设备检修工单（写操作，经 ActionBus 审批与领域校验闸）。

    **何时用**：诊断确认需要检修/更换备件后，为设备建立检修工单时。
    **怎么用**：`asset_no` 为设备台账编号（形如 EQ-0001）；`type` 为工单类型
    （故障检修 / 计划检修 / 临时停机）；`priority` 取 P1/P2/P3（默认 P2）。
    **返回什么**：JSON，含 id（工单主键）、work_order_id、device_ref、asset_no、status=open。
    ⚠️ 工单侧设备键 device_ref 由 `eam.device_key_map` 按台账编号解析（M-* 别名对齐）。
    """
    key = (asset_no or "").strip()
    wtype = (type or "").strip()
    prio = (priority or "P2").strip().upper() or "P2"
    if not key:
        return _err("asset_no 不能为空")
    if not wtype:
        return _err("type 不能为空")
    try:
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT asset_no FROM eam.equipment WHERE asset_no = %s",
                (key,),
            )
            if cur.fetchone() is None:
                return _err(f"设备台账不存在: {key}")
            cur.execute(
                "SELECT device_ref FROM eam.device_key_map WHERE asset_no = %s "
                "ORDER BY device_ref LIMIT 1",
                (key,),
            )
            mrow = cur.fetchone()
            device_ref = str(mrow["device_ref"]) if mrow else key
            cur.execute(
                "INSERT INTO work_order.work_orders "
                "(device_ref, asset_no, type, priority, status, description, created_at) "
                "VALUES (%s, %s, %s, %s, 'open', %s, now()) "
                "RETURNING id, device_ref, asset_no, type, priority, status, "
                "description, created_at, closed_at",
                (device_ref, key, wtype, prio, (description or "").strip()),
            )
            row = cur.fetchone()
            conn.commit()
        payload = dict(row)
        payload["work_order_id"] = payload.get("id")
        return _dump(payload)
    except Exception as exc:  # noqa: BLE001
        return _err(f"创建工单失败: {type(exc).__name__}: {exc}")


@srv.tool()
def close_work_order(work_order_id: int) -> str:
    """关闭检修工单（写操作，经 ActionBus 审批与领域校验闸）。

    **何时用**：检修完成、需要把工单标记为已完成（done）时。
    **怎么用**：`work_order_id` 为工单主键 id（整数）。
    **返回什么**：JSON，含 id / work_order_id / status=done / closed_at。
    """
    try:
        wid = int(work_order_id)
    except (TypeError, ValueError):
        return _err(f"work_order_id 必须是整数: {work_order_id!r}")
    try:
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE work_order.work_orders "
                "SET status = 'done', closed_at = now() "
                "WHERE id = %s "
                "RETURNING id, device_ref, asset_no, type, priority, status, closed_at",
                (wid,),
            )
            row = cur.fetchone()
            if row is None:
                return _err(f"工单不存在: {wid}")
            conn.commit()
        payload = dict(row)
        payload["work_order_id"] = payload.get("id")
        return _dump(payload)
    except Exception as exc:  # noqa: BLE001
        return _err(f"关闭工单失败: {type(exc).__name__}: {exc}")


# ============================================================
# 报警
# ============================================================


@srv.tool()
def acknowledge_alarm(alarm_id: int) -> str:
    """确认一条活跃报警（写操作；alarm.state active → acknowledged）。

    **何时用**：值班人员已知悉某条活跃报警，把它标记为已确认时。
    **返回什么**：JSON，含 id / alarm_id / status=acknowledged。
    """
    try:
        aid = int(alarm_id)
    except (TypeError, ValueError):
        return _err(f"alarm_id 必须是整数: {alarm_id!r}")
    try:
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE scada.alarms SET status = 'acknowledged' "
                "WHERE id = %s "
                "RETURNING id, device_key, point_code, alarm_code, severity, status",
                (aid,),
            )
            row = cur.fetchone()
            if row is None:
                return _err(f"报警不存在: {aid}")
            conn.commit()
        payload = dict(row)
        payload["alarm_id"] = payload.get("id")
        return _dump(payload)
    except Exception as exc:  # noqa: BLE001
        return _err(f"确认报警失败: {type(exc).__name__}: {exc}")


@srv.tool()
def reset_alarm(alarm_id: int) -> str:
    """复位一条已确认报警（写操作；alarm.state acknowledged → closed）。

    **何时用**：报警原因已处理、报警已确认（acknowledged）后需要复位关闭时。
    **返回什么**：JSON，含 id / alarm_id / status=closed。
    """
    try:
        aid = int(alarm_id)
    except (TypeError, ValueError):
        return _err(f"alarm_id 必须是整数: {alarm_id!r}")
    try:
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE scada.alarms SET status = 'closed' "
                "WHERE id = %s "
                "RETURNING id, device_key, point_code, alarm_code, severity, status",
                (aid,),
            )
            row = cur.fetchone()
            if row is None:
                return _err(f"报警不存在: {aid}")
            conn.commit()
        payload = dict(row)
        payload["alarm_id"] = payload.get("id")
        return _dump(payload)
    except Exception as exc:  # noqa: BLE001
        return _err(f"复位报警失败: {type(exc).__name__}: {exc}")


# ============================================================
# 设备运行指令
# ============================================================


@srv.tool()
def set_load(asset_no: str, target_load_pct: float | None = None) -> str:
    """升负荷 / 启动运行（写操作；equipment.state → running，需人工审批）。

    **何时用**：确认设备状态与联锁条件允许后，把设备投入运行或调整负荷时。
    **怎么用**：`asset_no` 为设备台账编号；`target_load_pct` 为目标负荷百分比（可选）。
    **返回什么**：JSON，含 asset_no / state=running / last_command_id。
    """
    key = (asset_no or "").strip()
    if not key:
        return _err("asset_no 不能为空")
    try:
        row = _set_device_state(key, "running")
        if target_load_pct is not None:
            row["target_load_pct"] = target_load_pct
        return _dump(row)
    except Exception as exc:  # noqa: BLE001
        return _err(f"升负荷失败: {type(exc).__name__}: {exc}")


@srv.tool()
def continue_run(asset_no: str) -> str:
    """维持当前运行状态（写操作；equipment.state → running，受约束约束）。

    **何时用**：确认设备在约束允许范围内、决定维持运行时。
    **返回什么**：JSON，含 asset_no / state=running / last_command_id。
    """
    key = (asset_no or "").strip()
    if not key:
        return _err("asset_no 不能为空")
    try:
        return _dump(_set_device_state(key, "running"))
    except Exception as exc:  # noqa: BLE001
        return _err(f"维持运行失败: {type(exc).__name__}: {exc}")


@srv.tool()
def shutdown_for_maintenance(asset_no: str, reason: str = "") -> str:
    """停机检修（写操作；equipment.state → maintenance，需人工审批）。

    **何时用**：需要把设备停机转入检修状态时。
    **怎么用**：`asset_no` 为设备台账编号；`reason` 说明停机原因（可选）。
    **返回什么**：JSON，含 asset_no / state=maintenance / reason / last_command_id。
    """
    key = (asset_no or "").strip()
    if not key:
        return _err("asset_no 不能为空")
    try:
        row = _set_device_state(key, "maintenance")
        row["reason"] = (reason or "").strip()
        return _dump(row)
    except Exception as exc:  # noqa: BLE001
        return _err(f"停机检修失败: {type(exc).__name__}: {exc}")


@srv.tool()
def restore_to_service(asset_no: str) -> str:
    """复机投运（写操作；equipment.state → standby，需人工审批）。

    **何时用**：检修完成、确认设备可以恢复到备用状态时。
    **返回什么**：JSON，含 asset_no / state=standby / last_command_id。
    """
    key = (asset_no or "").strip()
    if not key:
        return _err("asset_no 不能为空")
    try:
        return _dump(_set_device_state(key, "standby"))
    except Exception as exc:  # noqa: BLE001
        return _err(f"复机投运失败: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    srv.run()
