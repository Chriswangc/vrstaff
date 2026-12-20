"""临时排查：bus 走完 insert_action 后动作行为什么查不到。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
from app.storage import dbx
from app.tasks import repo

repo.ensure_schema()

tid = repo.create_task(
    title="dbg2",
    employee_id="it_support",
    goal="g",
    acceptance_criteria="",
    created_by="admin",
    source="manual",
)
print("STEP1 task:", tid)


def raw(tag: str) -> None:
    conn = dbx.connect()
    try:
        n = conn.execute("SELECT count(*) FROM task_actions").fetchone()
        rows = conn.execute(
            "SELECT id, task_id, status FROM task_actions ORDER BY id DESC LIMIT 3"
        ).fetchall()
        print(tag, "raw count:", tuple(n), "rows:", [tuple(r) for r in rows])
    finally:
        conn.close()


raw("STEP2 after create_task:")

bus = ActionBus(executor=lambda t, a: "ok")
with action_scope(
    ActionContext(task_id=tid, step_index=0, requested_by="admin", task_status="EXECUTING")
):
    out = bus.invoke(
        ActionRequest(
            task_id=tid,
            step_index=0,
            requested_by="admin",
            tool_name="bash",
            args={"command_name": "ls", "args": []},
            declared_risk="DESTRUCTIVE",
            server_id="shell",
        )
    )
print("STEP3 outcome:", out.status, "action_id:", out.action_id, "err:", out.error)
raw("STEP4 after invoke:")
print("STEP5 list_actions:", repo.list_actions(tid))
