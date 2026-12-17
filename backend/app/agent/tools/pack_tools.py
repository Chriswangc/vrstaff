"""
================================================================
模块名: app/agent/tools/pack_tools.py
作用: **包自带工具**的发现、绑定与执行（切片 2）
================================================================
它是什么
--------
  内核工具（检索 / 读文档 / 转人工 / 转接岗位）是**领域无关**的；
  而「搜代码、查错误码」这类工具是**领域私有**的 ⇒ 由包携带（规约决策 25）。
  本模块负责把那部分接进内核：

    1. **发现**（启动期，决策 28「不做工具定义的懒加载」）：
       读包声明的 server → 拉起 `tools/list` → 得到工具清单。
    2. **绑定**（按身份裁剪）：某岗位只能用**自己声明过的** server 的工具
       （口径在 `app/agent/tools/toolbinding.py`）。
    3. **执行**：**全部经 ActionBus**（规约决策 27）。

⚠️⚠️ 为什么**全部**经 ActionBus（不是"只读工具直连"）
------------------------------------------------------
  决策 27 写的是「**全部调用经 ActionBus**」，而仓库里有一条**保留的承重守卫**
  `tests/actions/test_bypass_guard.py`：它用 AST 扫描 app/ 下**所有**
  「把 MCP 传输调用包成 LLM 可调用工具」的构造点，**未登记的一律算失败**，
  而且豁免登记表**必须为空**（`test_no_exemptions_remain`）。

  ⇒ 「只读工具直连 MCP」这条路**走不通**：它就是一条未登记的绕过，
    而豁免表又不允许登记 ⇒ 只能改走 ActionBus。
  ⇒ 曾经的替代想法「让只读工具绕开 ActionBus」已被这条守卫否掉（见下方
    `conversation_action_scope`）。

⭐ 那「对话里没有任务上下文」怎么办
----------------------------------
  ActionBus 要求 `action_scope()` 里绑定**动作上下文**
  （`require_action_context()` 否则直接抛错）。对话没有任务 ⇒ 曾经的死路是
  「包里带了工具，但它在对话里永远调不通」（用户故事 9 落空）。

  ⇒ 解法：**给对话开一个「会话作用域」的动作上下文**
    （`conversation_action_scope()`）：`task_id = "conversation:<会话 id>"`。
    · 动作**有归属**（审计表里有一行，事后查得到是谁、在哪次会话里做的）
      —— 这正是 `require_action_context` 想要的东西；
    · READ 档不需要审批 ⇒ 状态闸/风险闸都放行；
    · ⚠️ **幂等的副作用**：同一会话里**同参**的同名 READ 动作会命中幂等键
      ⇒ 第二次调用返回**第一次的结果**（不重跑）。读操作重读无害，
      但拿到的可能是**旧**结果 —— 这是幂等设计的既有语义，不是新引入的偏差。
    · ⚠️ **写操作**（WRITE/EXTERNAL/DESTRUCTIVE）在对话里会被风险闸拦下
      （需要审批记录，而对话没有）⇒ 工具返回失败原因 ⇒ 模型据此转人工/说明。
      这是**期望行为**：副作用必须走任务流程。

⚠️ 为什么**启动期**发现（不能在每轮装配时发现）
----------------------------------------------
  `mcp_tools_to_langchain` 内部会 `asyncio.run(list_mcp_tools_cached(...))`
  —— 在**运行中的事件循环**里调 `asyncio.run` 会抛
  "loop already running"，而那里 `except Exception: return []`
  ⇒ 工具会**静默消失**（症状：包里明明带了工具，模型却看不到）。
  ⇒ 发现与构造都放在**启动期的一个工作线程**里做（有独立事件循环），
    结果进目录（`PackToolCatalog`），每轮只是**取用**。
================================================================
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from langchain_core.tools import BaseTool

from app.packs.models import Pack
from app.agent.tools.toolbinding import PackToolCatalog, ServerBinding, allowed_server_ids

logger = logging.getLogger(__name__)

#: 工具名前缀（决策 27：`mcp_{server}_{tool}`）
TOOL_PREFIX = "mcp_"


def mcp_tool_name(server_id: str, tool_name: str) -> str:
    """领域工具的**统一**命名（唯一定义处）。

    ⚠️ 命名空间隔离：两个 server 里的同名工具不能互相覆盖。
    """
    return f"{TOOL_PREFIX}{server_id}_{tool_name}"


# ============================================================
# 对话里跑领域工具
# ============================================================


def invoke_domain_tool(
    tool: BaseTool,
    args: dict,
    *,
    conversation_id: str = "",
    requested_by: str = "",
    permissions: tuple[str, ...] = (),
    task_id: str = "",
    step_index: int = 0,
    task_status: str = "EXECUTING",
):
    """跑一个**领域工具**（包自带）：开好动作作用域（会话 / 任务）再执行。

    · 对话路径 ⇒ `conversation_action_scope`（归属 = `conversation:<id>`）
    · 任务/task harness 路径 ⇒ `task_action_scope`（归属 = 真 task_id）
    全部经 ActionBus（bypass 守卫豁免表必须为空）。
    """
    if task_id:
        from app.agent.actions.task import task_action_scope

        with task_action_scope(
            task_id,
            step_index=step_index,
            requested_by=requested_by,
            task_status=task_status,
            permissions=tuple(permissions),
        ):
            return tool.invoke(args)
    from app.agent.actions.conversation import conversation_action_scope

    with conversation_action_scope(
        conversation_id, requested_by=requested_by, permissions=tuple(permissions)
    ):
        return tool.invoke(args)


# ============================================================
# 工具构造
# ============================================================


def build_server_tools(binding: ServerBinding) -> list[BaseTool]:
    """把一个 server 的工具变成可绑定的工具列表。

    ⭐ **必须经 ActionBus**：这里调用的是 `mcp_tools_to_langchain` ——
    它内部把工具的 func 转发到 `ActionBus.invoke()`（风险闸 + 幂等 + 审计）。
    本模块**不自己**构造 MCP 工具 ⇒ 承重守卫 `tests/actions/test_bypass_guard.py`
    扫不出新的绕过点（那是刻意的：绕过表必须为空）。
    """
    from app.agent.tools.mcp_client import mcp_tools_to_langchain

    return list(
        mcp_tools_to_langchain(
            binding.config, binding.server_id, tool_specs=binding.tool_specs
        )
    )


# ============================================================
# 发现（启动期）
# ============================================================


def discover_pack_tools(
    pack: Pack,
    *,
    discover: Callable[[ServerBinding], list[dict]] | None = None,
    build: Callable[[ServerBinding], list[BaseTool]] | None = None,
) -> PackToolCatalog:
    """发现包里的领域工具（**启动期**调用一次）。

    :param discover: 注入的发现函数（守卫用假实现，不拉子进程）
    :param build: 注入的工具构造函数（守卫用假实现）
    :return: 工具目录（`server id → 工具`）
    """
    from app.agent.tools.toolbinding import server_configs

    catalog = PackToolCatalog(pack_id=pack.id)
    for binding in server_configs(pack):
        if binding.error:
            catalog.failed[binding.server_id] = binding.error
            logger.warning(
                "[kernel.pack_tools] server %s 配置不可用: %s", binding.server_id, binding.error
            )
            continue
        # ① 先自己发现一次：**为了把失败原因说清楚**
        #   （`mcp_tools_to_langchain` 内部把发现失败降级成空列表 ⇒ 静默）
        try:
            descriptors = (
                discover(binding) if discover is not None else _default_discover(binding)
            )
        except Exception as exc:  # noqa: BLE001 - server 不可用不该拖垮启动
            catalog.failed[binding.server_id] = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "[kernel.pack_tools] 发现 server %s 的工具失败: %s: %s",
                binding.server_id,
                type(exc).__name__,
                exc,
            )
            continue
        if not descriptors:
            catalog.failed[binding.server_id] = "没有发现任何工具"
            continue
        # ② 再构造工具（**经 ActionBus** 的那条路）
        try:
            tools = build(binding) if build is not None else build_server_tools(binding)
        except Exception as exc:  # noqa: BLE001
            catalog.failed[binding.server_id] = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "[kernel.pack_tools] 构造 server %s 的工具失败: %s: %s",
                binding.server_id,
                type(exc).__name__,
                exc,
            )
            continue
        if not tools:
            catalog.failed[binding.server_id] = "工具构造结果为空"
            continue
        catalog.servers[binding.server_id] = binding
        catalog.tools[binding.server_id] = list(tools)
    return catalog


def _default_discover(binding: ServerBinding) -> list[dict]:
    """默认的发现实现（真的去拉 `tools/list`）。"""
    from app.agent.tools.mcp_client import list_mcp_tools_cached

    return _run_coroutine_sync(list_mcp_tools_cached(binding.config))


def _run_coroutine_sync(coro: Any) -> Any:
    """把协程跑完并返回结果。

    ⚠️ 必须在**没有运行中事件循环**的上下文里调用（本模块的发现发生在
    启动期的工作线程里）⇒ 直接 `asyncio.run`。
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # 兜底：万一在事件循环里被调到 ⇒ 另起线程跑（而不是炸掉）
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


