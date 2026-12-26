"""
================================================================
模块名: app/agent/tools/toolbinding.py
作用: **岗位 ↔ 工具**的绑定口径（切片 2）
================================================================
为什么需要它（规约决策 6/24/25/26/27 + 用户故事 9/28）
--------------------------------------------------------
  ⭐ 用户故事 9：「我想把本领域专有的工具以 MCP server 形式**随包携带**
     并**绑定给岗位**，这样领域工具不需要改内核。」
  ⭐ 用户故事 28：「我想让**没绑定业务系统的岗位**如实说明它接不了哪类操作，
     而不是看起来什么都能做。」

  ⇒ 清单里两处声明（规约决策 44）：
     · `tools.mcp_servers[]` —— 包**带了哪些** server（领域私有）
     · `agents[].tools` —— **哪个智能体**能用哪些 server（`agent.tools` 允许子集）
  ⇒ 本模块把这两处声明变成**可执行的口径**：
     1. `server_configs(pack)` —— 声明 → 传输配置（相对路径解析到包根）
     2. `allowed_server_ids(pack, agent_id)` —— 身份 → 允许使用的 server 集合

口径（**本模块是唯一定义处**）
------------------------------
  · **每个智能体**（含主管 `ops_lead`）⇒ 自己 `agents[].tools` 与包内声明 server 的
    交集（**没列 = 一个都没有**）。主管不会自动拿到全部 server —— 需要哪个就在
    主管的 `tools` 里显式列出（`kernel/test_pack_tool_binding.py` 钉死了这一点）。
    ⚠️ 「没列 = 没有」是用户故事 28 的落点：
       未绑定业务系统的岗位**必须**如实说"我接不了这类操作"，
       而不是让模型看着一个通用工具列表瞎编。
  · 智能体 `tools` 里写了**包里没有**的 server id ⇒ **忽略**（不报错、不静默绑定）
    ⇒ 清单写错 id 时，症状是"那个工具没出现"，而不是启动失败
      （领域包是受信任配置，决策 52；启动期硬失败会挡住最小部署）。

⚠️ **为什么「恒有工具」不在这份口径里**
------------------------------------
  恒有工具（检索 / 读文档 / 转人工 / 转接岗位）是**内核**的领域无关工具，
  由 `app/agent/tools/builtin.py::build_builtin_tools` 无条件绑定 ⇒
  「恒有」与「岗位绑定」是**两层**，本模块只管第二层。
  （早期曾想按字面让"没声明 tools 的员工一个工具都没有"—— 那连检索都不行 ⇒ 无法作答。）

⚠️ **相对路径解析**
------------------
  包自带脚本用**相对包根**的路径声明（`args: ["tools/equipment_server.py"]`）
  ⇒ 包可以被整个搬走 ⇒ 加载期解析成绝对路径（解析不到 ⇒ 该 server 不可用）。
  `command` 写成 `python` / `python3` / 空 ⇒ 用**当前解释器**（`sys.executable`）
  ⇒ 包不必假设目标机器上 `python` 指向哪个环境。
================================================================
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from app.packs.models import McpServerDecl, Pack

#: 声明里写这些命令名 ⇒ 用**当前解释器**跑（包不必假设目标机器的 python）
_PYTHON_COMMANDS = frozenset({"", "python", "python3"})

#: 内置 server 的声明（决策 26：工作区与 shell 留在内核，由包声明启用并绑定给岗位）
#: ⚠️ 键是**server id**，值是该 server 的脚本文件名 + **风险档 + 名称**。
#:   ⭐ 风险档必须**逐个**写对：`shell` 是 DESTRUCTIVE（每条必审批）——
#:   写成 WRITE ⇒ 任意 shell 命令自动放行 ⇒ 安全闸形同虚设。
#:   （决策 27：风险档只有一份，ActionBus 读的就是 `config["risk"]`。）
BUILTIN_SERVER_SCRIPTS: dict[str, dict[str, str]] = {
    "workspace": {
        "script": "workspace_server.py",
        "risk": "WRITE",
        "name": "工作区文件",
        "description": "read/write/edit 三件套, 路径白名单 WORKSPACE_DIR",
    },
    "shell": {
        "script": "shell_server.py",
        "risk": "DESTRUCTIVE",
        "name": "工作区 Shell",
        "description": "bash 单工具, cwd=WORKSPACE_DIR, 每条必审批",
    },
}


@dataclass(frozen=True)
class ServerBinding:
    """一个 server 的绑定信息（**传输配置 + 身份**）。

    :param server_id: server id（工具名前缀：`mcp_{server_id}_{tool}`）
    :param config: 给 `app/agent/tools/mcp_client.py` 用的传输配置
    :param risk: 风险档（server 级，决策 27）
    :param builtin: 是否是**内核内置** server（不是包自带的）
    """

    server_id: str
    config: dict
    risk: str = "READ"
    name: str = ""
    description: str = ""
    builtin: bool = False
    #: 解析失败的原因（配置不可用 ⇒ 该 server 不绑定）
    error: str = ""
    #: 每个工具的语义规格表（`tool_specs_for_server` 合并后的 action/permission/
    #: approval/risk）。⚠️ 不放 `config` 里：transport config 只装传输参数
    #: （曾把 `tools` 塞进 config ⇒ 违反"config 不携带工具清单/发现结果"的守卫）。
    tool_specs: dict = field(default_factory=dict)


@dataclass
class PackToolCatalog:
    """某个包的**工具目录**（server id → 工具）。

    ⚠️ 这是**启动期**产物（决策 28：不做工具定义的懒加载）——
    发现一次、处处复用；工具定义足迹在 trace 里计量。
    """

    pack_id: str = ""
    #: server id → 该 server 的工具名清单（工具对象由内核侧持有）
    tools: dict[str, list] = field(default_factory=dict)
    #: server id → 绑定信息
    servers: dict[str, ServerBinding] = field(default_factory=dict)
    #: 未能绑定的 server（id → 原因）
    failed: dict[str, str] = field(default_factory=dict)

    def tool_names(self) -> list[str]:
        out: list[str] = []
        for names in self.tools.values():
            out.extend(names)
        return out

    def summary(self) -> str:
        if not self.servers:
            return f"{self.pack_id}: 没有可用的领域工具"
        parts = [
            f"{sid}({len(self.tools.get(sid) or [])} 个工具)"
            for sid in sorted(self.servers)
        ]
        tail = f"，失败 {len(self.failed)} 个" if self.failed else ""
        return f"{self.pack_id}: 领域工具 " + "、".join(parts) + tail


# ============================================================
# 传输配置
# ============================================================


def _resolve_args(pack: Pack, args: tuple[str, ...]) -> tuple[str, ...]:
    """把 args 里的**相对路径**解析到包根（其它参数原样保留）。

    ⚠️ 只解析「看起来像路径」的参数（含 `/` 或以 `.` 开头的）——
    免得把 `--flag` 之类也当成路径去拼。
    """
    root = Path(pack.root)
    out: list[str] = []
    for arg in args:
        if not arg:
            out.append(arg)
            continue
        candidate = Path(arg)
        if candidate.is_absolute():
            out.append(arg)
            continue
        looks_like_path = "/" in arg or arg.startswith(".")
        if looks_like_path:
            out.append(str((root / candidate).resolve()))
        else:
            out.append(arg)
    return tuple(out)


def _base_env(pack: Pack) -> dict[str, str]:
    """server 子进程的基础环境（**进程环境 + 包内注入**）。

    ⭐ 注入 `VRSTAFF_PACK_ROOT` ⇒ 包自带脚本能定位包根（读包内图谱种子等）。
    ⭐ 注入 `PG_DSN` ⇒ 随包数据/工单 MCP server 以只读查询/受控写入访问 L1 库。
    ⚠️ **模型不可填**：这些值由产品代码在装配期决定，不来自模型参数。
    """
    env = dict(os.environ)
    env["VRSTAFF_PACK_ROOT"] = str(pack.root)
    if not env.get("PG_DSN"):
        try:
            from app.config import settings

            if settings.PG_DSN:
                env["PG_DSN"] = str(settings.PG_DSN)
        except Exception:  # noqa: BLE001 - 取不到配置时由 server 自己报错
            pass
    return env


def _contract_actions(pack: Pack) -> dict[str, dict]:
    """读取当前包契约声明的动作（用于工具声明的 action 绑定/风险合并）。

    读不到契约 ⇒ 返回空 dict（不阻断装配；写类工具的领域闸会 fail-closed）。
    """
    try:
        from app.ontology.loader import get_bundle

        bundle = get_bundle(pack.root)
        return {a.id: a.to_dict() for a in bundle.contract.actions}
    except Exception:  # noqa: BLE001
        return {}


def tool_specs_for_server(pack: Pack, decl: McpServerDecl) -> dict[str, dict]:
    """把 server 的工具语义清单合并成 ActionBus 用的每工具规格。

    合并口径（纯函数在同文件内可单测）：
      · risk = stricter_risk(server 级 risk, 动作声明的 risk)
      · approval = 工具声明优先，否则取动作声明的 approval
      · action / permission 原样带出
    """
    from app.agent.actions.risk import stricter_risk

    actions = _contract_actions(pack)
    specs: dict[str, dict] = {}
    for t in decl.tools:
        act = actions.get(t.action) if t.action else None
        action_risk = (act or {}).get("risk") or decl.risk
        merged = stricter_risk(decl.risk, action_risk)
        approval = t.approval or (act or {}).get("approval") or ""
        specs[t.name] = {
            "action": t.action,
            "permission": t.permission,
            "approval": approval,
            "risk": merged.value,
        }
    return specs


def server_config(pack: Pack, decl: McpServerDecl) -> dict:
    """把一个包声明的 server 变成传输配置。

    :raises ValueError: 声明不完整（既没有 http 地址也没有 stdio 命令）
    """
    if decl.url:
        return {
            "transport": "sse",
            "url": decl.url,
            "risk": decl.risk,
        }
    if not decl.command:
        raise ValueError("stdio server 缺少 command")
    command = sys.executable if decl.command in _PYTHON_COMMANDS else decl.command
    env = _base_env(pack)
    env.update(decl.env or {})
    return {
        "transport": "stdio",
        "command": command,
        "args": list(_resolve_args(pack, decl.args)),
        "env": env,
        "risk": decl.risk,
    }


def builtin_server_config(pack: Pack, server_id: str) -> dict:
    """内核内置 server 的传输配置（决策 26）。

    ⚠️ 内置 server 的脚本**随产品发布**（`backend/mcp_servers/`），
    不随包走 ⇒ 路径相对**产品根**解析（不是包根）。
    ⭐ 风险档来自 `BUILTIN_SERVER_SCRIPTS` 那**一份**声明 ⇒ 传输配置里
    的 `risk` 与绑定信息里的 `risk` 不会漂。
    """
    spec = BUILTIN_SERVER_SCRIPTS.get(server_id)
    if not spec:
        raise ValueError(f"未知的内置 server: {server_id!r}")
    # ⚠️ S4 迁移后本文件在 `backend/app/agent/tools/` ⇒ backend 根是 parents[3]
    backend_root = Path(__file__).resolve().parents[3]
    script = backend_root / "mcp_servers" / spec["script"]
    if not script.is_file():
        raise ValueError(f"内置 server 脚本不存在: {script}")
    env = _base_env(pack)
    return {
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(script)],
        "env": env,
        "risk": spec["risk"],
    }


def server_configs(pack: Pack) -> list[ServerBinding]:
    """包里声明的**全部** server（包自带 + 内核内置）→ 绑定信息。

    ⚠️ 单个 server 配置不成立 ⇒ **跳过并记账**（不拖垮整个装配）。
    """
    out: list[ServerBinding] = []
    for decl in pack.mcp_servers:
        try:
            config = server_config(pack, decl)
        except Exception as exc:  # noqa: BLE001 - 单个 server 配错不该拖垮启动
            out.append(
                ServerBinding(
                    server_id=decl.id,
                    config={},
                    risk=decl.risk,
                    name=decl.name,
                    description=decl.description,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
            continue
        out.append(
            ServerBinding(
                server_id=decl.id,
                config=config,
                # ⭐ 风险档**只从 config 取**（那里才是 ActionBus 真正读的那一份：
                #   `mcp_tools_to_langchain` 用 `config.get("risk")` 填 ActionRequest）
                #   ⇒ 两处各存一份会**漂**（本轮实测：把 binding 标成 WRITE 而
                #   config 仍是 READ ⇒ 实际按 READ 放行，执行了）。
                risk=str(config.get("risk") or decl.risk),
                name=decl.name,
                description=decl.description,
                tool_specs=tool_specs_for_server(pack, decl),
            )
        )

    for server_id in pack.builtin_tools:
        spec = BUILTIN_SERVER_SCRIPTS.get(server_id) or {}
        try:
            config = builtin_server_config(pack, server_id)
        except Exception as exc:  # noqa: BLE001
            out.append(
                ServerBinding(
                    server_id=server_id,
                    config={},
                    risk=spec.get("risk", "WRITE"),
                    builtin=True,
                    name=spec.get("name", ""),
                    description=spec.get("description", ""),
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
            continue
        out.append(
            ServerBinding(
                server_id=server_id,
                config=config,
                # ⭐ 风险档**只从 config 取**（ActionBus 真正读的那一份）
                risk=str(config.get("risk") or spec.get("risk") or "WRITE"),
                builtin=True,
                name=spec.get("name", ""),
                description=spec.get("description", ""),
            )
        )
    return out


# ============================================================
# 身份 → 允许的 server
# ============================================================


def allowed_server_ids(pack: Pack, agent_id: str = "") -> tuple[str, ...]:
    """某个智能体允许使用哪些 server id（**唯一定义处**）。

    :param agent_id: 智能体 id；空串 = 主管（supervisor）
    """
    declared = {s.id for s in pack.mcp_servers} | set(pack.builtin_tools)
    if not agent_id:
        agent = pack.supervisor_agent
    else:
        agent = pack.agent(agent_id)
    if agent is None:
        # 未知/已下线的智能体 ⇒ 保守：不给领域工具
        return ()
    return tuple(sid for sid in agent.tools if sid in declared)


def bound_roles(pack: Pack) -> dict[str, list[str]]:
    """server id → **绑定了它的智能体 id**（包的声明，唯一定义处）。"""
    out: dict[str, list[str]] = {}
    for agent in pack.agents:
        for sid in agent.tools:
            out.setdefault(sid, []).append(agent.id)
    return out


def server_binding(pack: Pack, server_id: str) -> ServerBinding | None:
    """按 id 取一个 server 的绑定信息（包声明的；没声明 ⇒ None）。

    ⭐ 动作执行侧（`app/agent/actions/resume.py`）按动作行上的 server_id 重建执行器
    ⇒ 它需要的是**同一个**传输配置 ⇒ 必须从这里取，不许另找一份。
    """
    for binding in server_configs(pack):
        if binding.server_id == server_id:
            return binding
    return None
