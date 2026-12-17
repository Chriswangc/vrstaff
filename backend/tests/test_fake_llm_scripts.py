"""
================================================================
test_fake_llm_scripts.py — 假 LLM 剧本的工具名 / 参数守卫（E2E 基础设施）
================================================================

背景 (2026-10-10 实测):
  `--offline-llm` 首跑就在审批闭环用例上红:
      AssertionError: EXTERNAL 动作未卡审批: status=DONE —— 风险闸失效

  那个"风险闸失效"是**假的**。根因是假 LLM 脚本里写了一个不存在的
  工具名 (finance_submit_expense), 于是:
    脚本不命中 → 回落纯文本 → 员工没调任何动作 → 没有 EXTERNAL 动作
    → 没人卡审批 → 任务直接 DONE
  用例把"没触发"读成了"闸失效", 排查方向被整整带偏一格 —— 这正是
  **静默回落**最贵的地方: 它不报错, 只是让上游断言变成一句假话。

所以这里把它变成自动守卫:
  R1 剧本里的每个 tool_name 都是**模型看得见**的真名
     （内核裸名 + MCP 命名空间全名 `mcp_{server_id}_{tool}`）
  R2 带参剧本必须给齐**必填参数**（少参数要到执行期才报 schema 错）
  R3 同一工具被调过之后必须收尾（否则工具循环永不收敛）
  R4 旧编排的工具名必须已经清干净（留着只是误导）

⭐ 切片 2 · 2d 之后的口径（为什么「可见名」的来源变了）:
  · server 的归属从 **extensions 表**搬到了**领域包** ⇒
    MCP 工具的 `server_id` 由**包**决定 ⇒ 可见名集合要**按包**算，
    不能抄一份旧名单（旧名单 = 死名单 = 静默退化的守卫）。
  · 数据库种子下线 ⇒ 旧 demo server（finance/hr/ops/sales）**不再注册**
    ⇒ 它们的剧本（`mcp_finance_server_*`）**整族删除**：工具不存在了，
    剧本留着只是**死剧本**（比没有剧本更坏）。
  · 内核工具的名字与必填参数**从产品源码抽**（AST + pydantic 模型），
    不手抄 —— 手抄的名单会随内核演进悄悄过期，而过期的症状是
    「静默回落纯文本」，没有任何报错。
================================================================
"""

from __future__ import annotations

import ast
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev.fake_llm_server import (  # noqa: E402
    DEFAULT_SCRIPTS,
    harness_tool_names,
    harness_tool_required_params,
    kernel_tool_names,
)


def _kernel_tool_names() -> set[str]:
    """内核（`app/agent/tools/builtin.py`）bind 的内置工具名。

    ⭐ 从**产品源码**抽（`fake_llm_server.kernel_tool_names`），不手抄 ——
      手抄的名单会随内核演进悄悄过期，而过期的症状是「静默回落纯文本」。
    """
    return kernel_tool_names()


def _kernel_tool_required_params() -> dict[str, set[str]]:
    """内核工具名 → **必填参数**（从 pydantic 输入模型读，不手抄）。

    ⭐ 为什么要真读模型: 参数名写错一个字母 ⇒ 执行期报 schema 错 ⇒
      用例报出"工具调不通"这种指错方向的结论。
    """
    # ⚠️ S4：内核内置工具从 `app/agent/kernel/tools.py` 迁到
    #   `app/agent/tools/builtin.py`（旧模块已删）⇒ 路径要跟着走。
    from app.agent.tools import builtin as tools_mod

    src_path = tools_mod.__file__
    tree = ast.parse(open(src_path, encoding="utf-8-sig").read())
    name_to_model: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == "_make"):
            continue
        if len(node.args) < 3:
            continue
        name_node, schema_node = node.args[0], node.args[2]
        if isinstance(name_node, ast.Constant) and isinstance(name_node.value, str):
            if isinstance(schema_node, ast.Name):
                name_to_model[name_node.value] = schema_node.id

    out: dict[str, set[str]] = {}
    for tool_name, model_name in name_to_model.items():
        model = getattr(tools_mod, model_name, None)
        if model is None or not hasattr(model, "model_fields"):
            continue
        required = {
            field
            for field, spec in model.model_fields.items()
            if getattr(spec, "is_required", lambda: False)()
        }
        out[tool_name] = required
    return out


