"""
================================================================
守卫: **包自带写工具**（work_order_ops）＝ 审批链与领域闸的载体（S4）
================================================================
守什么
------
  1. 包清单里声明了写 server `work_order_ops`，且 8 个写工具都绑定本体动作
     （action）与 RBAC 权限码（equipment:operate）—— 缺 action 的写工具会被
     ActionBus 领域校验闸以 `domain:missing_action` 拒绝；
  2. **风险档只有一份**（决策 27）：包声明的 server 风险档 == 传输配置里
     ActionBus 真正读的 `config["risk"]`；动作声明更严的风险会被合并上来
     （server WRITE + 动作 EXTERNAL ⇒ 工具规格 EXTERNAL）；
  3. 只读 server 保持 READ（不被顺手改成写档）；
  4. **绑给智能体**：检修工程师与主管绑 work_order_ops；诊断专家 / 验收员不绑
     （`allowed_server_ids` 是唯一定义处）；
  5. 脚本随包携带（在包根内）、自足（不 import `app.*`）；
  6. 读 server 脚本不含写 SQL（只读白名单查询）；写 server 脚本定义了全部工具。

⚠️ 阈值一律用**字面量**（守卫的判据不引用被测代码里的常量）。
================================================================
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest  # noqa: E402

WRITE_SERVER_ID = "work_order_ops"
READ_SERVER_IDS = ("equipment_data", "ontology_semantic", "mechanism_rules")
WRITE_TOOLS = {
    "create_work_order": "create_work_order",
    "close_work_order": "close_work_order",
    "acknowledge_alarm": "acknowledge_alarm",
    "reset_alarm": "reset_alarm",
    "set_load": "set_load",
    "continue_run": "continue_run",
    "shutdown_for_maintenance": "shutdown_for_maintenance",
    "restore_to_service": "restore_to_service",
}


def _pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _decl(server_id: str):
    decls = [s for s in _pack().mcp_servers if s.id == server_id]
    assert decls, f"包没有声明 {server_id} server（当前: {[s.id for s in _pack().mcp_servers]}）"
    return decls[0]


def _script_path(server_id: str) -> Path:
    from app.agent.tools.toolbinding import server_config

    decl = _decl(server_id)
    config = server_config(_pack(), decl)
    return Path(config["args"][0])


def _load_script(server_id: str):
    script = _script_path(server_id)
    spec = importlib.util.spec_from_file_location(f"{server_id}_pack_script", script)
    assert spec and spec.loader, script
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, script


# ============================================================
# 1. 声明层：风险档与动作绑定
# ============================================================


class TestWriteServerDeclaration:
    def test_pack_declares_the_write_server(self) -> None:
        assert _decl(WRITE_SERVER_ID).risk == "WRITE", _decl(WRITE_SERVER_ID)

    def test_transport_config_carries_the_same_risk(self) -> None:
        """⭐ 风险档只有一份：包声明 == 传输配置（ActionBus 真正读的那份）。"""
        from app.agent.tools.toolbinding import server_config

        decl = _decl(WRITE_SERVER_ID)
        config = server_config(_pack(), decl)
        assert config.get("risk") == decl.risk == "WRITE"

    def test_every_write_tool_binds_an_action_and_permission(self) -> None:
        decl = _decl(WRITE_SERVER_ID)
        specs = {t.name: t for t in decl.tools}
        assert set(specs) == set(WRITE_TOOLS), sorted(specs)
        for name, action in WRITE_TOOLS.items():
            t = specs[name]
            assert t.action == action, f"{name} 的动作绑定不对: {t.action!r}"
            assert t.permission == "equipment:operate", f"{name} 缺权限码: {t.permission!r}"

    def test_merged_tool_specs_escalate_stricter_action_risk(self) -> None:
        """server WRITE + 动作 EXTERNAL ⇒ 合并后工具规格是 EXTERNAL 且要求审批。

        ⚠️ S4 后 `server_config()` 只返回传输配置（transport/command/args/env/risk）；
            每工具规格搬到 `tool_specs_for_server()` / `ServerBinding.tool_specs`
            （`server_configs()` 装配时填）。这里直接读那一份。
        """
        from app.agent.tools.toolbinding import tool_specs_for_server

        tools = tool_specs_for_server(_pack(), _decl(WRITE_SERVER_ID))
        assert tools["create_work_order"]["risk"] == "EXTERNAL", tools["create_work_order"]
        assert tools["create_work_order"]["approval"] == "required"
        assert tools["shutdown_for_maintenance"]["risk"] == "EXTERNAL", (
            tools["shutdown_for_maintenance"]
        )
        assert tools["close_work_order"]["risk"] == "WRITE", tools["close_work_order"]
        assert tools["close_work_order"]["approval"] == "auto"

    def test_read_servers_stay_read(self) -> None:
        decls = {s.id: s for s in _pack().mcp_servers}
        for sid in READ_SERVER_IDS:
            assert sid in decls, f"缺少只读 server {sid}: {sorted(decls)}"
            assert decls[sid].risk == "READ", decls[sid]

    def test_external_risk_requires_approval(self) -> None:
        from app.agent.actions.risk import requires_approval

        assert requires_approval("EXTERNAL") is True
        assert requires_approval("READ") is False


# ============================================================
# 2. 随包携带 + 智能体绑定
# ============================================================


class TestWriteServerBinding:
    def test_script_ships_inside_the_pack(self) -> None:
        _module, script = _load_script(WRITE_SERVER_ID)
        assert script.is_file() and script.is_relative_to(Path(_pack().root)), script

    def test_script_defines_the_write_tools(self) -> None:
        module, _script = _load_script(WRITE_SERVER_ID)
        missing = [name for name in WRITE_TOOLS if not hasattr(module, name)]
        assert not missing, f"写 server 脚本缺少工具: {missing}"

    def test_script_is_self_contained(self) -> None:
        """包自带脚本不许 import 产品代码（包要能整体搬走）。"""
        for sid in (WRITE_SERVER_ID, *READ_SERVER_IDS):
            source = _script_path(sid).read_text(encoding="utf-8")
            assert "from app." not in source and "import app." not in source, sid

    def test_maintenance_engineer_and_lead_bind_the_write_server(self) -> None:
        from app.agent.tools.toolbinding import allowed_server_ids

        pack = _pack()
        for agent_id in ("maintenance_engineer", "ops_lead"):
            agent = pack.agent(agent_id)
            assert agent is not None, agent_id
            assert WRITE_SERVER_ID in agent.tools, (agent_id, agent.tools)
            assert WRITE_SERVER_ID in allowed_server_ids(pack, agent_id)

    def test_diagnostician_and_verifier_have_no_write_tool(self) -> None:
        from app.agent.tools.toolbinding import allowed_server_ids

        pack = _pack()
        for agent_id in ("diagnostician", "verifier"):
            agent = pack.agent(agent_id)
            assert agent is not None, agent_id
            assert WRITE_SERVER_ID not in agent.tools, (agent_id, agent.tools)
            assert WRITE_SERVER_ID not in allowed_server_ids(pack, agent_id)

    def test_unknown_agent_gets_no_domain_tools(self) -> None:
        from app.agent.tools.toolbinding import allowed_server_ids

        assert allowed_server_ids(_pack(), "no_such_agent") == ()


# ============================================================
# 3. 读写边界：读 server 不含写 SQL
# ============================================================


class TestReadOnlyBoundary:
    @pytest.mark.parametrize("sid", READ_SERVER_IDS)
    def test_read_server_script_has_no_write_sql(self, sid: str) -> None:
        source = _script_path(sid).read_text(encoding="utf-8")
        write_sql = re.search(
            r"\b(INSERT\s+INTO|UPDATE\s+\w|DELETE\s+FROM|DROP\s+TABLE|CREATE\s+TABLE|ALTER\s+TABLE)\b",
            source,
        )
        assert write_sql is None, f"{sid} 只读 server 里出现了写 SQL: {write_sql.group(0)!r}"