# ============================================================
# 绑定（按身份裁剪）
# ============================================================


def build_pack_tools(pack: Pack, agent_id: str, catalog: PackToolCatalog) -> list[BaseTool]:
    """按智能体挑出**它能用的**领域工具。

    ⭐ 口径在 `app/agent/tools/toolbinding.py::allowed_server_ids`（唯一定义处）：
       空 = 主管；非空 ⇒ 该智能体声明过的 server 的工具。
    """
    out: list[BaseTool] = []
    for server_id in allowed_server_ids(pack, agent_id):
        tools = catalog.tools.get(server_id)
        if tools:
            out.extend(tools)
    return out


def build_domain_tools(pack: Pack, agent_id: str = "") -> list[BaseTool]:
    """按当前智能体取**领域工具**（内核侧入口：目录来自进程内登记）。"""
    return build_pack_tools(pack, agent_id, get_catalog(pack.id))


# ============================================================
# 目录登记（进程内，按包 id）
# ============================================================

#: pack id → 工具目录（**启动期**填充一次）
_CATALOGS: dict[str, PackToolCatalog] = {}


def set_catalog(catalog: PackToolCatalog) -> None:
    """登记某个包的工具目录（启动期调用一次）。"""
    _CATALOGS[catalog.pack_id] = catalog


def get_catalog(pack_id: str) -> PackToolCatalog:
    """取某个包的工具目录（**没有就是空目录**，不是异常）。

    ⚠️ 空目录 ⇒ 该包**没有**领域工具（最小包就是这样）⇒ 内核照常工作。
    """
    return _CATALOGS.get(pack_id) or PackToolCatalog(pack_id=pack_id)
