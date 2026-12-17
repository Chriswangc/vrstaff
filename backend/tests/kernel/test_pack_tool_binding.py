"""
================================================================
守卫: **包自带工具**的绑定与执行（S4 · 规约决策 6/24/25/26/27）
================================================================
为什么要有这条守卫
------------------
  规约决策 25：领域专有工具做成包自带的只读/写 MCP server，
  同时示范『领域包可以带自己的工具』；
  用户故事 9：「我想把本领域专有的工具以 MCP server 形式随包携带并**绑定给岗位**」。

  这类能力**极易变成一具空壳**：
    · 清单里写了 `tools.mcp_servers`，但**没有任何东西去发现它**
      ⇒ 工具永远不出现（与切片 1 的包文档导入器同款死代码事故）；
    · 工具出现了，但**每个岗位都能用** ⇒ 「绑定给岗位」是空话；
    · 工具绕过了 ActionBus ⇒ 承重守卫 `tests/actions/test_bypass_guard.py` 会红。

⇒ 本守卫钉住的性质：
  1. **绑定口径**（唯一定义处 `app/agent/tools/toolbinding.py`）：
     主管 ⇒ 全部 server；智能体 ⇒ **只有自己声明过的** server。
  2. **工具名**：`mcp_{server}_{tool}`（决策 27，命名空间隔离）。
  3. **全部经 ActionBus**：没有动作上下文 ⇒ **不放行**；
     有**会话作用域**上下文 ⇒ 只读工具能真跑（对话里也能用）。
  4. **包侧真的带了东西**：设备运维包声明了 4 个随包 server、脚本存在、名册绑定了它们。
  5. **发现失败只降级**：server 起不来 ⇒ 记账，不拖垮启动。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest  # noqa: E402
from app.agent.actions.conversation import conversation_action_scope  # noqa: E402
from app.agent.tools.pack_tools import (  # noqa: E402
    PackToolCatalog,
    build_pack_tools,
    discover_pack_tools,
    get_catalog,
    mcp_tool_name,
)
from app.agent.tools.toolbinding import (  # noqa: E402
    allowed_server_ids,
    server_config,
    server_configs,
)


def _equipment_pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _tmp_pack(tmp_path: Path, *, servers: list, agents: list):
    """在临时目录造一个夹具包（**不改任何产品文件**）。"""
    from app.packs.models import McpServerDecl, Pack

    return Pack(
        id="fixture",
        name="夹具包",
        agents=tuple(agents),
        mcp_servers=tuple(
            s if isinstance(s, McpServerDecl) else McpServerDecl(id=s["id"]) for s in servers
        ),
        root=str(tmp_path),
    )


def _agent(agent_id: str, name: str, *, tools=(), role: str = "specialist", can_dispatch=()):
    from app.packs.models import AgentSpec

    return AgentSpec(
        id=agent_id,
        name=name,
        role=role,
        tools=tuple(tools),
        can_dispatch=tuple(can_dispatch),
    )


# ============================================================
# 性质 1: 绑定口径
# ============================================================


class TestBindingRules:
    def test_supervisor_gets_declared_servers(self, tmp_path: Path) -> None:
        """主管（空 agent_id 解析到 supervisor）⇒ 其 `tools` 声明的 server。"""
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}, {"id": "srv_b"}],
            agents=[
                _agent("lead", "主管", role="supervisor", tools=("srv_a", "srv_b")),
            ],
        )
        assert allowed_server_ids(pack, "") == ("srv_a", "srv_b")

    def test_agent_only_gets_declared_servers(self, tmp_path: Path) -> None:
        """⭐ 智能体 ⇒ **只有自己 `tools` 里列过的** server。"""
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}, {"id": "srv_b"}],
            agents=[
                _agent("a1", "代理一", tools=("srv_a",)),
                _agent("a2", "代理二", tools=()),
            ],
        )
        assert allowed_server_ids(pack, "a1") == ("srv_a",)
        assert allowed_server_ids(pack, "a2") == ()

    def test_unknown_server_id_is_ignored(self, tmp_path: Path) -> None:
        """清单里写了包里没有的 server id ⇒ **忽略**（不报错、不绑定）。"""
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}],
            agents=[_agent("a1", "代理一", tools=("srv_a", "typo_id"))],
        )
        assert allowed_server_ids(pack, "a1") == ("srv_a",)

    def test_unknown_agent_gets_no_domain_tools(self, tmp_path: Path) -> None:
        """身份不存在 ⇒ **不给**领域工具（保守）。"""
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}],
            agents=[_agent("a1", "代理一", tools=("srv_a",))],
        )
        assert allowed_server_ids(pack, "ghost") == ()

    def test_agent_without_tools_gets_none(self, tmp_path: Path) -> None:
        """⭐ 没绑定业务系统的智能体 ⇒ **一个领域工具都没有**。"""
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}],
            agents=[_agent("a1", "代理一")],
        )
        assert allowed_server_ids(pack, "a1") == ()


# ============================================================
# 性质 2: 工具装配与命名
# ============================================================


class TestToolAssembly:
    def _catalog(self, pack) -> PackToolCatalog:
        """造一个**假目录**（不拉子进程）：server id → 工具名清单。"""
        catalog = PackToolCatalog(pack_id=pack.id)
        for binding in server_configs(pack):
            catalog.servers[binding.server_id] = binding
            catalog.tools[binding.server_id] = [
                f"mcp_{binding.server_id}_tool_{i}" for i in range(2)
            ]
        return catalog

    def test_agent_tools_are_scoped_to_its_servers(self, tmp_path: Path) -> None:
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}, {"id": "srv_b"}],
            agents=[_agent("e1", "代理一", tools=("srv_a",))],
        )
        catalog = self._catalog(pack)
        names = list(build_pack_tools(pack, "e1", catalog))
        assert names == ["mcp_srv_a_tool_0", "mcp_srv_a_tool_1"], names

    def test_supervisor_tools_include_every_server(self, tmp_path: Path) -> None:
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}, {"id": "srv_b"}],
            agents=[
                _agent("lead", "主管", role="supervisor", tools=("srv_a", "srv_b")),
            ],
        )
        catalog = self._catalog(pack)
        names = list(build_pack_tools(pack, "", catalog))
        assert len(names) == 4, names

    def test_tool_name_follows_the_decision(self) -> None:
        """决策 27：工具名 `mcp_{server}_{tool}`。"""
        assert mcp_tool_name("equipment_data", "list_alarms") == "mcp_equipment_data_list_alarms"


# ============================================================
# 性质 3: 全部经 ActionBus（对话里也要能用）
# ============================================================


class TestActionBusRouting:
    def test_without_scope_the_action_context_is_refused(self) -> None:
        """没有作用域 ⇒ `require_action_context()` **抛错**（不放行）。"""
        from app.agent.actions.bus import require_action_context

        with pytest.raises(RuntimeError) as exc:
            require_action_context()
        assert "动作上下文" in str(exc.value), exc.value

    def test_conversation_scope_binds_an_attributed_context(self) -> None:
        """⭐ 会话作用域 ⇒ 动作**有归属**（`conversation:<会话 id>`）。"""
        from app.agent.actions.bus import current_action_context, require_action_context

        with conversation_action_scope("conv-42", requested_by="u-7"):
            ctx = require_action_context()
            assert current_action_context() is not None
        assert ctx.task_id == "conversation:conv-42", ctx
        assert ctx.requested_by == "u-7", ctx
        assert ctx.task_status == "EXECUTING", ctx

    def test_scope_is_released_afterwards(self) -> None:
        """作用域退出后**不残留**（否则下一次调用会带上别人的上下文）。"""
        from app.agent.actions.bus import current_action_context

        with conversation_action_scope("conv-42"):
            pass
        assert current_action_context() is None

    def test_pack_tools_module_does_not_bypass_action_bus(self) -> None:
        """⭐ 本模块**不许自己**构造 MCP 工具 ⇒ 只能走 `mcp_tools_to_langchain`。"""
        source = (
            BACKEND_ROOT / "app" / "agent" / "tools" / "pack_tools.py"
        ).read_text(encoding="utf-8")
        assert "call_mcp_tool" not in source, (
            "app/agent/tools/pack_tools.py 直接调了 MCP 传输层 —— "
            "领域工具必须经 ActionBus（决策 27 + 承重守卫 test_bypass_guard）"
        )
        assert "StructuredTool" not in source, (
            "app/agent/tools/pack_tools.py 自己构造了工具 —— "
            "工具构造必须走 mcp_tools_to_langchain（那里才有 ActionBus 转发）"
        )
        assert "mcp_tools_to_langchain" in source, (
            "app/agent/tools/pack_tools.py 没有走 mcp_tools_to_langchain —— "
            "领域工具会**没有任何执行路径**（工具定义存在但调不通）"
        )

    def test_the_scope_binding_lives_in_the_action_layer(self) -> None:
        """⭐ 作用域绑定归**动作层**，内核里只留一次调用。"""
        kernel_src = (
            BACKEND_ROOT / "app" / "agent" / "tools" / "pack_tools.py"
        ).read_text(encoding="utf-8")
        assert "with action_scope(" not in kernel_src, (
            "内核里出现了 action_scope 绑定 —— 内置的只读工具会被无意义地绑上"
        )
        action_src = (
            BACKEND_ROOT / "app" / "agent" / "actions" / "conversation.py"
        ).read_text(encoding="utf-8")
        assert "with action_scope(" in action_src, (
            "动作层里没有作用域绑定 —— 领域工具在对话里会因"
            "「动作上下文未绑定」而调不通"
        )

    def test_equipment_server_script_exposes_its_tools(self) -> None:
        """⭐ 包自带脚本**真的**定义了设备查询工具（**不起子进程**，只导入检查）。"""
        import importlib.util

        pack = _equipment_pack()
        decl = next(s for s in pack.mcp_servers if s.id == "equipment_data")
        config = server_config(pack, decl)
        script = Path(config["args"][0])
        spec = importlib.util.spec_from_file_location("equipment_pack_script", script)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for tool_name in (
            "get_equipment",
            "list_equipment",
            "list_measurement_points",
            "query_readings",
            "list_alarms",
            "list_work_orders",
            "get_device_state",
        ):
            assert callable(getattr(module, tool_name, None)), tool_name


# ============================================================
# 性质 4: 传输配置
# ============================================================


class TestServerConfig:
    def test_relative_script_path_is_resolved_against_pack_root(self, tmp_path: Path) -> None:
        """包自带脚本用**相对包根**的路径声明 ⇒ 解析成绝对路径（包可整体搬走）。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], agents=[])
        decl = McpServerDecl(
            id="srv",
            command="python",
            args=("tools/sample.py",),
            risk="READ",
        )
        config = server_config(pack, decl)
        assert Path(config["args"][0]).is_absolute(), config
        assert Path(config["args"][0]) == (tmp_path / "tools" / "sample.py").resolve(), config

    def test_python_command_becomes_current_interpreter(self, tmp_path: Path) -> None:
        """`command: python` ⇒ 用**当前解释器**（包不必假设目标机器的 python）。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], agents=[])
        config = server_config(pack, McpServerDecl(id="srv", command="python"))
        assert config["command"] == sys.executable, config

    def test_pack_root_is_injected_into_the_server_env(self, tmp_path: Path) -> None:
        """包根由产品代码注入（**模型不可填**）⇒ 包自带脚本能定位包内资源。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], agents=[])
        config = server_config(pack, McpServerDecl(id="srv", command="python"))
        assert config["env"]["VRSTAFF_PACK_ROOT"] == str(tmp_path), config

    def test_risk_level_has_exactly_one_source(self, tmp_path: Path) -> None:
        """⭐ 风险档**只有一份**：在 `config["risk"]` 里（ActionBus 真正读的那份）。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], agents=[])
        decl = McpServerDecl(id="srv", command="python", risk="WRITE")
        config = server_config(pack, decl)
        assert config["risk"] == decl.risk, (
            f"包声明的风险档 {decl.risk!r} 没进传输配置（实际 {config.get('risk')!r}）"
            "⇒ 写操作会被当成只读放行"
        )

        pack2 = _tmp_pack(
            tmp_path,
            servers=[McpServerDecl(id="srv", command="python", risk="WRITE")],
            agents=[],
        )
        binding = server_configs(pack2)[0]
        assert binding.risk == binding.config.get("risk"), (
            f"绑定里的风险档 {binding.risk!r} 与传输配置里的 "
            f"{binding.config.get('risk')!r} 不是同一份 ⇒ 会漂"
        )


# ============================================================
# 性质 5: 发现失败只降级
# ============================================================


class TestDiscoveryDegradation:
    def test_server_failure_is_recorded_not_raised(self, tmp_path: Path) -> None:
        """server 起不来 ⇒ **记账 + 跳过**，不抛（不拖垮启动）。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(
            tmp_path,
            servers=[McpServerDecl(id="broken", command="python", args=("nope.py",))],
            agents=[],
        )

        def _boom(_binding):
            raise RuntimeError("server 起不来")

        catalog = discover_pack_tools(pack, discover=_boom)
        assert "broken" in catalog.failed, catalog.failed
        assert not catalog.tools, catalog.tools

    def test_empty_catalog_is_not_an_error(self, tmp_path: Path) -> None:
        """最小包没有 server ⇒ 空目录，不是异常。"""
        pack = _tmp_pack(tmp_path, servers=[], agents=[])
        catalog = discover_pack_tools(pack, discover=lambda _b: [])
        assert not catalog.tools
        assert get_catalog("no_such_pack").tools == {}


