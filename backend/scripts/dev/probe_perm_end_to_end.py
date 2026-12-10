"""
================================================================
脚本名: scripts/dev/probe_perm_end_to_end.py — 权限在**真实链路**上到底哪一步漏
================================================================

仍可用于判别"E2E 报的权限泄漏是不是真的": 权限隔离 E2E 那条曾红过一次,
报的是 `⚠️ viewer 搜到了 internal 文档`。有两种病因, 修法完全不同:

  A. **测试自己的问题**(实际是这个): 直接改密级时,
     pytest 进程读 .env(生产库), 而 E2E 子进程读 conftest 注入的临时库
     —— 两个进程两个库, 改动落在生产库(那里还没这条文档),
     后端的密级根本没变 → viewer"有权看到"完全正确 → 测试红了。
     ✅ 已修: 改用真实 API `PUT /api/documents/{id}/permissions`,
     并在改完立刻回读断言当前密级(前置条件守卫)。

  B. **真泄漏**: 下推或融合阶段缺了一路, viewer 真的拿到 internal 内容。

判别方法: 查库里那行当前密级 —— 不是 internal 就是 A。
**必须在改产品之前跑这一步**, 否则会去"修"一个并不存在的缺陷。

⚠️ 切片 5.5: 存储底座从 SQLite 换成 PostgreSQL ⇒ 本脚本查 **PG**（`PG_DSN`），
   隔离库口径见 `backend/tests/_pg_isolation.py`（单测 `<库名>_test`，
   E2E `<库名>_e2e`）⇒ 想看 E2E 临时库，用 `PG_DSN=..._e2e` 跑本脚本。
   ⚠️ 不打印 DSN 全文（里面带凭据）。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_perm_end_to_end.py
================================================================
"""

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    import app.config as cfg

    dsn = cfg.settings.PG_DSN
    print(f"[probe] PostgreSQL = {dsn.split('@')[-1]}（凭据不回显）")

    try:
        import psycopg
    except ImportError:
        print("[probe] ⚠️ psycopg 不可用 —— 跑 `pip install psycopg[binary]`")
        return 2

    try:
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, name, security_level, doc_status, chunk_count "
                    "FROM documents ORDER BY created_at DESC LIMIT 8"
                )
                rows = cur.fetchall()
    except Exception as e:  # noqa: BLE001
        print(f"[probe] 查询失败: {type(e).__name__}: {e}")
        return 2

    print(f"[probe] 最近 {len(rows)} 条文档:")
    for r in rows:
        print(f"[probe]   id={r[0]} name={r[1]} sec={r[2]!r} status={r[3]!r} chunks={r[4]}")

    secrets = [r for r in rows if r[2] == "internal"]
    publics = [r for r in rows if r[2] == "public"]
    print(f"\n[probe] internal 密级文档: {len(secrets)} 条, public: {len(publics)} 条")

    print("\n[probe] ==== 结论 ====")
    if not secrets:
        print("[probe] ⚠️ 库里**没有** internal 密级的文档 ——")
        print("[probe]    说明 E2E 里的改动没生效(或被 ingestion 覆盖回去了),")
        print("[probe]    那条 E2E 红是**测试前置条件没造出来**, 不是权限泄漏。")
        print("[probe]    → 要改的是测试(确认改的库与后端读的是同一个), 别去改产品。")
        return 1
    print("[probe] ✅ 库里有 internal 密级文档 —— 前置条件成立。")
    print("[probe]    若 E2E 仍显示泄漏, 则下推/融合阶段确实缺了一路, 需要继续查。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
