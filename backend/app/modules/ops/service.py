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


@lru_cache(maxsize=8)
def _tool_module(tool_name: str):
    pack = get_active_pack()
    server = next((item for item in pack.mcp_servers if tool_name in item.tool_map), None)
    if server is None:
        raise RuntimeError(f"当前包未声明工具 {tool_name} 的 MCP server")
    script = next((arg for arg in server.args if arg.endswith(".py")), "")
    path = Path(pack.root) / script
    spec = importlib.util.spec_from_file_location("vrstaff_ops_write_tools", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载工具 {tool_name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, server.id


def invoke_tool(
    user: UserContext,
    *,
    tool_name: str,
    action_id: str,
    args: dict[str, Any],
    risk: str,
    permission: str = "equipment:operate",
) -> dict[str, Any]:
    module, server_id = _tool_module(tool_name)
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
            server_id=server_id,
            declared_risk=risk,
            requested_by=user.id,
            # 人工界面作用域：调用者已通过 equipment:operate 权限闸；EXTERNAL 动作由策略主体
            # 记录为已获操作授权，仍需通过接下来的风险/领域/联锁闸并进入同一动作账本。
            approved_by="policy:manual_ui" if risk == "EXTERNAL" else None,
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
