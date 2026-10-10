"""
================================================================
脚本名: scripts/dev/probe_perm_end_to_end.py — 权限在**真实链路**上到底哪一步漏
================================================================

已排除的:
  · 纯函数层正确 (probe_permission_leak.py: viewer vs internal = False,
    admin vs internal = True, 五路策略里 bm25/vector/graph 都是 scoped)

仍未排除的 —— E2E 那条红了(viewer 在 sources 里看到了 internal 文档),
有两种完全不同的病因, 修法不一样:

  A. **测试自己的问题**: 我直接 UPDATE SQLite 把密级改成 internal,
     但对话链读的可能不是同一行/同一个库(或者 ingestion 用的是另一份
     documents 表), 于是 viewer 看到的其实是**仍为 public 的那份**,
     判定"有权"完全正确 → 这不是泄漏, 是我的测试没造出前置条件。
     ⚠️ 这是最可能的情况: E2E 里改的是 SQLITE_PATH 指向的库,
        而 Milvus 里的向量**没变**; 权限只在业务层生效, 所以只要
        SQLite 生效了就不该漏 —— 反过来说, 如果漏了, 很可能就是
        SQLite 没生效。

  B. **真泄漏**: 下推或融合阶段缺了一路, viewer 真的拿到了 internal 内容。

判别方法: 直接查 SQLite 里那行的当前密级 —— 如果还是 public, 就是 A。
这一步必须做, 否则就会去"修"一个其实不存在的缺陷(本项目吃过这种亏)。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_perm_end_to_end.py
================================================================
"""

import os
import sqlite3
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    import app.config as cfg

    db = cfg.settings.SQLITE_PATH
    print(f"[probe] SQLite = {db}")
    if not os.path.exists(db):
        print("[probe] 数据库不存在 —— E2E 已把它清在临时目录, 需在 E2E 跑完后立刻执行")
        return 2

    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(
            "SELECT id, name, security_level, doc_status, chunk_count "
            "FROM documents ORDER BY created_at DESC LIMIT 8"
        ).fetchall()
    except Exception as e:  # noqa: BLE001
        print(f"[probe] 查询失败: {type(e).__name__}: {e}")
        return 2
    finally:
        conn.close()

    print(f"[probe] 最近 {len(rows)} 条文档:")
    for r in rows:
        print(f"[probe]   id={r[0]} name={r[1]} sec={r[2]!r} status={r[3]!r} chunks={r[4]}")

    secrets = [r for r in rows if r[2] == "internal"]
    publics = [r for r in rows if r[2] == "public"]
    print(f"\n[probe] internal 密级文档: {len(secrets)} 条, public: {len(publics)} 条")

    print("\n[probe] ==== 结论 ====")
    if not secrets:
        print("[probe] ⚠️ 库里**没有** internal 密级的文档 ——")
        print("[probe]    说明 E2E 里的 UPDATE 没生效(或被 ingestion 覆盖回去了),")
        print("[probe]    那条 E2E 红是**测试前置条件没造出来**, 不是权限泄漏。")
        print("[probe]    → 要改的是测试(确认改的库与后端读的是同一个), 别去改产品。")
        return 1
    print("[probe] ✅ 库里有 internal 密级文档 —— 前置条件成立。")
    print("[probe]    若 E2E 仍显示泄漏, 则下推/融合阶段确实缺了一路, 需要继续查。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
