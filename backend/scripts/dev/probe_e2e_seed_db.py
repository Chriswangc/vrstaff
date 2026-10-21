"""
================================================================
probe_e2e_seed_db.py — 看一眼 E2E 隔离库里到底有没有 seed 数据
================================================================

为什么要有这个探针:
  浏览器级回归里「用户列表」用例偶发找不到 admin 行, 而登录用例是过的
  (storageState 能拿到 token, 说明 admin 用户确实存在)。于是矛盾摆在面前:
    · 能登录  → users 表里有 admin
    · 列不出来 → 要么列表接口没返回, 要要么列表接口 500
  与其猜, 不如直接把隔离库打开看: 表在不在、行在不在、user_roles 的 schema
  是不是我们以为的那份。

用法:
  cd backend && PYTHONUTF8=1 .venv/Scripts/python.exe -u scripts/dev/probe_e2e_seed_db.py <db路径>
================================================================
"""

import sqlite3
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    db = Path(sys.argv[1])
    if not db.exists():
        print(f"库不存在: {db}")
        return 1

    conn = sqlite3.connect(str(db))
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        print(f"库: {db}")
        print(f"表 ({len(tables)}): {tables}")

        if "users" in tables:
            rows = conn.execute("SELECT id, username, status FROM users").fetchall()
            print(f"users 行数={len(rows)}: {rows}")

        for name in ("user_roles", "roles", "teams"):
            if name in tables:
                ddl = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE name=?", (name,)
                ).fetchone()
                print(f"\n--- {name} schema ---\n{ddl[0] if ddl else '(无)'}")
                try:
                    print(f"{name} 行数={conn.execute(f'SELECT count(*) FROM {name}').fetchone()[0]}")
                except Exception as exc:
                    print(f"{name} 计数失败: {type(exc).__name__}: {exc}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
