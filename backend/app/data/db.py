"""
================================================================
模块名: app/data/db.py
作用: L1 数据访问层 —— 工业 schema 的**参数化只读查询白名单**
级别: L1 · 四层地基
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.3
设计思路:
  1. ⭐ **白名单而不是任意 SQL**：模型只能经 `run_read_query(name, **params)`
     调这里登记过的命名查询；名字不在 `READ_QUERIES` 里 ⇒ 直接拒绝。
     每个查询都是固定 SQL + 参数绑定（psycopg 占位符），不接受 SQL 片段。
  2. ⭐ 查询结果统一归一化为 `dict`（含稳定字段名），便于上层工具序列化与
     证据引用；时间字段统一为 UTC `datetime`。
  3. ⚠️ 模拟多源（eam / scada / work_order / ops）在同一 PostgreSQL 实例中
     用 schema 隔离；设备主键冲突（M-* vs EQ-*）通过 `eam.device_key_map`
     解析，而不是在产品代码里硬编码映射。
  4. ⚠️ 本模块只依赖 `app.storage.dbx` 与标准库 —— 四层依赖守卫会扫描
     不允许 import 上层。
运行方式:
  from app.data import db
  db.run_read_query("list_alarms", status="active", limit=20)
================================================================
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from app.storage import dbx

#: 白名单查询名（与 `_DISPATCH` 一一对应；对外只认这份名字）
READ_QUERIES: frozenset[str] = frozenset(
    {
        "get_equipment",
        "list_equipment",
        "list_measurement_points",
        "query_readings",
        "list_alarms",
        "list_work_orders",
        "list_inspection_records",
        "resolve_device_ref",
        "get_device_state",
    }
)

#: limit 参数边界（避免一次查询把 100 万行时序读数拖进上下文）
MAX_LIMIT = 5000
DEFAULT_LIMIT = 100


class ReadQueryError(ValueError):
    """非法查询名或非法参数 —— 调用方必须显式处理，不静默降级为空结果。"""


def _row_dict(row: Any) -> dict[str, Any]:
    """Row → dict（保留列名；时间统一转 UTC）。"""
    out: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, datetime) and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        out[key] = value
    return out


def _rows(cur: Any) -> list[dict[str, Any]]:
    return [_row_dict(r) for r in cur.fetchall()]


def _limit(value: Any, *, default: int = DEFAULT_LIMIT, maximum: int = MAX_LIMIT) -> int:
    try:
        n = int(value if value is not None else default)
    except (TypeError, ValueError) as exc:
        raise ReadQueryError(f"limit 必须是整数: {value!r}") from exc
    if n < 1 or n > maximum:
        raise ReadQueryError(f"limit 必须在 1..{maximum} 之间: {n}")
    return n


def _ts(value: Any, *, field: str) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ReadQueryError(f"{field} 不是合法时间: {value!r}") from exc
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    raise ReadQueryError(f"{field} 必须是 datetime 或 ISO 字符串: {value!r}")


def _connect() -> Any:
    return dbx.connect()


# ============================================================
# 设备台账 / 测点
# ============================================================


def get_equipment(asset_no: str) -> dict[str, Any] | None:
    """按设备台账编号取一台设备（含所属测点列表）。"""
    if not isinstance(asset_no, str) or not asset_no.strip():
        raise ReadQueryError("asset_no 不能为空")
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT asset_no, name, category, criticality, location, parent_asset_no "
            "FROM eam.equipment WHERE asset_no = ?",
            (asset_no.strip(),),
        )
        row = cur.fetchone()
        if row is None:
            return None
        out = _row_dict(row)
        points = conn.execute(
            "SELECT point_code, asset_no, medium, unit, normal_min, normal_max "
            "FROM eam.measurement_points WHERE asset_no = ? ORDER BY point_code",
            (asset_no.strip(),),
        ).fetchall()
        out["measurement_points"] = [_row_dict(p) for p in points]
        return out
    finally:
        conn.close()


def list_equipment(
    category: str | None = None,
    criticality: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """列出设备台账（可按类别/关键度过滤）。"""
    n = _limit(limit)
    clauses: list[str] = []
    params: list[Any] = []
    if category:
        clauses.append("category = ?")
        params.append(category)
    if criticality:
        clauses.append("criticality = ?")
        params.append(criticality.upper())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(n)
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT asset_no, name, category, criticality, location, parent_asset_no "
            f"FROM eam.equipment{where} ORDER BY asset_no LIMIT ?",
            params,
        )
        return _rows(cur)
    finally:
        conn.close()


def list_measurement_points(
    asset_no: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """列出测点定义（可按设备过滤）。"""
    n = _limit(limit)
    conn = _connect()
    try:
        if asset_no:
            cur = conn.execute(
                "SELECT point_code, asset_no, medium, unit, normal_min, normal_max "
                "FROM eam.measurement_points WHERE asset_no = ? "
                "ORDER BY point_code LIMIT ?",
                (asset_no, n),
            )
        else:
            cur = conn.execute(
                "SELECT point_code, asset_no, medium, unit, normal_min, normal_max "
                "FROM eam.measurement_points ORDER BY point_code LIMIT ?",
                (n,),
            )
        return _rows(cur)
    finally:
        conn.close()


def resolve_device_ref(device_ref: str) -> dict[str, Any] | None:
    """把工单/采集侧设备键（M-*）经 MES 映射表解析为台账主键。"""
    if not isinstance(device_ref, str) or not device_ref.strip():
        raise ReadQueryError("device_ref 不能为空")
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT device_ref, asset_no, note FROM eam.device_key_map WHERE device_ref = ?",
            (device_ref.strip(),),
        )
        row = cur.fetchone()
        return _row_dict(row) if row is not None else None
    finally:
        conn.close()


# ============================================================
# 时序读数 / 报警
# ============================================================


def query_readings(
    point_code: str,
    from_ts: datetime | str | None = None,
    to_ts: datetime | str | None = None,
    limit: int = 1000,
) -> list[dict[str, Any]]:
    """查询某测点在时间窗内的读数（按时间升序，最多 limit 条）。

    ⚠️ 必须给 `point_code`；不给时间窗时只返回最近 `limit` 条（仍按升序）。
    """
    if not isinstance(point_code, str) or not point_code.strip():
        raise ReadQueryError("point_code 不能为空")
    n = _limit(limit, default=1000)
    clauses = ["point_code = ?"]
    params: list[Any] = [point_code.strip()]
    if from_ts is not None:
        clauses.append("ts >= ?")
        params.append(_ts(from_ts, field="from_ts"))
    if to_ts is not None:
        clauses.append("ts <= ?")
        params.append(_ts(to_ts, field="to_ts"))
    params.append(n)
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT ts, point_code, value FROM scada.readings "
            f"WHERE {' AND '.join(clauses)} ORDER BY ts DESC LIMIT ?",
            params,
        )
        rows = _rows(cur)
        rows.reverse()
        return rows
    finally:
        conn.close()


def list_alarms(
    asset_or_point: str | None = None,
    since: datetime | str | None = None,
    status: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """列出报警（按时间倒序）。

    `asset_or_point` 可以是测点编号（EQ-0001-TEMP）、台账编号（EQ-0001）
    或工单/采集侧设备键（M-1001）；台账/设备键会经映射表解析后再匹配。
    """
    n = _limit(limit)
    clauses: list[str] = []
    params: list[Any] = []
    if asset_or_point:
        key = asset_or_point.strip()
        if key.startswith("EQ-") and key.count("-") == 1:
            # 台账编号：映射到采集侧设备键（多退少补，保持精确）
            map_rows: list[str] = []
            conn = _connect()
            try:
                cur = conn.execute(
                    "SELECT device_ref FROM eam.device_key_map WHERE asset_no = ?",
                    (key,),
                )
                map_rows = [str(r[0]) for r in cur.fetchall()]
            finally:
                conn.close()
            keys = [key, *map_rows]
            clauses.append(
                "(device_key = ANY(?) OR point_code = ? OR point_code LIKE ?)"
            )
            params.extend([keys, key, f"{key}-%"])
        else:
            clauses.append("(device_key = ? OR point_code = ?)")
            params.extend([key, key])
    if since is not None:
        clauses.append("alarm_time >= ?")
        params.append(_ts(since, field="since"))
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(n)
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, alarm_time, device_key, point_code, alarm_code, severity, message, status "
            f"FROM scada.alarms{where} ORDER BY alarm_time DESC, id DESC LIMIT ?",
            params,
        )
        return _rows(cur)
    finally:
        conn.close()


# ============================================================
# 工单 / 巡检记录
# ============================================================


def list_work_orders(
    device_ref: str | None = None,
    asset_no: str | None = None,
    status: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """列出检修工单（按创建时间倒序）。"""
    n = _limit(limit)
    clauses: list[str] = []
    params: list[Any] = []
    if device_ref:
        clauses.append("device_ref = ?")
        params.append(device_ref)
    if asset_no:
        clauses.append("asset_no = ?")
        params.append(asset_no)
    if status:
        clauses.append("status = ?")
        params.append(status)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(n)
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, device_ref, asset_no, type, priority, status, description, "
            "created_at, closed_at FROM work_order.work_orders"
            f"{where} ORDER BY created_at DESC, id DESC LIMIT ?",
            params,
        )
        return _rows(cur)
    finally:
        conn.close()


def list_inspection_records(
    asset_no: str | None = None,
    work_order_id: int | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """列出巡检/检修记录（按巡检时间倒序）。"""
    n = _limit(limit)
    clauses: list[str] = []
    params: list[Any] = []
    if asset_no:
        clauses.append("asset_no = ?")
        params.append(asset_no)
    if work_order_id is not None:
        clauses.append("work_order_id = ?")
        params.append(int(work_order_id))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(n)
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, work_order_id, asset_no, inspector, inspected_at, result, notes "
            f"FROM work_order.inspection_records{where} "
            "ORDER BY inspected_at DESC, id DESC LIMIT ?",
            params,
        )
        return _rows(cur)
    finally:
        conn.close()


# ============================================================
# 运行态（设备状态）
# ============================================================


def get_device_state(asset_no: str) -> dict[str, Any] | None:
    """读取设备当前运行状态（ops.device_state）。"""
    if not isinstance(asset_no, str) or not asset_no.strip():
        raise ReadQueryError("asset_no 不能为空")
    from app.data import state

    return state.get_device_state(asset_no)


def get_work_order(work_order_id: int) -> dict[str, Any] | None:
    """按主键取一张检修工单（执行后复核 / 审计定位用）。"""
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, device_ref, asset_no, type, priority, status, description, "
            "created_at, closed_at FROM work_order.work_orders WHERE id = ?",
            (int(work_order_id),),
        )
        row = cur.fetchone()
        return _row_dict(row) if row is not None else None
    finally:
        conn.close()


def get_alarm(alarm_id: int) -> dict[str, Any] | None:
    """按主键取一条报警事件。"""
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT id, alarm_time, device_key, point_code, alarm_code, severity, message, status "
            "FROM scada.alarms WHERE id = ?",
            (int(alarm_id),),
        )
        row = cur.fetchone()
        return _row_dict(row) if row is not None else None
    finally:
        conn.close()


#: 测点单位 → 本体变量名（L2 契约 equipment 属性口径）
_UNIT_TO_VAR: dict[str, str] = {
    "K": "temperature_c",
    "℃": "temperature_c",
    "°C": "temperature_c",
    "C": "temperature_c",
    "mm/s": "vibration_mm_s",
    "MPa": "pressure_mpa",
}


def latest_equipment_values(asset_no: str) -> dict[str, Any]:
    """取一台设备各测点的**最新读数**，换算成本体属性口径（供领域校验闸）。

    ⚠️ 单位换算口径（K → ℃）来自本体对齐映射 `temp_unit_scada_to_ops`：
       以 K 存储的温度测点必须 `value - 273.15` 才能与 180℃ 阈值比较。
       该换算在此显式实现（不依赖未复核的对齐自动生效）。
    ⚠️ 查询失败/无读数 ⇒ 缺值（不填 0）—— 规则层按 fail-closed 处理。
    """
    if not isinstance(asset_no, str) or not asset_no.strip():
        raise ReadQueryError("asset_no 不能为空")
    conn = _connect()
    try:
        cur = conn.execute(
            "SELECT DISTINCT ON (mp.point_code) mp.point_code, mp.unit, r.value "
            "FROM eam.measurement_points mp "
            "JOIN scada.readings r ON r.point_code = mp.point_code "
            "WHERE mp.asset_no = ? "
            "ORDER BY mp.point_code, r.ts DESC",
            (asset_no.strip(),),
        )
        values: dict[str, Any] = {}
        for row in cur.fetchall():
            unit = str(row["unit"] or "").strip()
            var = _UNIT_TO_VAR.get(unit)
            if var is None:
                continue
            value = float(row["value"])
            if unit == "K":
                value = value - 273.15
            values[var] = round(value, 4)
        return values
    finally:
        conn.close()


# ============================================================
# 白名单分发
# ============================================================


_DISPATCH: dict[str, Callable[..., Any]] = {
    "get_equipment": get_equipment,
    "list_equipment": list_equipment,
    "list_measurement_points": list_measurement_points,
    "query_readings": query_readings,
    "list_alarms": list_alarms,
    "list_work_orders": list_work_orders,
    "list_inspection_records": list_inspection_records,
    "resolve_device_ref": resolve_device_ref,
    "get_device_state": get_device_state,
}


def run_read_query(name: str, **params: Any) -> Any:
    """按**白名单**执行一个命名只读查询。

    ⚠️ 模型侧只能拿到这个入口（经随包 MCP 工具），名字不在白名单 ⇒
    `ReadQueryError`。不存在执行任意 SQL 的分支。
    """
    if name not in READ_QUERIES:
        raise ReadQueryError(
            f"不允许的查询名: {name!r}（白名单: {sorted(READ_QUERIES)}）"
        )
    fn = _DISPATCH.get(name)
    if fn is None:  # pragma: no cover - 白名单与分发表的守卫会拦住
        raise ReadQueryError(f"查询 {name!r} 未实现")
    try:
        return fn(**params)
    except TypeError as exc:
        raise ReadQueryError(f"查询 {name!r} 参数不合法: {exc}") from exc
