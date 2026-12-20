"""M08：报警确认与工单写操作，统一经 ActionBus 与设备工具执行器。"""

from __future__ import annotations

import importlib.util
import json
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.agent.actions.bus import ActionBus, ActionRequest
from app.api.deps import UserContext
from app.modules.common.errors import ApiError
from app.packs.runtime import get_active_pack


@lru_cache(maxsize=1)
def _tool_module():
    path = Path(get_active_pack().root) / "tools" / "work_order_ops_server.py"
    spec = importlib.util.spec_from_file_location("vrstaff_ops_write_tools", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 work_order_ops 工具")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invoke_tool(
    user: UserContext,
    *,
    tool_name: str,
    action_id: str,
    args: dict[str, Any],
    risk: str,
    permission: str = "equipment:operate",
) -> dict[str, Any]:
    module = _tool_module()
    from app.config import settings

    # 包工具按设计只读环境变量；进程内复用时把唯一配置源 settings 注入进去。
    module._dsn = lambda: settings.PG_DSN

    def executor(_name: str, payload: dict[str, Any]) -> str:
        text = getattr(module, tool_name)(**payload)
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return text
        if isinstance(parsed, dict) and parsed.get("error"):
            raise RuntimeError(str(parsed["error"]))
        return text

    bus = ActionBus(executor=executor)
    outcome = bus.invoke(
        ActionRequest(
            task_id=f"human:{uuid.uuid4()}",
            tool_name=tool_name,
            args=args,
            server_id="work_order_ops",
            declared_risk=risk,
            requested_by=user.id,
            task_status="EXECUTING",
            action_id=action_id,
            permission=permission,
            permissions=tuple(user.permissions),
            approval="auto" if risk == "WRITE" else "required",
        )
    )
    if outcome.status not in {"EXECUTED", "PENDING_APPROVAL"}:
        raise ApiError(422, "ops.action.rejected", outcome.reason or "动作被拒绝")
    parsed: Any = outcome.result
    if outcome.status == "EXECUTED" and outcome.result:
        try:
            parsed = json.loads(outcome.result)
        except ValueError:
            parsed = outcome.result
    return {
        "status": outcome.status,
        "needs_approval": outcome.needs_approval,
        "reason": outcome.reason,
        "action_row_id": outcome.action_id,
        "result": parsed,
    }
