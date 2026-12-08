"""
================================================================
守卫: **包自带工具**的绑定与执行（切片 2 · 规约决策 6/24/25/26/27）
================================================================
为什么要有这条守卫
------------------
  规约决策 25：「**IT 取证工具移出内核**，做成 IT 运维包自带的只读 MCP server，
  同时示范『领域包可以带自己的工具』」；
  用户故事 9：「我想把本领域专有的工具以 MCP server 形式随包携带并**绑定给岗位**」。

  这类能力**极易变成一具空壳**：
    · 清单里写了 `tools.mcp_servers`，但**没有任何东西去发现它**
      ⇒ 工具永远不出现（与切片 1 的包文档导入器同款死代码事故）；
    · 工具出现了，但**每个岗位都能用** ⇒ 「绑定给岗位」是空话，
      用户故事 28（「没绑定业务系统的岗位如实说明它接不了哪类操作」）落空；
    · 工具绕过了 ActionBus ⇒ 承重守卫 `tests/actions/test_bypass_guard.py` 会红
      （那条守卫明确要求：**全部** MCP 调用经 ActionBus，豁免表必须为空）。

⇒ 本守卫钉住的性质：
  1. **绑定口径**（唯一定义处 `app/packs/toolbinding.py`）：
     主管 ⇒ 全部 server；员工 ⇒ **只有自己声明过的** server。
  2. **工具名**：`mcp_{server}_{tool}`（决策 27，命名空间隔离）。
  3. **全部经 ActionBus**：没有动作上下文 ⇒ **不放行**；
     有**会话作用域**上下文 ⇒ 只读工具能真跑（对话里也能用）。
  4. **包侧真的带了东西**：IT 包声明了取证 server、脚本存在、岗位绑定了它。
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
from app.actions.conversation import conversation_action_scope  # noqa: E402
from app.kernel.pack_tools import (  # noqa: E402
    PackToolCatalog,
    build_pack_tools,
    discover_pack_tools,
    get_catalog,
    mcp_tool_name,
)
from app.packs.toolbinding import (  # noqa: E402
    allowed_server_ids,
    server_config,
    server_configs,
)

REPO_ROOT = BACKEND_ROOT.parent


def _it_pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _tmp_pack(tmp_path: Path, *, servers: list, employees: list):
    """在临时目录造一个夹具包（**不改任何产品文件**）。"""
    from app.packs.models import McpServerDecl, Pack

    return Pack(
        id="fixture",
        name="夹具包",
        employees=tuple(employees),
        mcp_servers=tuple(
            s if isinstance(s, McpServerDecl) else McpServerDecl(id=s["id"]) for s in servers
        ),
        root=str(tmp_path),
    )


# ============================================================
# 性质 1: 绑定口径
# ============================================================


class TestBindingRules:
    def test_chief_gets_all_declared_servers(self, tmp_path: Path) -> None:
        """主管 ⇒ 包内声明的**全部** server（主管要能调度各岗位的能力）。"""
        pack = _tmp_pack(
            tmp_path,
            servers=[
                {"id": "srv_a"},
                {"id": "srv_b"},
            ],
            employees=[],
        )
        assert allowed_server_ids(pack, "") == ("srv_a", "srv_b")

    def test_employee_only_gets_declared_servers(self, tmp_path: Path) -> None:
        """⭐ 员工 ⇒ **只有自己 `tools` 里列过的** server。"""
        from app.packs.models import Employee

        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}, {"id": "srv_b"}],
            employees=[
                Employee(id="e1", name="员工一", tools=("srv_a",)),
                Employee(id="e2", name="员工二", tools=()),
            ],
        )
        assert allowed_server_ids(pack, "e1") == ("srv_a",)
        assert allowed_server_ids(pack, "e2") == ()

    def test_unknown_server_id_is_ignored(self, tmp_path: Path) -> None:
        """清单里写了包里没有的 server id ⇒ **忽略**（不报错、不绑定）。"""
        from app.packs.models import Employee

        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}],
            employees=[Employee(id="e1", name="员工一", tools=("srv_a", "typo_id"))],
        )
        assert allowed_server_ids(pack, "e1") == ("srv_a",)

    def test_unknown_employee_gets_no_domain_tools(self, tmp_path: Path) -> None:
        """身份不存在 ⇒ **不给**领域工具（保守）。"""
        from app.packs.models import Employee

        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}],
            employees=[Employee(id="e1", name="员工一", tools=("srv_a",))],
        )
        assert allowed_server_ids(pack, "ghost") == ()

    def test_employee_without_tools_gets_none(self, tmp_path: Path) -> None:
        """⭐ 用户故事 28：没绑定业务系统的岗位 ⇒ **一个领域工具都没有**。

        （它仍有内核的恒有工具 —— 那是另一层，见 `build_builtin_tools`。）
        """
        from app.packs.models import Employee

        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}],
            employees=[Employee(id="e1", name="员工一")],
        )
        assert allowed_server_ids(pack, "e1") == ()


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

    def test_employee_tools_are_scoped_to_its_servers(self, tmp_path: Path) -> None:
        from app.packs.models import Employee

        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}, {"id": "srv_b"}],
            employees=[Employee(id="e1", name="员工一", tools=("srv_a",))],
        )
        catalog = self._catalog(pack)
        names = list(build_pack_tools(pack, "e1", catalog))
        assert names == ["mcp_srv_a_tool_0", "mcp_srv_a_tool_1"], names

    def test_chief_tools_include_every_server(self, tmp_path: Path) -> None:
        pack = _tmp_pack(
            tmp_path,
            servers=[{"id": "srv_a"}, {"id": "srv_b"}],
            employees=[],
        )
        catalog = self._catalog(pack)
        names = list(build_pack_tools(pack, "", catalog))
        assert len(names) == 4, names

    def test_tool_name_follows_the_decision(self) -> None:
        """决策 27：工具名 `mcp_{server}_{tool}`。"""
        assert mcp_tool_name("it_forensics", "search_code") == "mcp_it_forensics_search_code"


# ============================================================
# 性质 3: 全部经 ActionBus（对话里也要能用）
# ============================================================


class TestActionBusRouting:
    """⭐ 领域工具**全部**经 ActionBus（决策 27 + 承重守卫 test_bypass_guard）。

    ⚠️ 若绕过 ActionBus：
      · 承重守卫 `tests/actions/test_bypass_guard.py` 会红（豁免表必须为空）；
      · 动作在审计表里**没有归属** ⇒ 事后查不出是谁干的。

    ⚠️ 本组**不拉真子进程**（仓库有「拓展源闸门」：测试起子进程必须登记豁免）：
      这里的性质是「**路由**」——谁负责把调用送进总线、以及上下文从哪来。
    """

    def test_without_scope_the_action_context_is_refused(self) -> None:
        """没有作用域 ⇒ `require_action_context()` **抛错**（不放行）。"""
        from app.actions.bus import require_action_context

        with pytest.raises(RuntimeError) as exc:
            require_action_context()
        assert "动作上下文" in str(exc.value), exc.value

    def test_conversation_scope_binds_an_attributed_context(self) -> None:
        """⭐ 会话作用域 ⇒ 动作**有归属**（`conversation:<会话 id>`）。"""
        from app.actions.bus import current_action_context, require_action_context

        with conversation_action_scope("conv-42", requested_by="u-7"):
            ctx = require_action_context()
            assert current_action_context() is not None
        assert ctx.task_id == "conversation:conv-42", ctx
        assert ctx.requested_by == "u-7", ctx
        assert ctx.task_status == "EXECUTING", ctx

    def test_scope_is_released_afterwards(self) -> None:
        """作用域退出后**不残留**（否则下一次调用会带上别人的上下文）。"""
        from app.actions.bus import current_action_context

        with conversation_action_scope("conv-42"):
            pass
        assert current_action_context() is None

    def test_pack_tools_module_does_not_bypass_action_bus(self) -> None:
        """⭐ 本模块**不许自己**构造 MCP 工具 ⇒ 只能走 `mcp_tools_to_langchain`。

        ⚠️ 这是承重守卫 `tests/actions/test_bypass_guard.py` 的**前置**：
          它扫 app/ 下所有「把 MCP 传输调用包成 LLM 可调用工具」的构造点，
          未登记的一律算失败，而豁免表**必须为空**。
          ⇒ 本模块一旦自己 `StructuredTool(...)` 调 `call_mcp_tool`，
            那条守卫就会红 —— 而绕过表不允许登记 ⇒ 只能改成走总线。
        """
        source = (BACKEND_ROOT / "app" / "kernel" / "pack_tools.py").read_text(encoding="utf-8")
        assert "call_mcp_tool" not in source, (
            "app/kernel/pack_tools.py 直接调了 MCP 传输层 —— "
            "领域工具必须经 ActionBus（决策 27 + 承重守卫 test_bypass_guard）"
        )
        assert "StructuredTool" not in source, (
            "app/kernel/pack_tools.py 自己构造了工具 —— "
            "工具构造必须走 mcp_tools_to_langchain（那里才有 ActionBus 转发）"
        )
        assert "mcp_tools_to_langchain" in source, (
            "app/kernel/pack_tools.py 没有走 mcp_tools_to_langchain —— "
            "领域工具会**没有任何执行路径**（工具定义存在但调不通）"
        )

    def test_the_scope_binding_lives_in_the_action_layer(self) -> None:
        """⭐ 作用域绑定归**动作层**，内核里只留一次调用。

        ⚠️ 保留守卫 `tests/actions/test_exit_point_guard.py::test_the_kernel_never_binds_action_scope`
        要求：**内核里不许有 action_scope 绑定** —— 理由是「内核的 5 个内置工具
        全是只读的，绑了没有意义」。这条理由**仍然成立** ⇒ 领域工具的归属
        作用域放在 `app/actions/conversation.py`，内核只调它。
        """
        kernel_src = (BACKEND_ROOT / "app" / "kernel" / "pack_tools.py").read_text(encoding="utf-8")
        assert "with action_scope(" not in kernel_src, (
            "内核里出现了 action_scope 绑定 —— 内置的 5 个只读工具会被无意义地绑上"
        )
        action_src = (BACKEND_ROOT / "app" / "actions" / "conversation.py").read_text(
            encoding="utf-8"
        )
        assert "with action_scope(" in action_src, (
            "动作层里没有作用域绑定 —— 领域工具在对话里会因"
            "「动作上下文未绑定」而调不通"
        )

    def test_it_forensics_script_exposes_its_tools(self) -> None:
        """⭐ 包自带脚本**真的**定义了取证工具（**不起子进程**，只导入检查）。

        ⚠️ 导入脚本会创建 MCP server 对象，但**不拉子进程** ⇒ 不会踩拓展源闸门。
        """
        import importlib.util

        pack = _it_pack()
        decl = next(s for s in pack.mcp_servers if s.id == "it_forensics")
        config = server_config(pack, decl)
        script = Path(config["args"][0])
        spec = importlib.util.spec_from_file_location("it_forensics_pack_script", script)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for tool_name in ("search_code", "read_source_file", "query_error_code"):
            assert callable(getattr(module, tool_name, None)), tool_name


# ============================================================
# 性质 4: 传输配置
# ============================================================


class TestServerConfig:
    def test_relative_script_path_is_resolved_against_pack_root(self, tmp_path: Path) -> None:
        """包自带脚本用**相对包根**的路径声明 ⇒ 解析成绝对路径（包可整体搬走）。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], employees=[])
        decl = McpServerDecl(
            id="srv",
            command="python",
            args=("tools/forensics.py",),
            risk="READ",
        )
        config = server_config(pack, decl)
        assert Path(config["args"][0]).is_absolute(), config
        assert Path(config["args"][0]) == (tmp_path / "tools" / "forensics.py").resolve(), config

    def test_python_command_becomes_current_interpreter(self, tmp_path: Path) -> None:
        """`command: python` ⇒ 用**当前解释器**（包不必假设目标机器的 python）。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], employees=[])
        config = server_config(pack, McpServerDecl(id="srv", command="python"))
        assert config["command"] == sys.executable, config

    def test_pack_root_is_injected_into_the_server_env(self, tmp_path: Path) -> None:
        """包根由产品代码注入（**模型不可填**）⇒ 包自带脚本能定位包内资源。"""
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], employees=[])
        config = server_config(pack, McpServerDecl(id="srv", command="python"))
        assert config["env"]["VRSTAFF_PACK_ROOT"] == str(tmp_path), config

    def test_risk_level_has_exactly_one_source(self, tmp_path: Path) -> None:
        """⭐ 风险档**只有一份**：在 `config["risk"]` 里（ActionBus 真正读的那份）。

        ⚠️ 本轮实测踩到的坑：`ServerBinding.risk` 与 `config["risk"]` 是两份拷贝
        ⇒ 把 binding 标成 WRITE 而 config 仍是 READ ⇒ **实际按 READ 放行并执行了**
        ⇒ 「这个工具会不会写」这件事有了两个答案。
        ⇒ 绑定信息里的风险档必须**从 config 取**。
        """
        from app.packs.models import McpServerDecl

        pack = _tmp_pack(tmp_path, servers=[], employees=[])
        decl = McpServerDecl(id="srv", command="python", risk="WRITE")
        config = server_config(pack, decl)
        assert config["risk"] == decl.risk, (
            f"包声明的风险档 {decl.risk!r} 没进传输配置（实际 {config.get('risk')!r}）"
            "⇒ 写操作会被当成只读放行"
        )

        from app.packs.toolbinding import server_configs

        pack2 = _tmp_pack(
            tmp_path,
            servers=[McpServerDecl(id="srv", command="python", risk="WRITE")],
            employees=[],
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
            employees=[],
        )

        def _boom(_binding):
            raise RuntimeError("server 起不来")

        catalog = discover_pack_tools(pack, discover=_boom)
        assert "broken" in catalog.failed, catalog.failed
        assert not catalog.tools, catalog.tools

    def test_empty_catalog_is_not_an_error(self, tmp_path: Path) -> None:
        """最小包（HR）没有 server ⇒ 空目录，不是异常。"""
        pack = _tmp_pack(tmp_path, servers=[], employees=[])
        catalog = discover_pack_tools(pack, discover=lambda _b: [])
        assert not catalog.tools
        assert get_catalog("no_such_pack").tools == {}


# ============================================================
# 性质 6: IT 包真的带了取证工具
# ============================================================


class TestItPackShipsForensics:
    def test_it_pack_declares_the_forensics_server(self) -> None:
        pack = _it_pack()
        ids = [s.id for s in pack.mcp_servers]
        assert "it_forensics" in ids, ids
        decl = next(s for s in pack.mcp_servers if s.id == "it_forensics")
        assert decl.risk == "READ", decl

    def test_it_pack_ships_the_server_script(self) -> None:
        """脚本**随包携带**（决策 25：包自带工具，领域工具不需要改内核）。"""
        pack = _it_pack()
        decl = next(s for s in pack.mcp_servers if s.id == "it_forensics")
        config = server_config(pack, decl)
        script = Path(config["args"][0])
        assert script.is_file(), script
        assert script.is_relative_to(Path(pack.root)), script

    def test_it_support_employee_binds_the_forensics_server(self) -> None:
        """⭐ 「绑定给岗位」：IT 服务台绑了取证工具。"""
        pack = _it_pack()
        emp = next(e for e in pack.employees if e.id == "it_support")
        assert "it_forensics" in emp.tools, emp.tools
        assert "it_forensics" in allowed_server_ids(pack, "it_support")

    def test_hr_employee_has_no_domain_tools(self) -> None:
        """HR 助理没绑业务系统 ⇒ **没有**领域工具（用户故事 28）。"""
        pack = _it_pack()
        emp = next(e for e in pack.employees if e.id == "hr_assistant")
        assert emp.tools == (), emp.tools
        assert allowed_server_ids(pack, "hr_assistant") == ()
