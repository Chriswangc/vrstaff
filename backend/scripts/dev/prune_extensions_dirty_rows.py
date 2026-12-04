"""
================================================================
模块名: prune_extensions_dirty_rows.py
作用: 清理 extensions 表的**历史脏数据**（同名重复行 + 测试残留行）
级别: 维护脚本 (幂等, 默认 dry-run)
运行方式:
  python -m scripts.dev.prune_extensions_dirty_rows            # 只报告, 不改数据
  python -m scripts.dev.prune_extensions_dirty_rows --apply    # 执行去重
  python -m scripts.dev.prune_extensions_dirty_rows --apply --disable-suspicious
================================================================
为什么需要这个脚本:
  每次检索都会刷这几行警告:

    [extensions] name 唯一索引创建失败: 库中仍有 4 个同名扩展源 (如 E1, E3, Renamed)
    [graph_rag] 扩展源 ext_xxx 召回失败: ValueError: API 模式需要 config.url 字段
    [graph_rag] 扩展源 ext_xxx 召回失败: RuntimeError: MCP 工具发现失败: ValueError: stdio 模式需要 config.command 字段

  三件事叠在一起:

  1. **写入侧历史上没有 name 唯一约束**, 重复提交同名源会一直追加行
     (实测本机 93 行 / 仅 5 个不同 name)。读侧已做去重
     (extensions.py::_dedup_by_name), 所以**功能正常** —— 但
     UNIQUE 索引建不出来, 于是新行还会继续产生。

  2. 留下的重复行里有**测试/E2E 残留**（名字形如 E1 / E3 / Renamed）,
     它们的 config 是残缺的(url / command 字段缺失), 于是每次检索
     都去调用它们、每次都失败:
       · 日志刷屏 (每次检索 3~75 条)
       · 每个请求多等几次失败调用的时间
       · 检索结果里的 failed_paths 一直带着 extension

  3. 读侧去重按 updated_at DESC 取最新那条, 而写侧 upsert 也按同样规则 ——
     两边一致, 所以**清理时必须用同样的排序**, 否则会删掉用户
     真正编辑过的那一行, 症状是"保存成功但没生效"。

⭐ 为什么默认 dry-run:
  这是**生产数据**。脚本会先报告"将做什么", 由人确认后再 --apply。
  与 prune_env_dead_paths.py 的思路一致: 幂等 + 不碰无关行。

运行方式:
  python -m scripts.dev.prune_extensions_dirty_rows
================================================================
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

#: 内置源 —— 永远不删、不禁用(它们由启动期的 INSERT OR IGNORE 维护)
BUILTIN_NAMES: frozenset[str] = frozenset({
    "WeKnora (内置)",
    "hr_server",
    "finance_server",
    "sales_server",
    "ops_server",
})

#: 疑似测试/E2E 残留的名字。
#: ⭐ 刻意**保守**: 只匹配"明显是测试留下的"形态, 且只**禁用**不删除 ——
#   删除不可逆, 禁用可逆(用户在拓展管理页能改回来)。
SUSPICIOUS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^E\d+$"),          # E1 / E2 / E3 —— E2E 用例名
    re.compile(r"^Renamed"),        # "Renamed" —— 重命名测试的残留
    re.compile(r"^(?i:test)"),      # test / Test...
    re.compile(r"(?i)copy|副本|duplicate"),  # Copy / 副本 / duplicate
)


def _db_path() -> str:
    from app.config import settings

    return settings.SQLITE_PATH


def _conn(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _is_suspicious(name: str) -> bool:
    return any(p.search(name or "") for p in SUSPICIOUS_PATTERNS)


def survey(db_path: str) -> tuple[list[dict], list[dict]]:
    """返回 (重复组, 可疑行)"""
    conn = _conn(db_path)
    try:
        rows = conn.execute(
            "SELECT id, name, enabled, updated_at, created_at, config, type "
            "FROM extensions ORDER BY name, updated_at DESC, created_at DESC"
        ).fetchall()

        groups: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            groups.setdefault(r["name"] or "", []).append(r)

        dup_groups = [
            {"name": name, "rows": rs}
            for name, rs in groups.items()
            if len(rs) > 1
        ]
        suspicious = [
            {
                "id": r["id"],
                "name": r["name"],
                "enabled": bool(r["enabled"]),
                "type": r["type"],
                "is_dup_tail": any(
                    name == r["name"] and r["id"] not in {x["id"] for x in g["rows"][:1]}
                    for name, g in ((g["name"], g) for g in dup_groups)
                ),
            }
            for r in rows
            if _is_suspicious(r["name"] or "") and (r["name"] or "") not in BUILTIN_NAMES
        ]
        return dup_groups, suspicious
    finally:
        conn.close()


def apply_cleanup(db_path: str, disable_suspicious: bool) -> dict:
    """执行清理: 同名只留最新那条; 可疑残留行禁用。返回统计。"""
    conn = _conn(db_path)
    deleted = 0
    disabled = 0
    try:
        # ⭐ 排序与 extensions.py::_dedup_by_name / create_extension 的 upsert
        #   **完全一致** (updated_at DESC, created_at DESC) —— 否则会删掉
        #   用户真正编辑过的那一行, 症状是"保存成功但没生效"。
        rows = conn.execute(
            "SELECT id, name, updated_at, created_at FROM extensions "
            "ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        seen: set[str] = set()
        for r in rows:
            name = r["name"] or ""
            if name in seen:
                if name in BUILTIN_NAMES:
                    continue
                conn.execute("DELETE FROM extensions WHERE id = ?", (r["id"],))
                deleted += 1
            else:
                seen.add(name)

        if disable_suspicious:
            for r in conn.execute(
                "SELECT id, name FROM extensions WHERE enabled = 1"
            ).fetchall():
                if (r["name"] or "") in BUILTIN_NAMES:
                    continue
                if _is_suspicious(r["name"] or ""):
                    conn.execute(
                        "UPDATE extensions SET enabled = 0 WHERE id = ?", (r["id"],)
                    )
                    disabled += 1
        conn.commit()
        return {"deleted": deleted, "disabled": disabled}
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="真的改数据 (默认只报告)")
    parser.add_argument(
        "--disable-suspicious",
        action="store_true",
        help="把疑似测试残留的源禁用 (可逆; 删除不可逆, 所以不做)",
    )
    args = parser.parse_args()

    db_path = _db_path()
    print(f"[prune] 数据库: {db_path}")
    if not Path(db_path).exists():
        print("[prune] ❌ 数据库不存在 —— 先跑一次启动流程或 ./start.sh seed")
        return 1

    dup_groups, suspicious = survey(db_path)

    print(f"\n[prune] 同名重复组: {len(dup_groups)}")
    for g in dup_groups:
        keep = g["rows"][0]
        print(f"  · {g['name']!r}: {len(g['rows'])} 行 → 保留 {keep['id']}")
        for r in g["rows"][1:]:
            print(f"      将删除 {r['id']} (updated_at={r['updated_at']})")

    print(f"\n[prune] 疑似测试残留行: {len(suspicious)}")
    for s in suspicious:
        print(
            f"  · {s['id']} name={s['name']!r} type={s['type']} "
            f"enabled={s['enabled']}"
        )

    if not args.apply:
        print("\n[prune] ℹ️ 这是 dry-run —— 加 --apply 才真的改数据。")
        return 0

    stats = apply_cleanup(db_path, args.disable_suspicious)
    print(f"\n[prune] ✅ 已删除重复行 {stats['deleted']} 条, "
          f"禁用残留行 {stats['disabled']} 条")

    # 清理后重建唯一索引 —— 失败就说明还有重复(比如有 name 为 NULL 的行)
    conn = _conn(db_path)
    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_extensions_name ON extensions(name)"
        )
        conn.commit()
        print("[prune] ✅ name 唯一索引已建立 —— 写入侧不会再产生重复行")
    except sqlite3.IntegrityError as e:
        print(f"[prune] ⚠️ 唯一索引仍建不出来: {e}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
