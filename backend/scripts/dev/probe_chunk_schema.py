import sqlite3
import sys

db = sys.argv[1] if len(sys.argv) > 1 else "data/vrstaff.db"
c = sqlite3.connect(db)
print("== tables ==")
for r in c.execute("select name from sqlite_master where type='table' order by name"):
    print(" ", r[0])
for t in ("documents", "document_chunks", "chunks"):
    try:
        cols = [r[1] for r in c.execute(f"pragma table_info({t})")]
    except Exception as e:  # noqa: BLE001
        print(f"{t}: {e}")
        continue
    if cols:
        print(f"== {t} ==", cols)
        try:
            n = c.execute(f"select count(*) from {t}").fetchone()[0]
            print("  rows:", n)
            for row in c.execute(f"select * from {t} limit 2"):
                print("  ", str(row)[:300])
        except Exception as e:  # noqa: BLE001
            print("  count err", e)
