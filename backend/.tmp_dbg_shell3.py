"""临时排查：insert_action 之后行去哪了。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.storage import dbx
from app.tasks import repo

repo.ensure_schema()

tid = repo.create_task(
    title="dbg3",
    employee_id="it_support",
    goal="g",
    acceptance_criteria="",
    created_by="admin",
    source="manual",
)


def raw(tag: str) -> None:
    conn = dbx.connect()
    try:
        n = conn.execute("SELECT count(*) FROM task_actions").fetchone()
        print(tag, "raw count:", tuple(n))
    finally:
        conn.close()


raw("A after create_task:")
aid = repo.insert_action(
    task_id=tid,
    step_index=0,
    server_id="shell",
    tool_name="bash",
    args_json="{}",
    risk_level="DESTRUCTIVE",
    status="PENDING_APPROVAL",
    idempotency_key="k-dbg3",
    result_json="{}",
    error=None,
)
print("inserted action id:", aid)
raw("B after insert_action:")

try:
    apid, susp = repo.create_approval_and_suspend_task(
        tid, aid, requested_by="admin", reason="dbg"
    )
    print("approval id:", apid, "suspended:", susp)
except Exception as exc:
    print("create_approval raised:", type(exc).__name__, exc)
raw("C after create_approval_and_suspend_task:")
print("list_actions:", [a["id"] for a in repo.list_actions(tid)])
