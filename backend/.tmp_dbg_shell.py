"""临时排查脚本：审批闭环在 PG 上为什么没有 PENDING_APPROVAL 动作行。"""

import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
from app.tasks import repo

repo.ensure_schema()

tid = repo.create_task(
    title="dbg",
    employee_id="it_support",
    goal="g",
    acceptance_criteria="",
    created_by="admin",
    source="manual",
)
print("created task:", tid)
print("list_tasks:", [t["task_id"] for t in repo.list_tasks(limit=3)])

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
print("outcome status:", out.status, "err:", out.error, "reason:", out.reason)
for a in repo.list_actions(tid):
    print("action row:", a.get("id"), a.get("status"), a.get("risk_level"), a.get("error"))
