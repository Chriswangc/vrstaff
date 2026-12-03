"""
================================================================
模块名: test_employee_agent_budget_guard.py
作用: 钉住「员工侧 ReAct 循环（deepagents 路径）的护栏」
级别: L0 单元测试
================================================================

为什么要有这个守卫（2026-12-03 实测出来的缺口）:
  研究员员工（app/agents/deep_employee.py）走 deepagents 的长程编排。
  此前这条路径**既没有墙钟预算、也没有 recursion_limit** ⇒ 落到 deepagents
  的**默认 recursion_limit=9999**（deepagents/graph.py:1004）⇒
  一个「MCP 工具不可达 / 模型反复打转」的任务能一直跑到前端 180s 超时 ——
  与 2026-11-23 诊断侧「取证循环永不返回 ⇒ 前端 180 秒空等」同一种病，
  只是换了工位：**普通员工路径有 MAX_TOOL_STEPS=8 的步数上限，只有 deepagents 没有**。

本守卫钉住六条不变量（结构级，用源码取证 —— 删掉任何一条都必须红）:
  R1 显式步数上限: 必须自己设 recursion_limit（不许依赖 9999 默认）
  R2 工具也要包进预算（只给模型加闸 ⇒ 工具挂死那一轮照样吊死）
  R3 模型要包进预算壳（模型决策本身也会挂）
  R4 限额只在 config.py 一处（不许把秒数硬编码进业务代码）
  R5 总预算必须明显小于前端等待窗口 180s（与诊断侧同一纪律）
  R6 两层保险都在: 模型侧抛超限 + invoke 后查 budget.breach（工具侧登记的违约）

另有两层保险的行为级验证（能红）:
  B1 模型侧抛超限 ⇒ 走降级路径（带 reason=deep_agent_budget_exceeded）
  B2 工具侧登记的违约（invoke 正常收尾）⇒ 仍必须走降级路径（安全网）
  B3 正常路径不受影响（不超预算 ⇒ 不产生降级记录）

⚠️ 为什么结构级断言用源码取证而不是行为断言:
  「有没有设 recursion_limit」「工具有没有包预算」这两件事，**跑一遍正常路径
  是看不出来的**（正常路径本来就不超限）⇒ 只能钉"这段代码里必须出现什么"。
  而"超限之后会不会如实降级"是行为性的 ⇒ 用替身 agent 驱动（下面 B1/B2）。
"""

from __future__ import annotations

import ast
import inspect
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessage
from langchain_core.tools import tool


@tool
def _fake_mcp_tool(query: str) -> str:
    """Look something up. (test stub)"""
    return query


def _msg(text: str) -> AIMessage:
    return AIMessage(content=text)


def _run_researcher(*, invoke_side_effect=None, invoke=None, tools=None, on_build=None):
    """跑一遍研究员员工的 deepagents 路径，返回 (答案, 降级记录, 捕获到的工具)。

    invoke_side_effect: 替身 agent.invoke 抛出的异常（测模型侧超限）
    invoke: 替身 agent.invoke 的自定义实现（测工具侧登记的违约）
    tools: 交给 deepagents 的 MCP 工具替身
    on_build: 回调，拿到 {"model":…, "mcp_tools":[…]}（用于在 invoke 里驱动被包过预算的工具）
    """
    from app.agents.deep_employee import DeepAgentEmployee

    emp = DeepAgentEmployee()
    captured: dict = {}

    def _fake_build(*, model, mcp_tools, system_prompt, name):
        captured["model"] = model
        captured["mcp_tools"] = list(mcp_tools)
        if on_build is not None:
            on_build(captured)
        fake = MagicMock()
        if invoke_side_effect is not None:
            fake.invoke.side_effect = invoke_side_effect
        elif invoke is not None:
            fake.invoke.side_effect = invoke
        else:
            fake.invoke.return_value = {"messages": [_msg("正常答案")]}
        return fake

    with (
        patch("app.agents.deep_employee.build_deep_agent", side_effect=_fake_build),
        patch(
            "app.agents.employees._mcp_tools_for_employee",
            return_value=[_fake_mcp_tool] if tools is None else tools,
        ),
        patch.object(DeepAgentEmployee, "_answer", return_value="退化后的单趟答案"),
    ):
        answer, degradations = emp._run_turn(
            emp_id="researcher",
            question="q",
            context_text="c",
            action_ctx=MagicMock(task_id="task-guard"),
        )
    return answer, degradations, captured


# ============================================================
# 结构级守卫（R1-R6）
# ============================================================


