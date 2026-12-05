"""
================================================================
测试: 假 LLM 的脚本工具名必须是真名 (E2E 基础设施守卫)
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
  R1 脚本里的每个 tool_name 都能在真实 MCP server / 内置工具里找到
  R2 required 参数齐全 (少参数会让工具调用在执行期报 schema 错)
  R3 剧本覆盖审批闭环真正需要的那几个动作(防止改脚本时漏掉关键项)

对应 SPEC: docs/e2e-testing.md §7 第 2 项「fake LLM stub server」
================================================================
"""

import ast
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev.fake_llm_server import DEFAULT_SCRIPTS, kernel_tool_names  # noqa: E402


def _kernel_tool_names() -> set[str]:
    """内核（`app/kernel/tools.py`）bind 的内置工具名。

    ⭐ 从**产品源码**抽（`fake_llm_server.kernel_tool_names`），不手抄 ——
      手抄的名单会随内核演进悄悄过期，而过期的症状是「静默回落纯文本」。
    """
    return kernel_tool_names()


def _mcp_tool_names() -> set[str]:
    """扫 mcp_servers/*.py 里 `@<任意>.tool()` 装饰的函数名。

    ⚠️ 变量名不能写死成 `mcp`: 真实代码用的是 `@srv.tool()`
    (FastMCP 实例名各文件不同), 写死会让扫描**静默返回空集** ——
    守卫自己失效还报"名字不存在", 比没有守卫更坏。所以按属性名
    `.tool()` 匹配, 不挑接收者。

    用 **AST** 而不是 import: import 会真起 MCP server, 且这些模块
    依赖 mcp SDK, 守卫不该为了查名字把整个依赖树拖进来。
    """
    import glob

    names: set[str] = set()
    # tests/test_fake_llm_scripts.py → 上两级是 backend/, 再进 mcp_servers/
    root = os.path.join(os.path.dirname(__file__), "..", "mcp_servers")
    for path in glob.glob(os.path.join(root, "*.py")):
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                target = deco.func if isinstance(deco, ast.Call) else deco
                if isinstance(target, ast.Attribute) and target.attr == "tool":
                    names.add(node.name)
    return names


def _builtin_tool_names() -> set[str]:
    """内置工具名 (`@tool` / `@tool(...)` 装饰的函数)。

    扫 app/agents 全树: 工具不只在 agents/tools/ 下 —— diagnostic_tools.py
    里也有一批(排障路径的 search_code_tool 等)。只扫一个子目录会让
    守卫把合法工具报成"不存在"。
    """
    import glob

    names: set[str] = set()
    root = os.path.join(os.path.dirname(__file__), "..", "app", "agents")
    for path in glob.glob(os.path.join(root, "**", "*.py"), recursive=True):
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                target = deco.func if isinstance(deco, ast.Call) else deco
                if isinstance(target, ast.Name) and target.id == "tool":
                    names.add(node.name)
    return names


def _dispatch_tool_names() -> set[str]:
    """supervisor 的派单工具名, 取自 **profile 声明**。

    ⚠️ 这批工具 AST 扫不到, 也不是 @tool 装饰的: 它们由
    supervisor._build_agent_tools 在运行期按 `profile.intents[].tool_name`
    动态造出来(是路由信号, 不是执行器)。所以这里 import profile 取名,
    而不是猜一个前缀。
    """
    try:
        from app.domain.loader import get_profile

        return {s.tool_name for s in get_profile().intents if s.tool_name}
    except Exception as exc:  # noqa: BLE001 - 守卫自身失效要说清, 不能静默放行
        raise AssertionError(f"取派单工具名失败 (profile 不可用?): {exc}") from exc


def _namespaced_mcp_tool_names() -> set[str]:
    """**模型实际看到**的 MCP 工具名, 按装配时的前缀规则推导。

    ⭐ 这条是 2026-10-10 踩坑换来的: 只验"名字存在于某个源"是不够的 ——
    mcp_client.py:550 给每个 MCP 工具加了 `mcp_{server_label}_{tool}` 前缀,
    而 employees.py:107 传入的 server_label 就是扩展 id, 模型看到的是
    `mcp_finance_server_submit_reimbursement`。脚本写裸名时, 只比对源码
    函数名的守卫照样绿, 而线上永远不命中 → 静默回落纯文本 →
    审批用例报出"风险闸失效"这种指错方向的结论。

    所以这里用**与生产同一套规则**展开可见名(server_label 取扩展 id),
    裸名与全名都算合法, 其他任何拼法(漏前缀/拼错 server/拼错 tool)都会红。
    """
    from app.api.extensions import BUILTIN_MCP_SERVERS

    # BUILTIN_MCP_SERVERS 是 tuple[dict]; server_label = 扩展 id
    labels = [
        entry["id"]
        for entry in BUILTIN_MCP_SERVERS
        if isinstance(entry, dict) and entry.get("id")
    ]
    return {f"mcp_{label}_{tool}" for label in labels for tool in _mcp_tool_names()}


