#!/usr/bin/env python
"""
================================================================
脚本名: scripts/migrate_sqlite_to_pg.py
作用: 业务数据一次性搬迁 —— SQLite → PostgreSQL（dump → load → 逐表对账）
级别: 切片 5.3 · 存储层迁移
================================================================

为什么需要这个脚本:
  切片 5.3 之后业务表不再写 SQLite，但**历史数据不能丢**（任务台账、审计流水、
  会话、trace 都是"事后查证"的唯一真相）。
  ⇒ 一次性把存量搬过去，并且**逐表对账**（行数 + 全行内容哈希）。

⭐ 为什么对账要比"行数相等"更强:
  行数相等只能证明"搬过去不少条"，证不了"内容没串行/没截断/没时区错位"。
  本脚本对每张表算**全行归一化后的 md5**：SQLite 侧与 PG 侧分别算，
  不一致就打印差异样本并以非零码退出。
  （这是本项目一贯的纪律：搬数据必须留证据，不能只打一句"迁移成功"。）

⚠️ 时区口径（最容易错的一处）:
  · 绝大多数时间戳列在 SQLite 里是 `datetime.now(UTC).isoformat()` ⇒ **UTC ISO**，
    直接搬；
  · ⚠️ 但 `agent_traces.created_at` 的 SQLite 默认值是
    `datetime('now','localtime')` ⇒ **服务器本地时间**、秒级精度、无时区标记。
    直接当 UTC 搬 ⇒ **每个 trace 的时间戳偏 8 小时**（本机 UTC+8）。
    ⇒ 这张表单独按本地时间解析再换算成 UTC。

⚠️ 布尔列:
  SQLite 侧是 0/1 整数；PG 侧是原生 boolean ⇒ 搬的时候必须转成 True/False，
  否则 psycopg 会报 "column is of type boolean but expression is of type integer"。

用法:
    # 1) 先干跑（只读源库 + 打印计划与对账预期，不写任何东西）
    python scripts/migrate_sqlite_to_pg.py --dry-run
    # 2) 真搬（需要显式 --apply）
    python scripts/migrate_sqlite_to_pg.py --apply
    # 3) 只对账（不搬）
    python scripts/migrate_sqlite_to_pg.py --verify-only

退出码:
    0 = 搬迁成功且逐表对账一致（或 dry-run 通过）
    1 = 有表对账不一致 / 搬迁出错
    2 = 参数错误
================================================================
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

#: 源 SQLite 的默认路径（**一次性**存量搬迁工具的默认值）。
#: ⛔ 切片 5.5 起 `settings.SQLITE_PATH` 已物理删除 ⇒ 这里用字面量。
DEFAULT_SQLITE_SOURCE = "C:/vrstaff-data/sqlite/conversations.db"

#: 搬迁顺序：**父表在前**（外键只有 messages → conversations 一条，
#: 但顺序按依赖排，插错顺序会让 PG 的外键校验失败）。
TABLES: list[str] = [
    "users",
    "teams",
    "roles",
    "permissions",
    "role_permissions",
    "user_roles",
    "conversations",
    "messages",
    "documents",
    "tasks",
    "task_events",
    "task_actions",
    "task_approvals",
    "org_facts",
    "workflows",
    "task_queue",
    "agent_traces",
    "extension_probes",
    "app_settings",
]

#: 每张表的主键列（用于排序与对账定位）
PRIMARY_KEYS: dict[str, list[str]] = {
    "users": ["id"],
    "teams": ["id"],
    "roles": ["id"],
    "permissions": ["id"],
    "role_permissions": ["role_id", "permission_id"],
    "user_roles": ["user_id", "role_id"],
    "conversations": ["id"],
    "messages": ["conversation_id", "id"],
    "documents": ["id"],
    "tasks": ["task_id"],
    "task_events": ["id"],
    "task_actions": ["id"],
    "task_approvals": ["id"],
    "org_facts": ["subject"],
    "workflows": ["workflow_id"],
    "task_queue": ["task_id"],
    "agent_traces": ["id"],
    "extension_probes": ["server_id"],
    "app_settings": ["key"],
}

#: 时间戳列（ISO UTC 字符串 ⇒ timestamptz）
TIMESTAMP_COLUMNS: dict[str, list[str]] = {
    "tasks": ["created_at", "updated_at", "finished_at", "due_at"],
    "task_events": ["created_at"],
    "task_actions": ["approved_at", "created_at", "executed_at"],
    "task_approvals": ["decided_at", "expires_at", "created_at"],
    "org_facts": ["created_at", "updated_at"],
    "workflows": ["created_at", "updated_at"],
    "task_queue": ["claimed_at", "enqueued_at"],
    "conversations": ["created_at", "updated_at"],
    "messages": ["created_at"],
    "documents": ["created_at"],
    "users": ["created_at", "updated_at"],
    "teams": ["created_at"],
    "roles": ["created_at"],
    "agent_traces": ["created_at"],
    "extension_probes": ["probed_at"],
    "app_settings": ["updated_at"],
}

#: ⚠️ SQLite 里存的是**本地时间**（`datetime('now','localtime')`）的列
#:   ⇒ 必须按本地时间解析再换算 UTC，否则每个值偏一个时区偏移。
LOCAL_TIME_COLUMNS: dict[str, list[str]] = {
    "agent_traces": ["created_at"],
}

#: 0/1 整数 ⇒ 原生 boolean 的列
BOOLEAN_COLUMNS: dict[str, list[str]] = {
    "workflows": ["active"],
    "roles": ["is_system"],
    "users": ["must_change_password"],
    "documents": ["is_public"],
    "conversations": ["pending_interrupt"],
}


def _parse_iso(value: str) -> datetime:
    """ISO 字符串（UTC）⇒ aware datetime。"""
    text = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_local(value: str) -> datetime:
    """SQLite `datetime('now','localtime')` 形态（无时区）⇒ 按**本机本地时间**解析再换 UTC。"""
    text = value.strip()
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.astimezone()  # 无时区 ⇒ 视为本地时间（本机 UTC+8）
    return dt.astimezone(UTC)


#: ⭐ 存量库里**坏掉的时间值**（实测: users.created_at 里有一个字面量 't'）。
#:   成因: SQLite 时代的 users 建表语句里布尔默认值是 't'/'f'，
#:   某次插入列数不匹配 ⇒ 布尔字面量落到了 created_at 上。
#:   ⇒ 迁移**不能因为一个坏值就整表不搬**（那会让其余 4 个用户也搬不进去），
#:     但也**不能静默吞掉**（那会让"搬完了"变成假话）⇒
#:     坏值落 NULL（列可空）+ 计入告警清单，最后**显式打印**出来。
BAD_VALUES: list[str] = []

#: ⭐ **兜底修复清单**（坏时间戳用同一行另一个时间戳补上）
#:   ⇒ 每一处都必须**显式打印**：数据被改过这件事不能被吞掉。
REPAIRS: list[str] = []


def _to_bool(value: Any) -> bool | None:
    """SQLite 的 0/1 或 't'/'f'/'true'/'false' ⇒ PG 原生 boolean。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(int(value))
    text = str(value).strip().lower()
    if text in ("t", "true", "1", "yes"):
        return True
    if text in ("f", "false", "0", "no"):
        return False
    return None