class TestEmployeeLoopStructure:
    """deepagents 路径的护栏必须**写在代码里** —— 跑正常路径看不出来。

    ⚠️ 为什么用 AST 而不是文本子串（2026-12-03 实测踩过）:
      第一版守卫用的是 `"recursion_limit" in inspect.getsource(...)` ⇒ **没咬住** ——
      因为方法里的**注释**本身写着 "recursion_limit" ⇒ 真正把那行代码删掉，守卫照样绿。
      同理 `"build_budgeted_tool" in src` 会被**import 行**满足（把用法删掉也照样绿）。
      ⇒ 结构级断言必须认**真正的键/调用**：dict 字面量的 key、ast.Call 的函数名。
    """

    @staticmethod
    def _source() -> str:
        from app.agents.deep_employee import DeepAgentEmployee

        return inspect.getsource(DeepAgentEmployee._run_deep_agent)

    @staticmethod
    def _ast() -> ast.AST:
        import textwrap

        from app.agents.deep_employee import DeepAgentEmployee

        return ast.parse(textwrap.dedent(inspect.getsource(DeepAgentEmployee._run_deep_agent)))

    @staticmethod
    def _called_names() -> set[str]:
        """方法里**被调用**的名字 + **except 捕获**的类型名。

        ⚠️ except 也要收：`except AgentBudgetExceeded as exc:` 不是 ast.Call ⇒
          只扫 Call 会漏掉"模型侧超限被单独捕获"这条不变量。
        """
        names: set[str] = set()
        for node in ast.walk(TestEmployeeLoopStructure._ast()):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    names.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    names.add(node.func.attr)
            elif isinstance(node, ast.ExceptHandler) and node.type is not None:
                if isinstance(node.type, ast.Name):
                    names.add(node.type.id)
        return names

    @staticmethod
    def _invoke_config_keys() -> set[str]:
        """deep_agent.invoke(..., config={...}) 里 config 字典的**真键**。"""
        keys: set[str] = set()
        for node in ast.walk(TestEmployeeLoopStructure._ast()):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr != "invoke":
                continue
            for kw in node.keywords:
                if kw.arg != "config":
                    continue
                for sub in ast.walk(kw.value):
                    if isinstance(sub, ast.Dict):
                        for k in sub.keys:
                            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                                keys.add(k.value)
        return keys

    @staticmethod
    def _attr_accesses() -> set[str]:
        out: set[str] = set()
        for node in ast.walk(TestEmployeeLoopStructure._ast()):
            if isinstance(node, ast.Attribute):
                out.add(node.attr)
        return out

    def test_r1_sets_its_own_recursion_limit(self):
        """R1: 必须自己设 recursion_limit —— deepagents 的默认是 9999。"""
        keys = self._invoke_config_keys()
        assert "recursion_limit" in keys, (
            "deepagents 路径没有显式 recursion_limit（config 里没有这个键）⇒ 落到 deepagents "
            f"默认 9999 ⇒ 工具不可达/模型打转时能跑到前端 180s 超时; 实际 config 键: {sorted(keys)}"
        )
        src = self._source()
        assert "MAX_TOOL_STEPS" in src, "步数上限必须与其他员工路径同一个来源(MAX_TOOL_STEPS)"

    def test_r2_tools_are_budget_wrapped(self):
        """R2: 工具也要包进预算 —— 只给模型加闸，工具挂死那一轮照样吊死。"""
        names = self._called_names()
        assert "build_budgeted_tool" in names, (
            "MCP 工具没包预算（代码里没有 build_budgeted_tool 的调用）⇒ 工具挂死不受单轮闸约束"
        )

    def test_r3_model_is_budget_wrapped(self):
        """R3: 模型要包进预算壳 —— 模型决策本身也会挂。"""
        names = self._called_names()
        assert "build_budgeted_model" in names, (
            "模型没包预算（代码里没有 build_budgeted_model 的调用）⇒ 模型侧挂死不受闸约束"
        )

    def test_r4_limits_live_in_config_only(self):
        """R4: 限额只在 config.py 一处；业务代码不许硬编码秒数。"""
        from app.config import settings

        assert hasattr(settings, "EMPLOYEE_AGENT_ROUND_TIMEOUT")
        assert hasattr(settings, "EMPLOYEE_AGENT_TOTAL_TIMEOUT")
        src = self._source()
        assert "settings.EMPLOYEE_AGENT_ROUND_TIMEOUT" in src
        assert "settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT" in src
        # 不许出现字面量秒数（限额散落 = 两处口径 = 迟早漂）
        for literal in ("= 20.0", "= 45.0", "20.0,", "45.0,"):
            assert literal not in src, f"限额被硬编码进业务代码: {literal}"

    def test_r5_total_budget_is_far_below_frontend_window(self):
        """R5: 总预算必须明显小于前端等待窗口(180s) —— 与诊断侧同一纪律。"""
        from app.config import settings

        assert settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT < 180, (
            "员工侧总预算必须小于前端等待窗口 180s，否则用户看到的是转圈到超时"
        )
        assert settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT <= settings.DIAGNOSTIC_TOTAL_TIMEOUT, (
            "员工侧是'用工具回答业务问题'，不该比'排障取证'的预算还宽"
        )
        assert settings.EMPLOYEE_AGENT_ROUND_TIMEOUT < settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT, (
            "单轮上限必须小于总预算，否则单轮闸形同虚设"
        )

    def test_r6_both_insurance_layers_present(self):
        """R6: 两层保险都在 —— 模型侧抛超限 + invoke 后查 budget.breach。"""
        names = self._called_names()
        attrs = self._attr_accesses()
        assert "AgentBudgetExceeded" in names, (
            "模型侧超限必须被单独捕获（不能混进笼统的 invoke 失败）"
        )
        assert "breach" in attrs, (
            "缺安全网：工具异常会被 ToolNode 吞掉（图在违约后仍可能正常收尾）"
            "⇒ 必须再查一次 budget.breach"
        )


