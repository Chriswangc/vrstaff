"""
================================================================
模块名: app/data/state.py
作用: 设备运行状态（ops.device_state）的读写 —— 带乐观并发条件
级别: L1 · 四层地基
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.3 / §四（并发语义）
设计思路:
  1. ⭐ 状态是运行态的唯一真相源；`updated_at` 同时充当乐观并发版本。
     调用方若带 `expected_updated_at`，条件更新 0 行 ⇒ 抛 `StateConflict`，
     由上层决定重查或放弃，不静默覆盖别人的修改。
  2. ⚠️ 时间统一用数据库 `now()`（UTC），不依赖应用机本地时间。
  3. 每次写入把 `last_command_id` 落库，供审计与执行后复核定位动作。
运行方式:
  from app.data import state
  state.set_device_state("EQ-0001", "maintenance", last_command_id="act-1")
================================================================
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.storage import dbx

#: 契约声明允许的设备状态（与 ontology.yaml 的 states 段一致）
VALID_STATES: frozenset[str] = frozenset(
    {"running", "standby", "fault", "maintenance", "decommissioned"}
)


class StateConflict(RuntimeError):
    """乐观并发失败：设备状态在读取后已被其他动作修改。"""


class InvalidState(ValueError):
    """状态不在契约白名单内。"""


def _row_dict(row: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, datetime) and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        out[key] = value
    return out


def get_device_state(asset_no: str, *, conn: Any | None = None) -> dict[str, Any] | None:
    """读取设备当前状态（不存在返回 None）。"""
    if not isinstance(asset_no, str) or not asset_no.strip():
        raise ValueError("asset_no 不能为空")
    own = conn is None
    conn = conn or dbx.connect()
    try:
        cur = conn.execute(
            "SELECT asset_no, state, last_command_id, updated_at "
            "FROM ops.device_state WHERE asset_no = ?",
            (asset_no.strip(),),
        )
        row = cur.fetchone()
        return _row_dict(row) if row is not None else None
    finally:
        if own:
            conn.close()


def set_device_state(
    asset_no: str,
    state: str,
    *,
    last_command_id: str | None = None,
    expected_updated_at: datetime | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    """更新（或首次写入）设备状态，返回更新后的行。

    ⚠️ 带 `expected_updated_at` 时走 CAS：`UPDATE ... WHERE updated_at = ?`；
       0 行 ⇒ `StateConflict`（不覆盖）。若行不存在则插入（首次初始化）。
    """
    if not isinstance(asset_no, str) or not asset_no.strip():
        raise ValueError("asset_no 不能为空")
    if state not in VALID_STATES:
        raise InvalidState(f"非法设备状态 {state!r}（允许: {sorted(VALID_STATES)}）")
    asset_no = asset_no.strip()
    own = conn is None
    conn = conn or dbx.connect()
    try:
        existing = get_device_state(asset_no, conn=conn)
        if existing is None:
            if expected_updated_at is not None:
                raise StateConflict(f"设备 {asset_no} 状态行不存在，无法按期望时间更新")
            conn.execute(
                "INSERT INTO ops.device_state(asset_no, state, last_command_id, updated_at) "
                "VALUES (?, ?, ?, now())",
                (asset_no, state, last_command_id or ""),
            )
        else:
            if expected_updated_at is not None:
                expected = (
                    expected_updated_at
                    if expected_updated_at.tzinfo
                    else expected_updated_at.replace(tzinfo=timezone.utc)
                )
                cur = conn.execute(
                    "UPDATE ops.device_state SET state = ?, last_command_id = ?, updated_at = now() "
                    "WHERE asset_no = ? AND updated_at = ?",
                    (state, last_command_id or "", asset_no, expected),
                )
                if cur.rowcount != 1:
                    raise StateConflict(
                        f"设备 {asset_no} 状态已被其他动作修改（期望 updated_at={expected.isoformat()}）"
                    )
            else:
                conn.execute(
                    "UPDATE ops.device_state SET state = ?, last_command_id = ?, updated_at = now() "
                    "WHERE asset_no = ?",
                    (state, last_command_id or "", asset_no),
                )
        conn.commit()
        updated = get_device_state(asset_no, conn=conn)
        assert updated is not None
        return updated
    except Exception:
        conn.rollback()
        raise
    finally:
        if own:
            conn.close()