def _decorated_tool_names(path: str) -> set[str]:
    """扫一个 MCP server 脚本里 `@<任意>.tool()` 装饰的函数名。

    ⚠️ 变量名不能写死成 `mcp`: 真实代码用的是 `@srv.tool()`
      (FastMCP 实例名各文件不同), 写死会让扫描**静默返回空集** ——
      守卫自己失效还报"名字不存在", 比没有守卫更坏。所以按属性名
      `.tool()` 匹配, 不挑接收者。

    用 **AST** 而不是 import: import 会真起 MCP server, 且这些模块
    依赖 mcp SDK, 守卫不该为了查名字把整个依赖树拖进来。
    """
    names: set[str] = set()
    try:
        tree = ast.parse(open(path, encoding="utf-8-sig").read())
    except (OSError, SyntaxError):
        return names
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            target = deco.func if isinstance(deco, ast.Call) else deco
            if isinstance(target, ast.Attribute) and target.attr == "tool":
                names.add(node.name)
    return names


def _mcp_tool_required_params(path: str) -> dict[str, set[str]]:
    """MCP server 脚本 → 工具名 → 必填参数（函数签名里没有默认值的）。"""
    try:
        tree = ast.parse(open(path, encoding="utf-8-sig").read())
    except (OSError, SyntaxError):
        return {}
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_tool = False
        for deco in node.decorator_list:
            target = deco.func if isinstance(deco, ast.Call) else deco
            if isinstance(target, ast.Attribute) and target.attr == "tool":
                is_tool = True
        if not is_tool:
            continue
        args = node.args
        names = [a.arg for a in args.posonlyargs + args.args if a.arg not in ("self", "cls")]
        required = set(names[: len(names) - len(args.defaults)]) if args.defaults else set(names)
        out[node.name] = required
    return out


def _pack_server_scripts() -> dict[str, str]:
    """**激活的包**里声明的 server id → 它的脚本路径。

    ⭐ 口径：server 的归属随包走（决策 25 / 44 / 49）⇒ 可见名的
      `server_id` 取自**包的声明**，不是取自某个写死的名单。
    """
    from pathlib import Path

    from app.packs.runtime import get_active_pack
    from app.agent.tools.toolbinding import BUILTIN_SERVER_SCRIPTS

    pack = get_active_pack()
    backend_root = Path(__file__).resolve().parents[1]
    out: dict[str, str] = {}

    for decl in pack.mcp_servers:
        if decl.url:
            continue  # SSE server：脚本不在本地，工具名由远端决定
        for arg in decl.args:
            if not arg.endswith(".py"):
                continue
            candidate = Path(arg)
            if not candidate.is_absolute():
                candidate = Path(pack.root) / candidate
            out[decl.id] = str(candidate)
            break

    for server_id, spec in BUILTIN_SERVER_SCRIPTS.items():
        out.setdefault(
            server_id, str(backend_root / "mcp_servers" / spec["script"])
        )
    return out


def _namespaced_mcp_tool_names() -> set[str]:
    """**模型实际看到**的 MCP 工具名（按装配时的前缀规则推导）。

    ⭐ 这条是 2026-10-10 踩坑换来的: 只验"名字存在于某个源"是不够 ——
      mcp_client.py 给每个 MCP 工具加了 `mcp_{server_id}_{tool}` 前缀,
      裸名模型永远看不到 ⇒ 静默回落纯文本 ⇒
      审批用例报出"风险闸失效"这种指错方向的结论。
    """
    names: set[str] = set()
    for server_id, script in _pack_server_scripts().items():
        for tool in _decorated_tool_names(script):
            names.add(f"mcp_{server_id}_{tool}")
    return names


def _mcp_required_params() -> dict[str, set[str]]:
    """`mcp_{server_id}_{tool}` → 必填参数。"""
    out: dict[str, set[str]] = {}
    for server_id, script in _pack_server_scripts().items():
        for tool, required in _mcp_tool_required_params(script).items():
            out[f"mcp_{server_id}_{tool}"] = required
    return out


