#!/usr/bin/env python
"""
================================================================
模块名: scripts/seed_equipment_ops.py
作用: 设备运维 L1 模拟多源数据种子（幂等；注入 2 个口径冲突）
级别: L1 · 切片 S1
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.3
设计思路:
  1. 模拟多源 = 单 PostgreSQL 的四个 schema（eam / scada / work_order / ops）；
     schema 由 Alembic 0004 建，本脚本只做数据写入。
  2. ⭐ 幂等：参考数据表用 `TRUNCATE ... RESTART IDENTITY` 后重灌；运行态
     `ops.device_state` 只补缺（`ON CONFLICT DO NOTHING`），不覆盖运行中状态。
  3. ⭐ 两个刻意保留的口径冲突：
       · 温度单位：EQ-0003-TEMP / EQ-0007-TEMP 用开尔文（K），其余用 ℃；
       · 设备主键：work_order / scada 使用 M-100x，EAM 台账使用 EQ-000x，
         经 eam.device_key_map 映射（不在产品代码里硬编码）。
  4. 读数：12 台设备 × 2 测点 × 30 天 × 1 分钟粒度；用 PG generate_series
     一次生成（避免 Python 逐行插入），并在最近窗口注入超限值用于演练。
运行方式:
  cd backend && python scripts/seed_equipment_ops.py
  # 或 python -m scripts.seed_equipment_ops
================================================================
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# 允许直接 `python scripts/seed_equipment_ops.py`（cwd=backend）
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.storage import dbx  # noqa: E402

# ============================================================
# 静态主数据
# ============================================================

#: (asset_no, name, category, criticality, location, parent_asset_no)
EQUIPMENT: tuple[tuple[str, str, str, str, str, str | None], ...] = (
    ("EQ-0001", "1号主循环泵", "泵类", "A", "一号泵房", None),
    ("EQ-0002", "2号主循环泵", "泵类", "A", "一号泵房", None),
    ("EQ-0003", "3号工艺循环泵", "泵类", "B", "二号泵房", None),
    ("EQ-0004", "1号主电机", "电机", "A", "动力间", None),
    ("EQ-0005", "1号空压机", "压缩机", "A", "空压站", None),
    ("EQ-0006", "2号空压机", "压缩机", "B", "空压站", None),
    ("EQ-0007", "1号板式换热器", "换热器", "B", "换热站", None),
    ("EQ-0008", "2号板式换热器", "换热器", "C", "换热站", None),
    ("EQ-0009", "1号冷却风机", "风机", "B", "冷却塔", None),
    ("EQ-0010", "2号冷却风机", "风机", "C", "冷却塔", None),
    ("EQ-0011", "主蒸汽阀门", "阀门", "A", "蒸汽管廊", None),
    ("EQ-0012", "循环水阀门", "阀门", "B", "循环水管廊", None),
)

#: 初始运行状态
INITIAL_STATES: dict[str, str] = {
    "EQ-0001": "running",
    "EQ-0002": "running",
    "EQ-0003": "running",
    "EQ-0004": "running",
    "EQ-0005": "running",
    "EQ-0006": "standby",
    "EQ-0007": "running",
    "EQ-0008": "standby",
    "EQ-0009": "running",
    "EQ-0010": "running",
    "EQ-0011": "running",
    "EQ-0012": "standby",
}

#: 开尔文单位的温度测点（口径冲突 #1）
KELVIN_TEMP_POINTS: frozenset[str] = frozenset({"EQ-0003-TEMP", "EQ-0007-TEMP"})


def device_ref(asset_no: str) -> str:
    """EQ-0001 → M-1001（工单/采集侧内部键）。"""
    idx = int(asset_no.split("-")[1])
    return f"M-{1000 + idx}"


def build_points() -> list[dict[str, Any]]:
    """生成 24 个测点定义（每台设备 2 个，覆盖温度/振动/压力三类）。"""
    points: list[dict[str, Any]] = []
    for asset_no, _name, category, *_ in EQUIPMENT:
        code = f"{asset_no}-TEMP"
        if code in KELVIN_TEMP_POINTS:
            points.append(
                {
                    "point_code": code,
                    "asset_no": asset_no,
                    "medium": "温度",
                    "unit": "K",
                    "normal_min": 293.15,
                    "normal_max": 353.15,
                }
            )
        else:
            points.append(
                {
                    "point_code": code,
                    "asset_no": asset_no,
                    "medium": "温度",
                    "unit": "℃",
                    "normal_min": 20.0,
                    "normal_max": 80.0,
                }
            )
        if category in ("泵类", "电机", "压缩机", "风机"):
            points.append(
                {
                    "point_code": f"{asset_no}-VIB",
                    "asset_no": asset_no,
                    "medium": "振动",
                    "unit": "mm/s",
                    "normal_min": 0.0,
                    "normal_max": 4.5,
                }
            )
        else:
            points.append(
                {
                    "point_code": f"{asset_no}-PRESSURE",
                    "asset_no": asset_no,
                    "medium": "压力",
                    "unit": "MPa",
                    "normal_min": 0.3,
                    "normal_max": 0.8,
                }
            )
    return points


def _reading_specs(now: datetime) -> list[tuple[str, float, float, datetime | None, float]]:
    """每个测点的读数生成参数: (point_code, base, amp, spike_from, spike_val)。

    单位与 `build_points()` 一致；K 测点的 base 也是 K（如 323.15K ≈ 50℃）。
    """
    specs: list[tuple[str, float, float, datetime | None, float]] = []
    for p in build_points():
        code = p["point_code"]
        asset_no = p["asset_no"]
        medium = p["medium"]
        if medium == "温度":
            if code == "EQ-0001-TEMP":
                specs.append((code, 55.0, 10.0, now - timedelta(hours=3), 190.0))
            elif code == "EQ-0003-TEMP":
                specs.append((code, 323.15, 10.0, now - timedelta(hours=3), 465.0))
            elif code == "EQ-0007-TEMP":
                specs.append((code, 330.15, 6.0, None, 0.0))
            elif p["unit"] == "K":
                specs.append((code, 323.15, 8.0, None, 0.0))
            else:
                specs.append((code, 52.0, 8.0, None, 0.0))
        elif medium == "振动":
            if code == "EQ-0001-VIB":
                specs.append((code, 2.6, 0.6, now - timedelta(hours=2), 8.5))
            elif code == "EQ-0010-VIB":
                specs.append((code, 3.0, 0.8, now - timedelta(hours=6), 8.4))
            else:
                specs.append((code, 2.5, 0.6, None, 0.0))
        else:  # 压力 MPa
            if code == "EQ-0007-PRESSURE":
                specs.append((code, 0.55, 0.1, now - timedelta(hours=1), 1.25))
            else:
                specs.append((code, 0.55, 0.1, None, 0.0))
        # asset_no 仅用于调试可读性，这里不参与 SQL
        _ = asset_no
    return specs


def _alarm_rows(now: datetime) -> list[tuple[Any, ...]]:
    """报警种子（>=20 条；最近有 active 报警用于演练）。"""
    rows: list[tuple[Any, ...]] = []
    # 最近活跃报警（用于告警处置演示）
    recent = [
        ("M-1001", "EQ-0001-TEMP", "ALM-TEMP-HIGH", "critical", "1号主循环泵轴承温度高", "active", 12),
        ("M-1001", "EQ-0001-VIB", "ALM-VIB-HIGH", "major", "1号主循环泵振动有效值高", "active", 8),
        ("M-1003", "EQ-0003-TEMP", "ALM-TEMP-HIGH", "critical", "3号工艺循环泵温度高（测点单位 K）", "active", 15),
        ("M-1007", "EQ-0007-PRESSURE", "ALM-PRESSURE-HIGH", "major", "1号板式换热器压力高", "active", 20),
        ("M-1010", "EQ-0010-VIB", "ALM-VIB-HIGH", "major", "2号冷却风机振动高", "active", 35),
    ]
    for dev, point, code, severity, msg, status, minutes_ago in recent:
        rows.append((now - timedelta(minutes=minutes_ago), dev, point, code, severity, msg, status))
    # 历史报警（跨 30 天，状态混合）
    history = [
        ("M-1002", "EQ-0002-TEMP", "ALM-TEMP-HIGH", "major", "2号主循环泵温度偏高", "acknowledged", 1.2),
        ("M-1002", "EQ-0002-VIB", "ALM-VIB-HIGH", "minor", "2号主循环泵振动瞬时升高", "closed", 2.4),
        ("M-1004", "EQ-0004-TEMP", "ALM-TEMP-HIGH", "major", "1号主电机温度偏高", "closed", 3.1),
        ("M-1004", "EQ-0004-VIB", "ALM-VIB-HIGH", "minor", "1号主电机振动偏高", "acknowledged", 4.5),
        ("M-1005", "EQ-0005-TEMP", "ALM-TEMP-HIGH", "major", "1号空压机排气温度偏高", "closed", 5.2),
        ("M-1005", "EQ-0005-VIB", "ALM-VIB-HIGH", "minor", "1号空压机振动偏高", "closed", 6.8),
        ("M-1006", "EQ-0006-TEMP", "ALM-TEMP-HIGH", "minor", "2号空压机温度偏高", "closed", 8.0),
        ("M-1006", "EQ-0006-VIB", "ALM-VIB-HIGH", "minor", "2号空压机振动偏高", "closed", 9.3),
        ("M-1007", "EQ-0007-TEMP", "ALM-TEMP-HIGH", "minor", "1号板式换热器温度偏高", "closed", 10.1),
        ("M-1008", "EQ-0008-PRESSURE", "ALM-PRESSURE-LOW", "minor", "2号板式换热器压力偏低", "closed", 11.4),
        ("M-1008", "EQ-0008-PRESSURE", "ALM-PRESSURE-HIGH", "major", "2号板式换热器压力偏高", "acknowledged", 12.7),
        ("M-1009", "EQ-0009-VIB", "ALM-VIB-HIGH", "major", "1号冷却风机振动偏高", "closed", 13.9),
        ("M-1009", "EQ-0009-TEMP", "ALM-TEMP-HIGH", "minor", "1号冷却风机温度偏高", "closed", 15.0),
        ("M-1010", "EQ-0010-TEMP", "ALM-TEMP-HIGH", "minor", "2号冷却风机温度偏高", "closed", 16.2),
        ("M-1011", "EQ-0011-PRESSURE", "ALM-PRESSURE-LOW", "major", "主蒸汽阀门前后压差低", "acknowledged", 18.5),
        ("M-1011", "EQ-0011-TEMP", "ALM-TEMP-HIGH", "minor", "主蒸汽阀门温度偏高", "closed", 20.0),
        ("M-1012", "EQ-0012-PRESSURE", "ALM-PRESSURE-LOW", "minor", "循环水阀门压力偏低", "closed", 22.3),
        ("M-1001", "EQ-0001-TEMP", "ALM-TEMP-HIGH", "major", "1号主循环泵温度短时超限", "closed", 24.5),
        ("M-1003", "EQ-0003-TEMP", "ALM-TEMP-HIGH", "major", "3号工艺循环泵温度短时超限", "closed", 26.0),
        ("M-1002", "EQ-0002-TEMP", "ALM-TEMP-HIGH", "minor", "2号主循环泵温度短时偏高", "closed", 27.5),
    ]
    for dev, point, code, severity, msg, status, days_ago in history:
        rows.append(
            (now - timedelta(days=days_ago), dev, point, code, severity, msg, status)
        )
    return rows


def _work_order_rows(now: datetime) -> list[tuple[Any, ...]]:
    """>=15 张检修工单（全部用 M-* 侧键，asset_no 留空 ⇒ 必须靠映射表对齐）。"""
    rows: list[tuple[Any, ...]] = []
    types = ("故障检修", "计划检修", "临时停机")
    priorities = ("P1", "P2", "P3")
    statuses = ("open", "in_progress", "done", "cancelled")
    descriptions = (
        "循环泵轴承温度高，安排停机检修",
        "振动有效值超限，检查叶轮动平衡",
        "换热器压力异常，检查密封与管路",
        "电机温升偏高，检查润滑与冷却",
        "空压机例行检修与滤芯更换",
        "冷却风机振动排查与紧固",
        "阀门压力异常，检查阀芯与执行机构",
        "泵体噪声增大，排查汽蚀与入口压力",
        "轴承润滑脂更换",
        "测点仪表校验与接线检查",
        "密封垫片更换",
        "联轴器对中检查",
        "例行巡检发现渗漏，安排消缺",
        "高压开关柜巡检",
        "备用泵切换试验",
        "年度大修计划项",
        "紧急停机消缺",
        "温度测点线路检查",
    )
    for i in range(1, 19):
        asset_no = f"EQ-{((i - 1) % 12) + 1:04d}"
        created = now - timedelta(days=(18 - i) * 1.4, hours=i)
        status = statuses[(i - 1) % len(statuses)]
        closed = created + timedelta(hours=6 + i * 2) if status in ("done", "cancelled") else None
        rows.append(
            (
                device_ref(asset_no),  # device_ref M-*
                None,  # asset_no 留空（口径冲突 #2：依赖 MES 映射表）
                types[(i - 1) % len(types)],
                priorities[(i - 1) % len(priorities)],
                status,
                f"{descriptions[(i - 1) % len(descriptions)]}（{asset_no}）",
                created,
                closed,
            )
        )
    return rows


def _inspection_rows(now: datetime) -> list[tuple[Any, ...]]:
    """巡检/检修记录（挂在 1..18 工单中的若干张上）。"""
    rows: list[tuple[Any, ...]] = []
    for i in range(1, 11):
        wo_id = i * 2 - 1  # 1,3,5,...,19 → 取奇数工单
        if wo_id > 18:
            wo_id = 18
        asset_no = f"EQ-{((wo_id - 1) % 12) + 1:04d}"
        rows.append(
            (
                wo_id,
                asset_no,
                f"巡检员{((i - 1) % 4) + 1}",
                now - timedelta(days=(10 - i) * 2, hours=3),
                "正常" if i % 3 else "发现异常已消缺",
                "巡检记录种子" if i % 3 else "更换备件并复核",
            )
        )
    return rows


# ============================================================
# 写入
# ============================================================


def seed_equipment_ops(
    conn: Any | None = None,
    *,
    now: datetime | None = None,
    days: int = 30,
) -> dict[str, int]:
    """幂等写入设备运维模拟数据；返回各表行数摘要。

    `days` 默认 30（生产/演示口径 = 30 天 1 分钟粒度）；测试可用更短窗口
    加速幂等性验证，不改变种子口径本身。
    """
    reference = now or datetime.now(timezone.utc).replace(second=0, microsecond=0)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    if days < 1:
        raise ValueError("days 必须 >= 1")
    start = reference - timedelta(days=days)

    own = conn is None
    conn = conn or dbx.connect()
    try:
        # ---- 参考数据表整体重灌（幂等） ----
        conn.execute(
            "TRUNCATE TABLE "
            "scada.readings, scada.alarms, "
            "work_order.inspection_records, work_order.work_orders, "
            "eam.measurement_points, eam.device_key_map, eam.equipment "
            "RESTART IDENTITY"
        )

        # eam.equipment
        conn.executemany(
            "INSERT INTO eam.equipment(asset_no, name, category, criticality, location, parent_asset_no) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            EQUIPMENT,
        )

        # eam.measurement_points
        points = build_points()
        conn.executemany(
            "INSERT INTO eam.measurement_points(point_code, asset_no, medium, unit, normal_min, normal_max) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    p["point_code"],
                    p["asset_no"],
                    p["medium"],
                    p["unit"],
                    p["normal_min"],
                    p["normal_max"],
                )
                for p in points
            ],
        )

        # eam.device_key_map（口径冲突 #2 的对齐依据）
        conn.executemany(
            "INSERT INTO eam.device_key_map(device_ref, asset_no, note) VALUES (?, ?, ?)",
            [
                (device_ref(a[0]), a[0], "MES 设备映射表：工单/采集侧键 → EAM 台账主键")
                for a in EQUIPMENT
            ],
        )

        # scada.readings：24 测点 × 30 天 × 1 分钟
        specs = _reading_specs(reference)
        placeholders = ", ".join(
            "(?::text, ?::double precision, ?::double precision, ?::timestamptz, ?::double precision)"
            for _ in specs
        )
        reading_params: list[Any] = []
        for code, base, amp, spike_from, spike_val in specs:
            reading_params.extend([code, base, amp, spike_from, spike_val])
        reading_params.extend([start, reference])
        conn.execute(
            "WITH pts(point_code, base, amp, spike_from, spike_val) AS (VALUES "
            + placeholders
            + ") "
            "INSERT INTO scada.readings(ts, point_code, value) "
            "SELECT gs, p.point_code, "
            "  CASE WHEN p.spike_from IS NOT NULL AND gs >= p.spike_from "
            "       THEN p.spike_val + 2.0 * sin(extract(epoch FROM gs) / 911.0) "
            "       ELSE p.base + p.amp * sin(2.0 * pi() * extract(epoch FROM gs) / 86400.0) "
            "            + 0.3 * sin(extract(epoch FROM gs) / 137.0) END "
            "FROM pts p CROSS JOIN generate_series(?::timestamptz, ?::timestamptz, interval '1 minute') AS gs",
            reading_params,
        )

        # scada.alarms
        alarms = _alarm_rows(reference)
        conn.executemany(
            "INSERT INTO scada.alarms(alarm_time, device_key, point_code, alarm_code, severity, message, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            alarms,
        )

        # work_order.work_orders
        work_orders = _work_order_rows(reference)
        conn.executemany(
            "INSERT INTO work_order.work_orders(device_ref, asset_no, type, priority, status, description, created_at, closed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            work_orders,
        )

        # work_order.inspection_records
        inspections = _inspection_rows(reference)
        conn.executemany(
            "INSERT INTO work_order.inspection_records(work_order_id, asset_no, inspector, inspected_at, result, notes) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            inspections,
        )

        # ops.device_state：只补缺，不覆盖运行态
        conn.executemany(
            "INSERT INTO ops.device_state(asset_no, state, last_command_id, updated_at) "
            "VALUES (?, ?, NULL, now()) ON CONFLICT (asset_no) DO NOTHING",
            [(a[0], INITIAL_STATES[a[0]]) for a in EQUIPMENT],
        )

        conn.commit()

        counts: dict[str, int] = {}
        for table in (
            "eam.equipment",
            "eam.measurement_points",
            "eam.device_key_map",
            "scada.readings",
            "scada.alarms",
            "work_order.work_orders",
            "work_order.inspection_records",
            "ops.device_state",
        ):
            row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
            counts[table] = int(row[0]) if row else 0
        return counts
    except Exception:
        conn.rollback()
        raise
    finally:
        if own:
            conn.close()


def main() -> int:
    counts = seed_equipment_ops()
    print("[seed_equipment_ops] 写入完成:")
    for table, count in counts.items():
        print(f"  {table}: {count}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