def _convert_value(table: str, column: str, value: Any) -> Any:
    """一列的值 → PG 侧形态。"""
    if value is None:
        return None
    if column in BOOLEAN_COLUMNS.get(table, ()):
        parsed = _to_bool(value)
        if parsed is None:
            BAD_VALUES.append(f"{table}.{column} = {value!r}（不是合法布尔）")
            return None
        return parsed
    if column in LOCAL_TIME_COLUMNS.get(table, ()):
        try:
            return _parse_local(str(value))
        except ValueError:
            BAD_VALUES.append(f"{table}.{column} = {value!r}（不是合法时间）")
            return None
    if column in TIMESTAMP_COLUMNS.get(table, ()):
        try:
            return _parse_iso(str(value))
        except ValueError:
            BAD_VALUES.append(f"{table}.{column} = {value!r}（不是合法时间）")
            return None
    return value


def _normalize(value: Any) -> Any:
    """值 → 可哈希的归一形态（两边口径必须一致）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, bool):
        return "t" if value else "f"
    if isinstance(value, (int, float, str)):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _normalize_cell(table: str, column: str, value: Any) -> Any:
    """一格的值 → **两边同口径**的归一形态（⚠️ 必须知道它属于哪一列）。

    ⭐ 为什么不能只按 Python 类型归一:
       → 时间列：SQLite 侧是**字符串**（`'2026-10-20 09:37:22.161182'`，
         本地时间、无时区），PG 侧读出来是 **datetime 对象**（UTC）。
         只按类型归一会得到两种形态 ⇒ 内容明明一样也判成"不一致"。
       → 布尔列：SQLite 侧可能是 `1` / `'t'`，PG 侧是 `True` ⇒ 同理。
       ⇒ 所以归一必须**按列**做：先按该列的口径解析，再统一成 UTC ISO / 't'·'f'。
    """
    if value is None:
        return None
    if column in BOOLEAN_COLUMNS.get(table, ()):
        parsed = _to_bool(value)
        return "t" if parsed else ("f" if parsed is not None else _normalize(value))
    if column in LOCAL_TIME_COLUMNS.get(table, ()):
        try:
            return _parse_local(str(value)).isoformat()
        except ValueError:
            return _normalize(value)
    if column in TIMESTAMP_COLUMNS.get(table, ()):
        try:
            return _parse_iso(str(value)).isoformat()
        except ValueError:
            return _normalize(value)
    return _normalize(value)


def _fallback_timestamp(
    table: str, raw_row: dict, target: str
) -> tuple[str, datetime] | None:
    """坏时间戳的兜底：同一行里**另一个能解析**的时间戳。

    ⭐ 为什么允许兜底而不是直接丢行:
       → 实测存量 `users` 里有 2 行的 `created_at` 落着布尔字面量 `'t'`
         （SQLite 不校验时间格式，只校验 NOT NULL），
         而 PG 侧那一列 NOT NULL ⇒ 丢行 = **真的丢用户**。
       → 兜底用的是**同一行的另一个时间戳**（优先 updated_at），
         不是凭空造一个值；且每一次兜底都会被**显式登记**（见 REPAIRS）。
       → 供体列按**自己的口径**解析（本地时间列不能按 ISO 解析，反之亦然）。
    """
    donors = TIMESTAMP_COLUMNS.get(table, ())
    # 优先 updated_at（语义上最接近"这条记录最后一次被写的时间"）
    ordered = [c for c in ("updated_at", "created_at") if c in donors]
    ordered += [c for c in donors if c not in ordered]
    for column in ordered:
        if column == target:
            continue
        value = raw_row.get(column)
        if value is None:
            continue
        try:
            if column in LOCAL_TIME_COLUMNS.get(table, ()):
                return column, _parse_local(str(value))
            return column, _parse_iso(str(value))
        except ValueError:
            continue
    return None


def _repair_not_null(
    table: str, row: dict, columns: list[str], values: tuple
) -> tuple | None:
    """一行被 PG 以 NOT NULL 违例拒了 ⇒ 用**同一行另一个时间戳**兜底后重试。

    返回修好的 values；修不了就返回 None（那行只能跳过）。
    ⚠️ 每次兜底都会记进 REPAIRS（末尾**显式打印**）——
       静默改数据 = 让"搬完了"变成假话。
    """
    for target in TIMESTAMP_COLUMNS.get(table, ()):
        if target not in columns:
            continue
        idx = columns.index(target)
        if values[idx] is not None:
            continue  # 这一列有值 ⇒ NOT NULL 违例不是它引起的
        found = _fallback_timestamp(table, row, target)
        if found is None:
            continue
        donor, parsed = found
        new_values = list(values)
        new_values[idx] = parsed
        REPAIRS.append(
            f"{table}.{target}: 坏值 {row.get(target)!r} → 兜底取同一行 {donor}"
            f" = {row.get(donor)!r}"
        )
        return tuple(new_values)
    return None


def _repaired_source_row(table: str, row: dict) -> dict:
    """源行 → **与 PG 侧可比**的形态：坏时间戳用同一行另一个时间戳兜底。

    ⚠️ 为什么对账也要兜底:
       → 兜底后的值**已经写进 PG**（见 _repair_not_null），
         若源侧哈希仍按坏值算 ⇒ 对账必然判 DIFF，
         而那个 DIFF 说的不是"内容不同"，只是"源侧还没被兜底"。
       → 兜底规则**只在这里出现一份**（_fallback_timestamp），
         写入侧与对账侧共用 ⇒ 两边口径不会漂。
    """
    out = dict(row)
    for column in TIMESTAMP_COLUMNS.get(table, ()):
        if column not in out or out[column] is None:
            continue
        try:
            if column in LOCAL_TIME_COLUMNS.get(table, ()):
                _parse_local(str(out[column]))
            else:
                _parse_iso(str(out[column]))
            continue
        except ValueError:
            pass
        found = _fallback_timestamp(table, row, column)
        if found is not None:
            out[column] = found[1]
    return out


def _row_hash(row: dict, columns: list[str], table: str) -> str:
    payload = json.dumps(
        {c: _normalize_cell(table, c, row.get(c)) for c in columns},
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def _table_hash(rows: list[dict], columns: list[str], table: str) -> str:
    """表级哈希 = 逐行哈希按主键排序后折叠。

    ⚠️ 两个口径必须严格一致，否则"内容相同"会误判成"内容不同"：
      · 列集合取**两侧的交集** —— PG 侧可能有 SQLite 没有的列
        （如 documents.pack_id 是切片 5 新增的，源库里根本不存在），
        拿并集去比 ⇒ 源侧恒为 None、目标侧为 '' ⇒ 永远对不上；
      · 行顺序按**主键**排 —— 物理顺序在两边不同（dict 顺序也不同）；
      · 值按**列口径**归一（见 _normalize_cell）—— 时间/布尔在两边的
        Python 类型不同，只按类型归一会误判。
    """
    pk = PRIMARY_KEYS.get(table, ["id"])
    ordered = sorted(rows, key=lambda r: tuple(str(r.get(k)) for k in pk))
    per_row = [_row_hash(_repaired_source_row(table, r), columns, table) for r in ordered]
    payload = json.dumps(per_row, ensure_ascii=False, default=str)
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def _sqlite_rows(conn: sqlite3.Connection, table: str) -> tuple[list[str], list[dict]]:
    cur = conn.execute(f"SELECT * FROM {table}")
    columns = [d[0] for d in cur.description] if cur.description else []
    rows = [dict(zip(columns, r, strict=False)) for r in cur.fetchall()]
    return columns, rows


def _pg_rows(cur, table: str, pk: list[str]) -> tuple[list[str], list[dict]]:
    order = ", ".join(pk)
    cur.execute(f"SELECT * FROM {table} ORDER BY {order}")
    columns = [d.name for d in cur.description]
    rows = [dict(zip(columns, r, strict=False)) for r in cur.fetchall()]
    return columns, rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--sqlite",
        default="",
        help="源 SQLite 路径（默认 C:/vrstaff-data/sqlite/conversations.db）",
    )
    parser.add_argument("--apply", action="store_true", help="真搬（默认只干跑）")
    parser.add_argument("--verify-only", action="store_true", help="只对账，不搬")
    parser.add_argument("--dry-run", action="store_true", help="只干跑（默认行为）")
    args = parser.parse_args()

    from app.config import settings

    # ⛔ 切片 5.5：`settings.SQLITE_PATH` 已**物理删除**（SQLite 整体退役）
    #   ⇒ 源路径改成**字面量默认值**，与数据根派生规则脱钩
    #   （这个脚本是**一次性**的存量搬迁工具，跑完即退役）。
    sqlite_path = Path(args.sqlite or DEFAULT_SQLITE_SOURCE)
    if not sqlite_path.exists():
        print(f"[migrate] 源库不存在: {sqlite_path}")
        return 2

    import psycopg

    dsn = settings.PG_DSN
    print(f"[migrate] 源: {sqlite_path}")
    print(f"[migrate] 目标: {dsn.split('@')[-1]}（凭据不回显）")
    mode = "搬迁+对账" if args.apply else ("只对账" if args.verify_only else "干跑")
    print(f"[migrate] 模式: {mode}")

    src = sqlite3.connect(str(sqlite_path))
    src.row_factory = sqlite3.Row

    mismatches: list[str] = []
    moved = 0

    with psycopg.connect(dsn) as dst:
        with dst.cursor() as cur:
            for table in TABLES:
                exists = src.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone()
                if not exists:
                    print(f"[migrate] 跳过 {table}: 源库无此表")
                    continue

                columns, rows = _sqlite_rows(src, table)
                pk = PRIMARY_KEYS.get(table, ["id"])

                # ---------- 搬迁 ----------
                if args.apply and not args.verify_only:
                    # ⚠️ **逐行插**（不是 executemany）:
                    #   存量库里有**坏行**（实测: users.created_at 里落着布尔字面量 't'），
                    #   而 PG 侧那一列是 NOT NULL ⇒ 坏值落 NULL 会整批失败。
                    #   ⇒ 一行一行插, 撞到 NOT NULL 违例就**跳过这一行并记下来**,
                    #     其余行照搬（不能因为一行坏数据让整张表都搬不进去）。
                    placeholders = ", ".join(["%s"] * len(columns))
                    collist = ", ".join(columns)
                    skipped_here = 0
                    repaired_here = 0
                    for row in rows:
                        values = tuple(_convert_value(table, c, row.get(c)) for c in columns)
                        # ⭐ savepoint: 一行失败**只回滚这一行** ——
                        #   没有 savepoint 时, PG 会把整个事务标成 aborted,
                        #   后面所有语句都报 "current transaction is aborted"。
                        cur.execute("SAVEPOINT one_row")
                        try:
                            cur.execute(
                                f"INSERT INTO {table} ({collist}) VALUES ({placeholders}) "
                                "ON CONFLICT DO NOTHING",
                                values,
                            )
                            cur.execute("RELEASE SAVEPOINT one_row")
                            moved += 1
                        except psycopg.errors.NotNullViolation as exc:
                            cur.execute("ROLLBACK TO SAVEPOINT one_row")
                            # ⚠️ NOT NULL 违例多半是**坏时间戳**（存量库 SQLite 不校验时间格式）
                            #   ⇒ 先试"同一行另一个时间戳兜底"（丢行 = 真丢用户），
                            #     修不了才跳过这一行。
                            fixed = _repair_not_null(table, row, columns, values)
                            if fixed is not None:
                                try:
                                    cur.execute(
                                        f"INSERT INTO {table} ({collist}) VALUES ({placeholders}) "
                                        "ON CONFLICT DO NOTHING",
                                        fixed,
                                    )
                                    cur.execute("RELEASE SAVEPOINT one_row")
                                    moved += 1
                                    repaired_here += 1
                                    continue
                                except psycopg.errors.NotNullViolation:
                                    cur.execute("ROLLBACK TO SAVEPOINT one_row")
                            cur.execute("RELEASE SAVEPOINT one_row")
                            skipped_here += 1
                            BAD_VALUES.append(
                                f"{table} 的一行被跳过（NOT NULL 违例: "
                                f"{str(exc).splitlines()[0]}）"
                            )
                    if repaired_here:
                        print(f"[migrate] ↻ {table}: 兜底修复 {repaired_here} 行（见末尾清单）")
                    if skipped_here:
                        print(f"[migrate] ⚠️ {table}: 跳过 {skipped_here} 行（坏值，见末尾清单）")
                    dst.commit()

                # ---------- 对账 ----------
                pg_columns, pg_rows = _pg_rows(cur, table, pk)
                # 列集合取两侧**交集**（PG 可能有源库没有的新列，见 _table_hash）
                common_cols = sorted(set(columns) & set(pg_columns))
                src_hash = _table_hash(rows, common_cols, table)
                pg_hash = _table_hash(pg_rows, common_cols, table)
                src_count, pg_count = len(rows), len(pg_rows)
                same = src_count == pg_count and src_hash == pg_hash
                flag = "OK " if same else "DIFF"
                print(f"[migrate] {flag} {table:<20} sqlite={src_count:<6} pg={pg_count:<6}")
                if not same:
                    mismatches.append(
                        f"{table}: sqlite({src_count}, {src_hash[:8]}) != pg({pg_count}, {pg_hash[:8]})"
                    )
        dst.commit()

    src.close()
    print()
    print(f"[migrate] 搬迁行数: {moved}")
    if BAD_VALUES:
        # ⚠️ 坏值必须**显式报出来**: 静默吞掉会让"搬完了"变成假话
        #   （那一行的 created_at 变成了 NULL，而行数对得上 ⇒ 对账会显示 OK）。
        print(f"[migrate] ⚠️ 存量库里 {len(BAD_VALUES)} 个坏值（已落 NULL，不影响其余行）：")
        for item in BAD_VALUES[:20]:
            print(f"   - {item}")
        if len(BAD_VALUES) > 20:
            print(f"   ...（其余 {len(BAD_VALUES) - 20} 个略）")
    if REPAIRS:
        # ⚠️ 兜底修复必须**显式报出来**: 数据被改过这件事不能被吞掉
        print(f"[migrate] ↻ 兜底修复 {len(REPAIRS)} 处（坏时间戳 → 同一行另一个时间戳）：")
        for item in REPAIRS[:20]:
            print(f"   - {item}")
        if len(REPAIRS) > 20:
            print(f"   ...（其余 {len(REPAIRS) - 20} 个略）")
    if mismatches:
        print("[migrate] ❌ 以下表对账不一致：")
        for m in mismatches:
            print(f"   - {m}")
        return 1
    print("[migrate] ✅ 逐表对账一致（行数 + 全行内容哈希）")
    return 0


def _merged_for_hash(
    rows: list[dict], columns: list[str], table: str
) -> dict:
    """把多行折成"逐行哈希再折成一行哈希"的稳定结构（两边同口径）。

    ⚠️ 为什么不能直接对"行列表"算哈希: dict 的顺序在两边可能不同
       （SQLite 按列定义顺序、PG 按物理顺序）⇒ 必须按**列名排序**后序列化。
    """
    per_row = []
    for row in sorted(rows, key=lambda r: tuple(str(r.get(k)) for k in PRIMARY_KEYS.get(table, ["id"]))):
        per_row.append(_row_hash(row, columns))
    return {"__rows__": per_row}


if __name__ == "__main__":
    raise SystemExit(main())