#: 旧编排遗留的工具名 —— 模型当前**看不到**它们（旧 supervisor / intent 节点已删）。
LEGACY_ORCHESTRATION_TOOL_NAMES = frozenset(
    {
        "IntentResult",        # 旧意图节点的结构化输出工具
        "ExtractedEntities",   # 旧实体抽取节点的结构化输出工具
        "ask_knowledge",       # 旧 supervisor 的派单工具
        "ask_troubleshoot",    # 旧 supervisor 的派单工具
        "transfer_to_employee",  # S4 已删除的多岗位转接工具
    }
)


class TestFakeLLMScripts:
    def test_every_script_tool_name_exists(self):
        """R1: 剧本里的工具名必须是**模型可见**的真名。

        拼错或漏命名空间前缀的后果是**静默回落纯文本**(见文件头), 不报错。
        """
        known = (
            _kernel_tool_names()
            | _namespaced_mcp_tool_names()
            | harness_tool_names()
        )
        assert known, "工具扫描全空 —— 扫描方式本身坏了"
        unknown = [s.tool_name for s in DEFAULT_SCRIPTS if s.tool_name not in known]
        assert not unknown, (
            f"假 LLM 脚本引用了模型看不到的工具: {unknown}。\n"
            f"可见内核工具: {sorted(_kernel_tool_names())}\n"
            f"可见 harness 工具: {sorted(harness_tool_names())}\n"
            f"可见 MCP 全名(带前缀): {sorted(_namespaced_mcp_tool_names())}"
        )

    def test_kernel_script_tool_names_are_real(self):
        """⭐ 内核剧本的工具名必须是**内核 bind 的真名**。

        内核是 `bind_tools` 直绑 ⇒ 模型看到的就是裸名; 手抄一份名单会随
        内核演进悄悄过期, 而过期的症状是「静默回落纯文本」。
        """
        known = _kernel_tool_names()
        assert known, "内核工具扫描为空 —— 扫描方式本身坏了"
        kernel_scripts = [s for s in DEFAULT_SCRIPTS if s.tool_name in known]
        assert kernel_scripts, "剧本里一个内核工具都没有 —— 离线路径走不到内核"
        unknown = [s.tool_name for s in kernel_scripts if s.tool_name not in known]
        assert not unknown, (
            f"剧本里的内核工具名 {unknown} 不在 app/agent/tools/builtin.py 的 bind 清单里 —— "
            f"模型看不到 ⇒ 静默回落纯文本。实际可见: {sorted(known)}"
        )

    def test_no_bare_mcp_tool_names_in_scripts(self):
        """⭐⭐ 带参剧本**不许写 MCP 裸名** —— 必须是 `mcp_{server}_{tool}` 全名。

        单列一条是因为它是最隐蔽的那种错: R1 的集合可能同时收了裸名,
        所以"写了裸名"能通过 R1 —— 但模型永远看不到裸名(装配时加前缀)。
        """
        bare: set[str] = set()
        for script in _pack_server_scripts().values():
            bare |= _decorated_tool_names(script)
        offenders = [
            s.tool_name for s in DEFAULT_SCRIPTS if s.tool_name in bare and s.args
        ]
        assert not offenders, (
            f"剧本里写了 MCP 裸名 {offenders} —— MCP 工具装配时会加 "
            f"mcp_{{server}}_{{tool}} 前缀, 模型看不到裸名 ⇒ 静默回落纯文本"
        )

    def test_mcp_scripts_use_namespaced_names(self):
        """⭐ MCP 家族的剧本名必须**逐字**等于装配后的可见名。"""
        namespaced = _namespaced_mcp_tool_names()
        mcp_scripts = [s for s in DEFAULT_SCRIPTS if s.tool_name.startswith("mcp_")]
        if not mcp_scripts:
            # ⭐ 没有 MCP 剧本时这条**不能装作绿**: 它必须说清"当前没有作用对象",
            #   而不是让读者以为"验过了"。
            pytest.skip("当前剧本表里没有 MCP 家族的剧本（无作用对象）")
        offenders = [
            s.tool_name for s in mcp_scripts if s.tool_name not in namespaced
        ]
        assert not offenders, (
            f"剧本里的 MCP 工具名 {offenders} 不是任何 server 的可见全名 —— "
            f"拼错 server_id 或 tool 名 ⇒ 模型看不到。\n"
            f"可见全名: {sorted(namespaced)}"
        )

    def test_repeated_call_is_answered_with_text_to_terminate_loop(self):
        """R3: 同一工具被调过后必须收尾, 否则工具循环永不收敛。

        员工工具循环有 MAX_TOOL_STEPS 的硬上限(防死循环烧 token)。
        无状态的假 LLM 每步都回同一个 tool_call → 步数打满 →
        任务 FAILED, 用例报"超出最大工具步数"。真实 LLM 是"看到工具
        结果就总结收尾", 所以假 LLM 必须照抄这个行为。

        ⚠️ 历史消息形状按**生产真实形状**构造:
           `ToolMessage(content=..., tool_call_id=...)` 没有 name 字段,
           只能靠 tool_call_id 关联到 assistant.tool_calls 才知道是哪个
           工具被调过。用带 name 的理想消息来测, 会让守卫绿在假形状上。
        """
        from scripts.dev.fake_llm_server import _script_or_none

        target = next(s for s in DEFAULT_SCRIPTS if s.tool_name == "knowledge_search")
        tools = [{"type": "function", "function": {"name": target.tool_name}}]
        call_id = "call_abc123"

        # 第一步: 历史里没有该工具 → 应该派单
        first = _script_or_none({"messages": [], "tools": tools}, DEFAULT_SCRIPTS)
        assert first is not None, "第一步就该派单(否则动作永不发生)"

        # 第二步: 生产形状的历史(name=None, 靠 tool_call_id 关联) → 必须收尾
        second = _script_or_none(
            {
                "messages": [
                    {"role": "user", "content": "查一下资料"},
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {
                                    "name": target.tool_name,
                                    "arguments": "{}",
                                },
                            }
                        ],
                    },
                    # ⚠️ 真实 ToolMessage 没有 name —— 实测踩过: 按 name 判定
                    # 会永远判成"没调过", 于是循环打满步数上限。
                    {
                        "role": "tool",
                        "content": "检索结果",
                        "tool_call_id": call_id,
                    },
                ],
                "tools": tools,
            },
            DEFAULT_SCRIPTS,
        )
        assert second is None, (
            "工具已在历史里被调用过, 仍继续派同一个 tool_call → "
            "工具循环会打满 MAX_TOOL_STEPS 让任务 FAILED"
        )

    def test_script_args_cover_required_params(self):
        """R2: 带参剧本必须给齐 required 参数, 否则执行期才报 schema 错。

        ⭐ 必填参数**从产品代码读**（内核=pydantic 模型 / MCP=函数签名），
          不手抄 ⇒ 内核改了签名，这条会自动跟着红，而不是变成空转。
        """
        required_by_tool = (
            _kernel_tool_required_params()
            | _mcp_required_params()
            | harness_tool_required_params()
        )
        checked = 0
        for script in DEFAULT_SCRIPTS:
            if not script.args:
                continue
            required = required_by_tool.get(script.tool_name)
            if required is None:
                continue
            checked += 1
            missing = sorted(required - set(script.args))
            assert not missing, (
                f"{script.tool_name} 缺必填参数 {missing}: {script.args}"
            )
        assert checked, (
            "剧本里没有带参且已知的工具 —— R2 这条守卫没有作用对象, 等于空转"
        )

    def test_legacy_orchestration_scripts_are_absent(self):
        """⭐ 旧编排的剧本工具名必须**已经清干净**。

        留着它们不会报错, 只是**永远命中不了** —— 但它们让人以为
        "旧编排的链路还有剧本兜底", 排查时会被带偏。
        """
        offenders = sorted(
            {
                s.tool_name
                for s in DEFAULT_SCRIPTS
                if s.tool_name in LEGACY_ORCHESTRATION_TOOL_NAMES
            }
        )
        assert not offenders, (
            f"假 LLM 剧本里还留着旧编排工具名 {offenders} —— "
            "这些工具已随 app/agents/ 与旧 supervisor 一起删除, "
            "剧本留着它们只是误导(永远命中不了)"
        )
