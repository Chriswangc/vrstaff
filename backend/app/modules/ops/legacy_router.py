"""
================================================================
模块名: app/modules/ops/legacy_router.py
作用: 工业运维工作台的只读数据面 —— 设备台账/详情 / 机理规则 / 审计账本与复核事件
级别: 接口层 · 运维工作台
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.3 / §2.5 / S5
================================================================

设计思路:
  1. ⭐ **只读端点**：所有查询委托 L1 `app.data.db`（白名单）与 L3
     `app.knowledge.mechanism`（确定性文件加载），本层不做业务判定，
     也不写任何表。
  2. ⭐ 权限与既有域一致：设备与机理走 `equipment:read`，审计走
     `audit:read`；设备写操作仍只经 ActionBus（这里没有写端点）。
  3. ⭐ 取不到 vs 没有：设备不存在 → 404；未配置机理 → `configured: false`
     （不是空列表冒充"没有规则"）；数据层参数非法 → 422（不静默返回空）。
  4. 响应统一做时间 ISO 序列化（引擎返回 UTC datetime）。

端点:
  GET /api/devices                          设备台账（含当前状态）
  GET /api/devices/{asset_no}               设备详情（状态/测点/最近读数/告警/工单/拓扑）
  GET /api/mechanism                        机理规则（阈值 / 公式 / 故障树）
  GET /api/audit/actions                    全局动作账本（最近 N 条，可按状态/风险过滤）
  GET /api/audit/verifications              执行后复核事件（最近 N 条）

运行方式: 由 `app/main.py` 注册。
================================================================
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import UserContext, require_permission

router = APIRouter(prefix="/api", tags=["operations"])

READ_EQUIPMENT = Depends(require_permission("equipment:read"))
READ_AUDIT = Depends(require_permission("audit:read"))

#: 设备详情里每个测点返回的最近读数条数（时序图演示口径）
SERIES_POINTS = 60


def _iso(value: Any) -> Any:
    """datetime → ISO 字符串（UTC）；其余原样。"""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    return value


def _jsonable(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _iso(v) for k, v in row.items()}


# ============================================================
# 设备
# ============================================================


@router.get("/devices")
def list_devices(
    category: str | None = None,
    criticality: str | None = None,
    limit: int = 100,
    user: UserContext = READ_EQUIPMENT,
) -> dict[str, Any]:
    """设备台账 + 当前运行状态（ops.device_state，缺省为 None，不冒充 idle）。"""
    from app.data import db

    try:
        rows = db.list_equipment(
            category=category or None,
            criticality=criticality or None,
            limit=limit,
        )
    except db.ReadQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    devices: list[dict[str, Any]] = []
    try:
        states = db.get_device_states([row["asset_no"] for row in rows])
    except db.ReadQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for row in rows:
        item = _jsonable(row)
        state = states.get(row["asset_no"])
        item["state"] = _jsonable(state) if state is not None else None
        devices.append(item)
    return {"devices": devices, "total": len(devices)}


@router.get("/devices/{asset_no}")
def get_device(
    asset_no: str,
    series_points: int = SERIES_POINTS,
    user: UserContext = READ_EQUIPMENT,
) -> dict[str, Any]:
    """设备详情 —— 台账 / 状态 / 测点时序 / 告警 / 工单 / 拓扑（父与子）。"""
    from app.data import db

    try:
        equipment = db.get_equipment(asset_no)
    except db.ReadQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if equipment is None:
        raise HTTPException(status_code=404, detail=f"Device not found: {asset_no}")

    limit = max(5, min(int(series_points), 500))
    points = equipment.get("measurement_points") or []
    point_codes = [p["point_code"] for p in points]
    try:
        readings_by_point = db.query_readings_batch(point_codes, limit=limit)
    except db.ReadQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    series: dict[str, list[dict[str, Any]]] = {
        code: [{"ts": _iso(r["ts"]), "value": r["value"]} for r in readings_by_point.get(code, [])]
        for code in point_codes
    }

    parent_no = equipment.get("parent_asset_no") or ""
    try:
        parent = db.get_equipment(parent_no) if parent_no else None
        child_rows = db.list_child_equipment(asset_no)
    except db.ReadQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    children = [
        {"asset_no": d["asset_no"], "name": d.get("name"), "category": d.get("category")}
        for d in child_rows
    ]

    state = db.get_device_state(asset_no)
    return {
        "equipment": _jsonable(equipment),
        "state": _jsonable(state) if state is not None else None,
        "latest_values": db.latest_equipment_values(asset_no),
        "series": series,
        "alarms": [_jsonable(r) for r in db.list_alarms(asset_or_point=asset_no, limit=20)],
        "work_orders": [_jsonable(r) for r in db.list_work_orders(asset_no=asset_no, limit=20)],
        "inspections": [
            _jsonable(r) for r in db.list_inspection_records(asset_no=asset_no, limit=10)
        ],
        "topology": {
            "parent": (
                {
                    "asset_no": parent["asset_no"],
                    "name": parent.get("name"),
                    "category": parent.get("category"),
                }
                if parent
                else None
            ),
            "children": children,
        },
    }


# ============================================================
# 机理规则
# ============================================================


@router.get("/mechanism")
def get_mechanism(user: UserContext = READ_EQUIPMENT) -> dict[str, Any]:
    """当前激活包的机理规则（阈值 / 公式 / 故障树，确定性只读）。

    ⚠️ 未配置 `knowledge.mechanism` ⇒ `configured: false`（不是空列表冒充
       "没有规则"）；文件解析失败 ⇒ 422（把错误暴露出来，不静默降级）。
    """
    from app.knowledge import mechanism as mech
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    rel = (pack.knowledge.mechanism or "").strip()
    if not rel:
        return {
            "configured": False,
            "path": "",
            "version": None,
            "mechanisms": [],
            "fault_trees": [],
        }
    path = Path(pack.root) / rel if pack.root else Path(rel)
    if not path.is_file():
        raise HTTPException(status_code=422, detail=f"机理规则文件不存在: {rel}")
    try:
        doc = mech.load_mechanism_file(path)
    except mech.MechanismError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    payload = doc.to_dict()
    return {
        "configured": True,
        "path": rel,
        "version": payload.get("version"),
        "mechanisms": payload.get("mechanisms", []),
        "fault_trees": payload.get("fault_trees", []),
    }


# ============================================================
# 审计账本 / 复核事件
# ============================================================


@router.get("/audit/actions")
def list_audit_actions(
    status: str | None = None,
    risk_level: str | None = None,
    limit: int = 50,
    user: UserContext = READ_AUDIT,
) -> dict[str, Any]:
    """全局动作账本（跨任务，按 id 倒序）。"""
    from app.agent.tasks import repo

    limit = max(1, min(int(limit), 200))
    rows = repo.list_recent_actions(
        status=status or None, risk_level=risk_level or None, limit=limit
    )
    return {"actions": rows, "total": len(rows)}


@router.get("/audit/verifications")
def list_audit_verifications(
    task_id: str | None = None,
    action_id: str | None = None,
    limit: int = 100,
    user: UserContext = READ_AUDIT,
) -> dict[str, Any]:
    """执行后复核事件（ops.verification_events，按 id 倒序）。"""
    from app.agent.validation.post_check import list_verifications

    rows = list_verifications(task_id=task_id or None, action_id=action_id or None, limit=limit)
    return {"verifications": rows, "total": len(rows)}