# ============================================================
# 行为级守卫（B1-B3）
# ============================================================


class TestEmployeeLoopDegradation:
    """超预算必须**如实降级**：留降级记录，不许"看起来正常"的假成功。"""

    def test_b1_model_side_breach_degrades_honestly(self):
        """B1: 模型侧抛预算超限 ⇒ 答案 + 降级记录(reason=deep_agent_budget_exceeded)。"""
        from app.agents.diagnostic_budget import AgentBudgetExceeded

        exc = AgentBudgetExceeded("total", limit=45.0, detail="总预算用尽")
        answer, degradations, _ = _run_researcher(invoke_side_effect=exc)

        assert answer == "退化后的单趟答案"
        assert degradations, "预算超限必须留降级记录，否则'这轮被掐断'没人看得到"
        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"降级原因必须能区分'预算超限'与其它失败, 实际: {reasons}"
        )
        rec = next(d for d in degradations if d.get("reason") == "deep_agent_budget_exceeded")
        assert rec.get("fallback") == "single_pass"
        assert rec.get("stage") == "tool_loop"
        # ⚠️ 类名是**历史名**（diagnostic_budget.py 的模块名/类名早于员工侧复用，
        #   这里没改名 —— 改名会连带改诊断侧的降级记录文案，属于不必要的影响面）。
        assert rec.get("error") == "DiagnosticBudgetExceeded", (
            "降级记录要带上异常类型，排障时才知道是被哪道闸掐断的"
        )

    def test_b2_tool_side_breach_still_degrades(self, monkeypatch):
        """B2: 工具侧登记的违约（invoke 正常收尾）⇒ 仍必须走降级路径（安全网）。"""
        from app.config import settings

        captured: dict = {}

        def _invoke(*args, **kwargs):
            # 工具侧超预算：框架只"登记"违约并返回一条中止观察，图本身正常收尾
            captured["mcp_tools"][0].invoke({"query": "x"})
            return {"messages": [_msg("看起来正常的答案")]}

        # 只压这两个限额（不动 settings 其它字段 —— get_llm 还要读 LLM_PROVIDER 等）
        monkeypatch.setattr(settings, "EMPLOYEE_AGENT_TOTAL_TIMEOUT", 0.0)
        monkeypatch.setattr(settings, "EMPLOYEE_AGENT_ROUND_TIMEOUT", 0.0)

        answer, degradations, captured = _run_researcher(invoke=_invoke, on_build=captured.update)

        assert captured["mcp_tools"], "工具必须被传给 deepagents"
        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"工具侧登记的违约也必须如实降级（安全网），实际降级原因: {reasons}"
        )
        assert answer == "退化后的单趟答案", "超预算时不能把'看起来正常的答案'交出去"

    def test_b3_normal_path_is_untouched(self):
        """B3: 不超预算 ⇒ 答案照常、降级记录为空（没给正常路径加副作用）。"""
        answer, degradations, captured = _run_researcher()

        assert answer == "正常答案"
        assert degradations == [], "正常路径不该产生降级记录"
        assert captured["mcp_tools"], "工具必须仍然被传给 deepagents"
        assert captured["model"] is not None, "模型必须仍然被传给 deepagents"
