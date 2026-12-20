"""M08 手动 ActionBus 作用域：无 equipment:operate 时权限闸拒绝，不执行工具。"""

from __future__ import annotations

import pytest
from app.api.deps import UserContext


def test_manual_work_order_requires_equipment_operate_before_executor():
    from app.modules.common.errors import ApiError
    from app.modules.ops import service

    user = UserContext(id="u_no_operate", username="viewer", roles=["viewer"], permissions=set())
    with pytest.raises(ApiError) as exc:
        service.invoke_tool(
            user,
            tool_name="create_work_order",
            action_id="create_work_order",
            args={"asset_no": "EQ-0001", "type": "故障检修"},
            risk="EXTERNAL",
        )
    assert exc.value.status_code == 422
    assert "permission:缺少权限 equipment:operate" in exc.value.message