def _structured_output_tool_names() -> set[str]:
    """`with_structured_output` 的**结构化输出工具名**(第三类调用点)。

    ⭐ 这类名字既不是 @tool 也不是 MCP, 而是 pydantic 模型直接当 function
    schema 传给模型(intent.py::IntentResult / entity.py::ExtractedEntities)。
    漏掉这一类, 守卫会把正确的剧本判成"引用了不存在的工具"。
    """
    names: set[str] = set()
    try:
        from app.agents.entity import ExtractedEntities
        from app.agents.intent import IntentResult

        names.add(IntentResult.__name__)
        names.add(ExtractedEntities.__name__)
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"取结构化输出模型失败: {exc}") from exc
    return names


class TestFakeLLMScripts:
    def test_every_script_tool_name_exists(self):
        """R1: 脚本里的工具名必须在**模型可见**的工具清单里。

        拼错或漏命名空间前缀的后果是**静默回落纯文本**(见文件头), 不报错。
        """
        known = (
            _mcp_tool_names()
            | _builtin_tool_names()
            | _dispatch_tool_names()
            | _namespaced_mcp_tool_names()
            | _structured_output_tool_names()
            | _kernel_tool_names()
        )
        assert known, "工具扫描全空 —— 扫描方式本身坏了"
        unknown = [s.tool_name for s in DEFAULT_SCRIPTS if s.tool_name not in known]
        assert not unknown, (
            f"假 LLM 脚本引用了模型看不到的工具: {unknown}。\n"
            f"可见 MCP 全名(带前缀): {sorted(_namespaced_mcp_tool_names())}\n"
            f"可见内置工具: {sorted(_builtin_tool_names())}\n"
            f"可见派单工具: {sorted(_dispatch_tool_names())}\n"
            f"可见内核工具: {sorted(_kernel_tool_names())}\n"
            f"可见结构化输出工具: {sorted(_structured_output_tool_names())}"
        )

    def test_action_scripts_use_namespaced_names(self):
        """R1b: 带参脚本必须用**带前缀的全名**, 不能写裸名。

        单列一条是因为它是最隐蔽的那种错: 上面的集合同时收了裸名,
        所以"写了裸名"能通过 R1 —— 但模型永远看不到裸名。
        """
        args_scripts = [s for s in DEFAULT_SCRIPTS if s.args]
        # 只有 **MCP 工具**才需要 mcp_ 前缀; 派单工具、结构化输出工具与
        # **内核内置工具**都不带（内核是 `bind_tools` 直绑，模型看到的就是裸名）。
        exempt = _dispatch_tool_names() | _structured_output_tool_names() | _kernel_tool_names()
        for script in args_scripts:
            if script.tool_name in exempt:
                continue
            assert script.tool_name.startswith("mcp_"), (
                f"{script.tool_name} 看起来是裸名 —— MCP 工具装配时会加 "
                f"mcp_{{server}}_{{tool}} 前缀(mcp_client.py:550), 模型看不到裸名"
            )

    def test_intent_script_matches_pydantic_schema(self):
        """⭐ 剧本里的 IntentResult 参数必须与 pydantic 模型**逐字段对齐**。

        2026-10-10 实测: 剧本里没写 IntentResult 时, 假 LLM 回落纯文本 →
        intent 节点拿不到分类 → 一律落 general_conversation **短路** →
        整条链没有检索节点 → 对话不发 sources。那种失败看起来像
        "检索链路坏了", 真因只是分类这步没喂对。

        字段少了更隐蔽: with_structured_output 返回 None, **同样是静默回落**。
        所以这里对着真模型校验字段名, 而不是照抄一份"看起来对"的字典。
        """
        from app.agents.intent import IntentResult

        script = next((s for s in DEFAULT_SCRIPTS if s.tool_name == "IntentResult"), None)
        assert script is not None, (
            "剧本里没有 IntentResult —— 对话会一律落 general_conversation 短路, "
            "检索节点永远不进, sources 事件永远不发"
        )

        model_fields = set(IntentResult.model_fields)
        given = set(script.args)
        missing = model_fields - given
        assert not missing, (
            f"IntentResult 剧本缺字段 {sorted(missing)} —— "
            f"pydantic 校验会拒掉整个结构化结果, 表现为静默回落纯文本。"
            f"模型字段: {sorted(model_fields)}"
        )
        # intent 值本身也要在 domain profile 声明的闭集里
        from app.domain.loader import get_profile

        valid = {s.id for s in get_profile().intents}
        assert script.args["intent"] in valid, (
            f"剧本里的 intent={script.args['intent']!r} 不在 profile 闭集 {sorted(valid)} —— "
            f"会被 _normalize_intent 拒掉并落兜底分支(故障点离现场很远)"
        )

    def test_repeated_call_is_answered_with_text_to_terminate_loop(self):
        """R4: 同一工具被调过后必须回纯文本, 否则工具循环永不收敛。

        员工工具循环有 MAX_TOOL_STEPS=8 的硬上限(防死循环烧 token)。
        无状态的假 LLM 每步都回同一个 tool_call → 8 步打满 →
        任务 FAILED, 用例报"超出最大工具步数"。真实 LLM 是"看到工具
        结果就总结收尾", 所以假 LLM 必须照抄这个行为。

        ⚠️ 历史消息形状按**生产真实形状**构造 (employees.py:506):
           `ToolMessage(content=..., tool_call_id=...)` 没有 name 字段,
           只能靠 tool_call_id 关联到 assistant.tool_calls 才知道是哪个
           工具被调过。用带 name 的理想消息来测, 会让守卫绿在假形状上。
        """
        from scripts.dev.fake_llm_server import _script_or_none

        target = next(
            s for s in DEFAULT_SCRIPTS if s.tool_name.endswith("submit_reimbursement")
        )
        tools = [{"type": "function", "function": {"name": target.tool_name}}]
        call_id = "call_abc123"

        # 第一步: 历史里没有该工具 → 应该派单
        first = _script_or_none({"messages": [], "tools": tools}, DEFAULT_SCRIPTS)
        assert first is not None, "第一步就该派单(否则动作永不发生)"

        # 第二步: 生产形状的历史(name=None, 靠 tool_call_id 关联) → 必须收尾
        second = _script_or_none(
            {
                "messages": [
                    {"role": "user", "content": "提交报销"},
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
                    # 会永远判成"没调过", 于是循环打满 8 步。
                    {
                        "role": "tool",
                        "content": "已受理, 等待审批",
                        "tool_call_id": call_id,
                    },
                ],
                "tools": tools,
            },
            DEFAULT_SCRIPTS,
        )
        assert second is None, (
            "工具已在历史里被调用过, 仍继续派同一个 tool_call → "
            "工具循环会打满 MAX_TOOL_STEPS(8) 让任务 FAILED"
        )

    def test_script_args_cover_required_params(self):
        """R2: 带参脚本必须给齐 required 参数, 否则执行期才报 schema 错。"""
        for script in DEFAULT_SCRIPTS:
            if not script.args:
                continue
            assert isinstance(script.args, dict), script
            # 已知需要必填参数的三个写操作
            if script.tool_name == "submit_reimbursement":
                for key in ("employee_name", "amount", "category"):
                    assert key in script.args, (
                        f"submit_reimbursement 缺必填参数 {key}: {script.args}"
                    )

    def test_approval_loop_action_is_scripted(self):
        """R3: 审批闭环用例依赖的 EXTERNAL 动作必须在剧本里。

        这条最关键: 少这一条, `--offline-llm` 下的审批用例会以
        "风险闸失效" 的假象变红, 而没人会去查假 LLM 的脚本。
        ⚠️ 用**带前缀的全名**断言 —— 剧本里若是裸名, 同样等于没剧本。
        """
        names = {s.tool_name for s in DEFAULT_SCRIPTS}
        assert "mcp_finance_server_submit_reimbursement" in names, (
            f"审批闭环所需的 submit_reimbursement 不在剧本里: {sorted(names)}"
        )
