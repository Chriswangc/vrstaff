"""
================================================================
设备数据查询工具（包自带 · 只读 MCP server · stdio）
================================================================
它做什么（全部只读、参数化查询、不调 LLM）
------------------------------------------
  · get_equipment             按设备台账编号读取台账与测点定义
  · list_equipment            列出设备台账（可按类别 / 关键度过滤）
  · list_measurement_points   列出测点定义（可按设备过滤）
  · query_readings            查询测点时序读数（带单位；K 附换算后的摄氏度）
  · list_alarms               查询报警事件（可按状态 / 设备键 / 测点过滤）
  · list_work_orders          查询检修工单（可按设备 / 状态过滤）
  · get_device_state          读取设备当前运行状态（ops.device_state）

设计边界:
  · ⚠️ 自足：只依赖 stdlib + psycopg + mcp，**不 import `app.*`**（包可整体搬走）。
  · ⚠️ 只读：只发 SELECT；任何写操作都在 `work_order_ops_server.py`（经 ActionBus）。
  · ⚠️ 数据库连接串来自环境变量 `PG_DSN`（产品代码注入，不来自模型参数）。
  · ⚠️ 单位换算：K 原值保留，同时附 `value_c`（K - 273.15）——
    口径来自本体对齐映射 `temp_unit_scada_to_ops`（pending，仅作参考并须在答案中标注）。
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from mcp.server.mcpserver import MCPServer

srv = MCPServer("equipment-data")

MAX_CHARS = 12000
DEFAULT_LIMIT = 50
MAX_LIMIT = 500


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
    text = json.dumps(_jsonable(payload), ensure_ascii=False, indent=2)
    if len(text) > MAX_CHARS:
        return text[:MAX_CHARS] + "\n...（输出过长，已截断）"
    return text


def _err(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


def _limit(value: Any, default: int = DEFAULT_LIMIT) -> int:
    try:
        n = int(value if value is not None else default)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"limit 必须是整数: {value!r}") from exc
    if n < 1 or n > MAX_LIMIT:
        raise ValueError(f"limit 必须在 1..{MAX_LIMIT} 之间: {n}")
    return n


def _like_prefix(asset_no: str) -> str:
    """转义 LIKE 前缀（防 `%` / `_` 通配符注入）。"""
    escaped = asset_no.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}-%"


# ============================================================
# MCP 工具
# ============================================================


@srv.tool()
def get_equipment(asset_no: str) -> str:
    """按设备台账编号读取设备台账与测点定义（只读）。

    **何时用**：需要核对设备名称/类别/关键度/位置，或查看它有哪些测点时。
    **怎么用**：`asset_no` 形如 `EQ-0001`（若只有工单侧设备键 `M-*`，
    请先理解它需经 `eam.device_key_map` 别名对齐到台账编号）。
    **返回什么**：JSON 对象（设备字段 + measurement_points 数组）；查不到返回 {"error": "not_found"}。
    """
    key = (asset_no or "").strip()
    if not key:
        return _err("asset_no 不能为空")
    try:
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT asset_no, name, category, criticality, location, parent_asset_no "
                "FROM eam.equipment WHERE asset_no = %s",
                (key,),
            )
            row = cur.fetchone()
            if row is None:
                return _err(f"设备台账不存在: {key}")
            cur.execute(
                "SELECT point_code, asset_no, medium, unit, normal_min, normal_max "
                "FROM eam.measurement_points WHERE asset_no = %s ORDER BY point_code",
                (key,),
            )
            row["measurement_points"] = cur.fetchall()
            return _dump(row)
    except Exception as exc:  # noqa: BLE001
        return _err(f"查询设备台账失败: {type(exc).__name__}: {exc}")


@srv.tool()
def list_equipment(category: str = "", criticality: str = "", limit: int = 50) -> str:
    """列出设备台账（可按类别 / 关键度过滤，只读）。

    **何时用**：需要找某类设备、或某关键度（A/B/C）的全部设备时。
    **返回什么**：JSON 对象 {"items": [...]}。
    """
    try:
        n = _limit(limit)
        clauses: list[str] = []
        params: list[Any] = []
        if (category or "").strip():
            clauses.append("category = %s")
            params.append(category.strip())
        if (criticality or "").strip():
            clauses.append("criticality = %s")
            params.append(criticality.strip().upper())
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(n)
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT asset_no, name, category, criticality, location, parent_asset_no "
                f"FROM eam.equipment{where} ORDER BY asset_no LIMIT %s",
                params,
            )
            return _dump({"items": cur.fetchall()})
    except Exception as exc:  # noqa: BLE001
        return _err(f"查询设备列表失败: {type(exc).__name__}: {exc}")


@srv.tool()
def list_measurement_points(asset_no: str = "", limit: int = 100) -> str:
    """列出测点定义（可按设备过滤，只读）。

    **何时用**：需要知道某台设备有哪些测点、单位与正常范围时。
    **返回什么**：JSON 对象 {"items": [...]}，含 point_code/asset_no/medium/unit/normal_min/normal_max。
    """
    try:
        n = _limit(limit, default=100)
        key = (asset_no or "").strip()
        with _connect() as conn:
            cur = conn.cursor()
            if key:
                cur.execute(
                    "SELECT point_code, asset_no, medium, unit, normal_min, normal_max "
                    "FROM eam.measurement_points WHERE asset_no = %s "
                    "ORDER BY point_code LIMIT %s",
                    (key, n),
                )
            else:
                cur.execute(
                    "SELECT point_code, asset_no, medium, unit, normal_min, normal_max "
                    "FROM eam.measurement_points ORDER BY point_code LIMIT %s",
                    (n,),
                )
            return _dump({"items": cur.fetchall()})
    except Exception as exc:  # noqa: BLE001
        return _err(f"查询测点失败: {type(exc).__name__}: {exc}")


@srv.tool()
def query_readings(
    point_code: str,
    from_ts: str = "",
    to_ts: str = "",
    limit: int = 200,
) -> str:
    """查询测点时序读数（带单位；K 附换算后的摄氏度，只读）。

    **何时用**：需要看某测点近期读数、判断是否越限或计算趋势时。
    **怎么用**：`point_code` 必填（如 `EQ-0001-TEMP`）；
    `from_ts` / `to_ts` 为 ISO 时间（可选，UTC 或带时区）。
    **返回什么**：JSON 对象 {"point_code", "unit", "items": [{ts, value, unit, value_c?}]}，按时间升序。
    ⚠️ 以 K 存储的温度测点：`value` 是原始开尔文值，`value_c` 是按对齐规则换算的摄氏度。
    """
    code = (point_code or "").strip()
    if not code:
        return _err("point_code 不能为空")
    try:
        n = _limit(limit, default=200)
        clauses = ["r.point_code = %s"]
        params: list[Any] = [code]
        if (from_ts or "").strip():
            clauses.append("r.ts >= %s::timestamptz")
            params.append(from_ts.strip())
        if (to_ts or "").strip():
            clauses.append("r.ts <= %s::timestamptz")
            params.append(to_ts.strip())
        params.append(n)
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT unit FROM eam.measurement_points WHERE point_code = %s",
                (code,),
            )
            prow = cur.fetchone()
            unit = str(prow["unit"]) if prow else ""
            cur.execute(
                "SELECT r.ts, r.value FROM scada.readings r "
                f"WHERE {' AND '.join(clauses)} ORDER BY r.ts DESC LIMIT %s",
                params,
            )
            rows = cur.fetchall()
        rows.reverse()
        items: list[dict[str, Any]] = []
        for row in rows:
            item: dict[str, Any] = {"ts": row["ts"], "value": float(row["value"]), "unit": unit}
            if unit == "K":
                item["value_c"] = round(float(row["value"]) - 273.15, 4)
            items.append(item)
        return _dump({"point_code": code, "unit": unit, "items": items})
    except Exception as exc:  # noqa: BLE001
        return _err(f"查询读数失败: {type(exc).__name__}: {exc}")


@srv.tool()
def list_alarms(
    asset_or_point: str = "",
    status: str = "",
    since: str = "",
    limit: int = 50,
) -> str:
    """查询报警事件（只读，按时间倒序）。

    **何时用**：需要看活跃报警、某设备/测点的历史报警时。
    **怎么用**：`asset_or_point` 可传测点编号（EQ-0001-TEMP）、台账编号（EQ-0001）
    或采集侧设备键（M-1001）；`status` 可选 active / acknowledged / closed。
    **返回什么**：JSON 对象 {"items": [...]}。
    """
    try:
        n = _limit(limit)
        clauses: list[str] = []
        params: list[Any] = []
        key = (asset_or_point or "").strip()
        if key:
            if key.startswith("EQ-") and key.count("-") == 1:
                with _connect() as conn:
                    cur = conn.cursor()
                    cur.execute(
                        "SELECT device_ref FROM eam.device_key_map WHERE asset_no = %s",
                        (key,),
                    )
                    refs = [str(r["device_ref"]) for r in cur.fetchall()]
                keys = [key, *refs]
                clauses.append(
                    "(device_key = ANY(%s) OR point_code = %s OR point_code LIKE %s)"
                )
                params.extend([keys, key, _like_prefix(key)])
            else:
                clauses.append("(device_key = %s OR point_code = %s)")
                params.extend([key, key])
        if (status or "").strip():
            clauses.append("status = %s")
            params.append(status.strip())
        if (since or "").strip():
            clauses.append("alarm_time >= %s::timestamptz")
            params.append(since.strip())
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(n)
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, alarm_time, device_key, point_code, alarm_code, severity, "
                f"message, status FROM scada.alarms{where} "
                "ORDER BY alarm_time DESC, id DESC LIMIT %s",
                params,
            )
            return _dump({"items": cur.fetchall()})
    except Exception as exc:  # noqa: BLE001
        return _err(f"查询报警失败: {type(exc).__name__}: {exc}")


@srv.tool()
def list_work_orders(
    asset_no: str = "",
    device_ref: str = "",
    status: str = "",
    limit: int = 50,
) -> str:
    """查询检修工单（只读，按创建时间倒序）。

    **何时用**：需要查看设备已有工单、避免重复建单或核对工单状态时。
    **返回什么**：JSON 对象 {"items": [...]}，含 id/device_ref/asset_no/type/priority/status。
    """
    try:
        n = _limit(limit)
        clauses: list[str] = []
        params: list[Any] = []
        if (asset_no or "").strip():
            clauses.append("asset_no = %s")
            params.append(asset_no.strip())
        if (device_ref or "").strip():
            clauses.append("device_ref = %s")
            params.append(device_ref.strip())
        if (status or "").strip():
            clauses.append("status = %s")
            params.append(status.strip())
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(n)
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, device_ref, asset_no, type, priority, status, description, "
                f"created_at, closed_at FROM work_order.work_orders{where} "
                "ORDER BY created_at DESC, id DESC LIMIT %s",
                params,
            )
            return _dump({"items": cur.fetchall()})
    except Exception as exc:  # noqa: BLE001
        return _err(f"查询工单失败: {type(exc).__name__}: {exc}")


@srv.tool()
def get_device_state(asset_no: str) -> str:
    """读取设备当前运行状态（ops.device_state，只读）。

    **何时用**：在给出停机 / 升负荷 / 复机等建议前，核对设备当前状态时。
    **返回什么**：JSON（asset_no/state/last_command_id/updated_at）；
    没有记录返回 {"asset_no": ..., "state": "unknown"}。
    """
    key = (asset_no or "").strip()
    if not key:
        return _err("asset_no 不能为空")
    try:
        with _connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT asset_no, state, last_command_id, updated_at "
                "FROM ops.device_state WHERE asset_no = %s",
                (key,),
            )
            row = cur.fetchone()
        if row is None:
            return _dump({"asset_no": key, "state": "unknown"})
        return _dump(row)
    except Exception as exc:  # noqa: BLE001
        return _err(f"读取设备状态失败: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    srv.run()
