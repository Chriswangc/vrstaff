"""M07/M20：管理端角色/团队写入操作进入统一审计。"""

from __future__ import annotations

import uuid


def test_team_and_role_writes_are_audited():
    from app.modules.admin import router as admin
    from app.api.deps import UserContext
    from app.storage import dbx

    suffix = uuid.uuid4().hex[:8]
    actor = UserContext(id="audit_actor", username="admin", roles=["admin"], permissions=set())
    team = admin.create_team(
        admin.CreateTeamRequest(name=f"审计团队 {suffix}", description="audit"), actor
    )
    role = admin.create_role(
        admin.CreateRoleRequest(name=f"审计角色 {suffix}", description="", permission_ids=[]), actor
    )
    conn = dbx.connect()
    try:
        actions = {
            row[0]
            for row in conn.execute(
                "SELECT action FROM operation_logs WHERE resource_id IN (?, ?)",
                (team["team_id"], role["role_id"]),
            ).fetchall()
        }
    finally:
        conn.close()
    assert {"admin.team.create", "admin.role.create"} <= actions