# ============================================================
# 性质 6: 设备运维包真的带了工具
# ============================================================


class TestEquipmentPackShipsTools:
    def test_pack_declares_all_four_servers(self) -> None:
        pack = _equipment_pack()
        ids = [s.id for s in pack.mcp_servers]
        assert set(ids) == {
            "equipment_data",
            "ontology_semantic",
            "mechanism_rules",
            "work_order_ops",
        }, ids

    def test_pack_ships_the_server_scripts(self) -> None:
        """脚本**随包携带**（决策 25：包自带工具，领域工具不需要改内核）。"""
        pack = _equipment_pack()
        for decl in pack.mcp_servers:
            config = server_config(_equipment_pack(), decl)
            script = Path(config["args"][0])
            assert script.is_file(), script
            assert script.is_relative_to(Path(pack.root)), script

    def test_agent_binding_matches_declaration(self) -> None:
        """⭐ 「绑定给智能体」：每个 agent 的 tools 映射到 allowed_server_ids。"""
        pack = _equipment_pack()
        supervisor = pack.supervisor_agent
        assert supervisor is not None
        assert set(allowed_server_ids(pack, supervisor.id)) == set(supervisor.tools)
        for agent in pack.agents:
            assert set(allowed_server_ids(pack, agent.id)) == set(agent.tools), agent.id

    def test_agent_without_tools_has_no_domain_tools(self, tmp_path: Path) -> None:
        """没绑定业务系统的智能体 ⇒ **没有**领域工具（用户故事 28）。"""
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}],
            agents=[
                _agent("lead", "主管", role="supervisor", tools=("srv_a",), can_dispatch=("x",)),
                _agent("x", "无工具专家"),
            ],
        )
        assert allowed_server_ids(pack, "x") == ()
