"""
================================================================
模块名: app/agents/deep_employee.py
作用: 基于 deepagents 的虚拟员工 —— Researcher(深度研究员)
级别: 数字员工重构 P1-deepagents (员工能力扩展)
对应 SPEC: deepagents 接入计划 §3.3 新增第六个员工
对应测试: tests/agents/test_deep_employee.py

设计思路:
  1. ⭐ 为什么把 deepagents 装进一个**员工**类, 而不是一个新分支?
     → 现有架构里"员工"已经是"岗位维度切分"的载体(BaseEmployeeAgent),
       "分支"是"图拓扑节点"。新增一类员工 vs 新增一个图分支, 前者改动更小:
       派单 / handoff / fusion_priority / output_key / 系统 prompt 模板全部
       复用; supervisor 不动一行。
     → 与现有 5 个员工同形: 都有 employee_id / output_key / 走 ActionBus /
       走 grounded_retrieve / 走 is_self_intro / 走 handoff_decider。
       唯一的差异点是 _run_turn 的实现 —— 它调 deepagents.create_deep_agent
       而不是手写 bind_tools + ToolMessage 回填。

  2. ⭐ 为什么**复用** BaseEmployeeAgent.__call__ 而不是重写?
     → __call__ 已经把 is_self_intro / grounded_retrieve / action_scope(
       action_ctx)/ handoff_decider 这些与 deepagents 完全无关的副作用层
       都包好了 —— 重写=丢掉这些, 还得自己写 permitted_doc_ids keyword-only
       / handoff 清空 / spec 渲染, 是它们相对风险高得多。
     → __call__ 唯一不动的地方是 _run_turn; _run_turn 在有 task_id 且
       有绑定 MCP 工具时调用 _run_tool_loop(裸 ReAct)。研究员员工要做的
       全部事就是: 在那个分支里用 deepagents.create_deep_agent 替掉裸
       ReAct, 让它拿到 LangChain 出品的"装好电池"的循环。

  3. ⭐ 不变量 D-1/D-2/D-3/D-4(白盒测试守住):
     - D-1: deepagents 自带的 ls / write_file / edit_file / delete /
       glob / grep **不暴露**给模型。方法: middleware=[FilesystemMiddleware
       (tools=['read_file'])] 显式覆盖默认 middleware。read_file 必现是
       FSMiddleware 硬要求, 不能传空 tools=[]。
     - D-2: deepagents 的 execute(sandbox shell) **永不出现**。方法: 不传
       任何 SandboxBackendProtocol 后端(默认 StateBackend 不实现), execute
       即便在源码声明了也不会注册。
     - D-3: 所有外部副作用经 ActionBus。方法: MCP 工具通过 mcp_tools_to_
       langchain 走 ActionBus(与现有 5 个员工**同源**); action_scope
       上下文由 BaseEmployeeAgent.__call__ 注入, deepagents.invoke 在
       该上下文内运行, ContextVar 自动传播到 MCP 工具调用栈。
     - D-4: deepagents 自带 HITL(interrupt_on) **关闭**。方法: 不传
       interrupt_on(默认 None), 与项目 supervisor 的 langgraph.types.
       interrupt() 单一 HITL 通道不冲突。

  4. ⭐ 为什么 _run_deep_agent 与 _run_tool_loop 是**并存**而不是互斥?
     → _run_tool_loop 是当 task_id 为空 / 无 MCP 工具时**自动旁路**到
       _answer(单趟 LLM)。deepagents 版本同_员工上: 没有 task_id 走
       _answer, 因为 deepagents 在纯对话路径上启动完整 LangGraph 编译
       是浪费 —— 而且 deepagents 的 GraphMessage 走 checkpointer, 没
       thread_id 走不了。两条路径在 _run_turn 同一闸门后分流。

LangChain/LangGraph 抽象映射:
  - deepagents.create_deep_agent 是 langgraph.StateGraph 的工厂,
    返回 CompiledStateGraph; 与项目 supervisor 的图同等形状;
  - FilesystemMiddleware 是 langchain.agents.middleware.AgentMiddleware
    子类, 与本项目 utils/resilience.py 的限流熔断不冲突;
  - 自带 general-purpose 子 agent 受同 middleware 约束(我们的
    FilesystemMiddleware(tools=['read_file']) 继承下去), 不会突然
    多出 execute / write_file。

运行方式:
  python -m app.agents.deep_employee
================================================================
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, cast

from langchain_core.messages import HumanMessage

from app.agents.employees import BaseEmployeeAgent

logger = logging.getLogger(__name__)


#: deepagents 复刻 deepagents 子 agent 的 fs 工具白名单 —— **只**放行
#: read_file, 其余被隐藏。值来自 _safe_fs_tools 集中, 单元测试通过它
#: 间接断言, 而不是写死字符串散落在各处。
_DEEPAGENT_FS_TOOLS: tuple[str, ...] = ("read_file",)


def _safe_fs_tools() -> list[str]:
    """返回 deepagents FilesystemMiddleware 的工具白名单(list 形态)。

    ⭐ 返回 list[str] 而非库的 Literal 全集标注: D-1 设计就是**只传子集**
      (read_file) —— 类型面不匹配是 deepagents 标注过窄, 调用点 cast (8-AI)。
    """
    return list(_DEEPAGENT_FS_TOOLS)


def build_deep_agent(
    *,
    model,
    mcp_tools: Sequence,
    system_prompt: str,
    name: str,
):
    """构造一个 deepagents CompiledStateGraph, 守住 D-1/D-2/D-4 不变量。

    公开 API: 让测试可以单独调, 不必走完整的员工 __call__ 路径。
    生产里 DeepAgentEmployee._run_deep_agent 走这里。

    Args:
        model: 任何 langchain BaseChatModel 实例(项目用 utils.llm.get_llm())。
        mcp_tools: 该员工绑定 MCP server 派生出的 LangChain StructuredTool
            列表; 这些工具**内部**经 ActionBus, deepagents 不会改变它们的
            副作用收敛点。
        system_prompt: 系统提示词; 与 BaseEmployeeAgent.system_prompt 同源
            (经 employee_prompt.build_system_prompt 渲染), 不会让 deepagents
            路径与单趟路径在身份/边界/转交描述上各写一份。
        name: deepagents 图的名字(用于日志与 checkpointer 区分)。

    Returns:
        langgraph CompiledStateGraph, 调用 .invoke({...}, config) 进入循环。
    """
    # 导入集中: deepagents 是可选依赖(测试环境可能没装), 延迟到第一次
    # 实际调用再触发 ImportError, 不让 import deep_employee 就炸整个后端。
    from deepagents import create_deep_agent
    from deepagents.middleware.filesystem import FilesystemMiddleware

    # ⭐ D-1 守卫: 显式覆盖默认 middleware, 仅放行 in-memory read_file。
    #   不能传 tools=[] —— FilesystemMiddleware.__init__ 校验 read_file
    #   必须出现在白名单里, 否则 ValueError("read_file must be included...")。
    # ⭐ cast: 见 _safe_fs_tools docstring —— Literal 全集标注 vs 运行时子集是设计
    fs_middleware = FilesystemMiddleware(tools=cast("list[Any]", _safe_fs_tools()))

    # ⭐ D-4 守卫: 不传 interrupt_on(默认 None), 不注册 HumanInTheLoopMiddleware。
    # ⭐ D-2 守卫: 不传任何 SandboxBackendProtocol 后端(默认 StateBackend 不实现),
    #   execute 工具不会出现在 tools_by_name 里。
    return create_deep_agent(
        model=model,
        tools=list(mcp_tools),
        system_prompt=system_prompt,
        middleware=[fs_middleware],
        name=name,
    )


class DeepAgentEmployee(BaseEmployeeAgent):
    """深度研究员 —— 由 deepagents.create_deep_agent 提供长程编排能力。

    与现有 5 个员工的差异仅在 _run_turn 的实现: 有 task_id 且绑定了 MCP
    工具时, 走 deepagents 工厂(本研究员的边界 case); 其余场景走 _answer
    单趟作答 —— 与其他员工一致。
    """

    employee_id = "researcher"
    output_key = "knowledge"  # 复用 fusion key; 改派不影响"知识类"答案归并
    name = "researcher_employee"
    description = "深度研究员: 长程多步任务 / 子任务委派 / 上下文管理"

    # 与现有员工一致(employees.py:359)。deepagents 自身有更细的循环控制
    # (configurable recursion_limit), 我们的 MAX_TOOL_STEPS 只控制外层
    # _run_turn 重试, 不会触发。
    MAX_TOOL_STEPS = 8

    def _run_turn(self, emp_id: str, question: str, context_text: str, action_ctx) -> tuple[str, list[dict]]:
        """与 BaseEmployeeAgent 同形, 仅把工具循环路径换成 deepagents。

        旁路条件保持不变:
          - 没有 task_id: action_scope 没有 task 归属, deepagents 的
            checkpointer 也需要 thread_id(task_id), 直接走 _answer;
          - 没有绑定 MCP 工具: 启动 deepagents 没有外部能力收益, 退化成
            单趟 _answer, 省一次 LangGraph 编译。

        其余场景(deepagents 真有用武之地)走 _run_deep_agent。

        ⭐ _mcp_tools_for_employee 在函数内 import: deep_employee 与 employees
          形成循环引用(employees 的 _EMPLOYEE_INSTANCES 反向 import 本模块),
          模块顶层拉 BaseEmployeeAgent/_mcp_tools 会立刻撞到半初始化的包对象,
          触发 ImportError。同样的处理见 employees.py:450 的 lazy import。

        ⭐ 2026-10-23(批次 7-L · P7): 返回值是 **(答案, 降级记录)** ——
          与 BaseEmployeeAgent._run_turn **同一个契约**。
          ⚠️ 这是**重写**父类方法, 契约必须一起改: 父类节点里是
            `answer, degradations = self._run_turn(...)` ⇒ 重写者还返回 str
            的话, 研究员员工一进节点就 TypeError(解包 str)。
          ⇒ 所以"重写者必须与父类同契约"本身也要有守卫(见
            tests/agents/test_tool_loop_degradation_visibility_guard.py
            的 AST 签名契约守卫)。
        """
        from app.agents.employees import _mcp_tools_for_employee

        tools = _mcp_tools_for_employee(emp_id)
        if not tools or not action_ctx.task_id:
            return self._answer(question, context_text), []
        return self._run_deep_agent(emp_id, question, context_text, tools, action_ctx)

    def _degraded_answer(
        self,
        question: str,
        context_text: str,
        exc: Exception,
        budget,
    ) -> str:
        """超预算后的单趟答案 —— **前置**一段"工具调用未完成"的说明。

        ⭐⭐ 为什么提示必须进**答案正文**（QA 评审 C1）:
          降级后的答案来自单趟作答（没有工具调用的证据），而员工 prompt
          里写着"需要执行操作时**必须调用工具**" ⇒ 两段话放在一起时，
          用户看到的答案**与正常作答无异** ⇒ "如实降级"只存在于
          trace 抽屉里的结构化记录里，**用户看不见**。
          ⇒ 提示前置在答案里，说清"这是单趟作答、工具调用没跑完"。

        ⚠️ 话术归 employee_prompt 的**纯函数层**（唯一副本，可逐字断言）——
          与 render_no_result / render_self_intro 同款纪律。
        """
        from app.agents.employee_prompt import render_budget_degraded_notice

        answer = self._answer(question, context_text)
        try:
            notice = render_budget_degraded_notice(
                self.spec,
                kind=getattr(exc, "kind", ""),
                rounds_started=getattr(budget, "rounds_started", 0),
                max_rounds=getattr(budget, "max_rounds", 0),
                round_limit=getattr(budget, "round_limit", 0.0),
                total_limit=getattr(budget, "total_limit", 0.0),
            )
        except Exception as render_exc:  # noqa: BLE001 - 提示不许把答案路径带崩
            # ⚠️ 提示是"锦上添花的诚实", 不是答案本身 ⇒ 渲染失败就退回
            #   纯单趟答案（照常交回答案 + 降级记录），绝不让提示把整轮带崩。
            logger.warning(
                "[%s] 降级提示渲染失败, 退回纯单趟答案: %s",
                self.employee_id,
                render_exc,
            )
            return answer
        if not answer:
            return notice
        return f"{notice}\n\n---\n\n{answer}"

    def _run_deep_agent(
        self,
        emp_id: str,
        question: str,
        context_text: str,
        tools: list,
        action_ctx,
    ) -> tuple[str, list[dict]]:
        """用 deepagents 编排一轮员工工作。

        action_scope(action_ctx) 已由 __call__ 注入(employees.py:446), 我们
        在其内部 invoke → ContextVar 自动传播到 MCP 工具调用栈; 不必再
        包一层 action_scope, 否则会产生空 step_index 的副作用行。

        ⭐ 2026-10-23(批次 7-L · P7): 返回 (答案, 降级记录) —— 四条
          "退化为单趟作答"的路径此前**只有一行 warning** ⇒ 这一轮**一个工具
          都没调**, 而用户的答案看起来完全正常 ⇒ 无人观测得到。
          ⇒ 四条路径各记一条 reason(不同的现象必须能区分)。
          (2026-12-03 新增第五条: 预算超限 —— 它有**两条**路径:
           模型侧抛异常 / 工具侧登记 + 图正常收尾 ⇒ 同一条 reason。)
        """
        # ⚠️ 惰性 import: deep_employee 与 employees 互相依赖(见 _run_turn 的说明)
        #   ⇒ 模块顶层 import 会撞上半初始化的包对象。
        from app.agents.diagnostic_budget import (
            AgentBudget,
            AgentBudgetExceeded,
            build_budgeted_model,
            build_budgeted_tool,
            log_budget_exceeded,
        )
        from app.agents.employee_prompt import bound_systems_for, build_system_prompt
        from app.agents.employees import tool_loop_degradation
        from app.config import settings
        from app.utils.llm import get_llm

        # 与 BaseEmployeeAgent._run_tool_loop 用**同一个**生成器, 只是
        # tool_names 包含 deepagents 自带的 read_file —— 身份/能力/边界
        # 三段与单趟作答逐字一致, 不会让两条路径的岗位身份各自漂移。
        system = build_system_prompt(
            self.spec,
            tool_names=[t.name for t in tools] + _safe_fs_tools(),
            bound_systems=bound_systems_for(emp_id),
        )

        try:
            llm = get_llm()
        except Exception as exc:  # noqa: BLE001 - LLM 取不到时退化
            logger.warning(
                "[%s] deepagents 路径 get_llm() 失败, 退化为单趟作答: %s",
                emp_id,
                exc,
            )
            return self._answer(question, context_text), [
                tool_loop_degradation(exc, "llm_unavailable")
            ]

        # ⭐⭐ 墙钟预算 + 步数上限（2026-12-03）：这是 deepagents 路径**唯一**的护栏。
        #   此前这条路径既没有预算、也没有 recursion_limit ⇒ 落到 deepagents 的
        #   **默认 recursion_limit=9999**（deepagents/graph.py:1004）
        #   ⇒ 一个「MCP 工具不可达 / 模型反复打转」的任务能一直跑到前端 180s 超时
        #   （与 2026-11-23 诊断侧「取证循环永不返回 ⇒ 前端 180 秒空等」同一种病，
        #     只是换了工位 —— 而普通员工路径有 MAX_TOOL_STEPS=8 的步数上限，
        #     只有 deepagents 这条没有）。
        #   复用诊断侧那套闸门（diagnostic_budget.py 的共用内核）⇒ 只有一套口径。
        budget = AgentBudget(
            max_rounds=self.MAX_TOOL_STEPS,
            round_limit=settings.EMPLOYEE_AGENT_ROUND_TIMEOUT,
            total_limit=settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT,
        )

        try:
            deep_agent = build_deep_agent(
                # ⚠️ 传**裸模型**: 预算壳自带计量（它继承计量壳），
                #   再套一层计量壳会记两次 llm span（计量壳内部就会调 chat_invoke）。
                #   套计量壳的用意（2026-10-21）: deepagents 内部的模型调用同样
                #   不经过 chat_invoke → 没有 llm span、没有熔断保护；
                #   MeteredChatModel 是 BaseChatModel 子类, deepagents 的
                #   isinstance 判定不会把它当成"模型名字符串"。
                model=build_budgeted_model(llm, budget, node=self.name),
                # 工具逐个包进预算: 单轮 = 模型决策 + 工具执行 ⇒ 只给模型加闸的话,
                # 工具挂死那一轮照样吊死（这正是"单轮耗时上限"要防的东西）。
                # ⚠️ deepagents 自带的文件工具（read_file 等）不在我们手里 ⇒ 不包;
                #   那是本地读文件, 不会像 MCP 那样挂死。
                mcp_tools=[build_budgeted_tool(t, budget) for t in tools],
                system_prompt=system,
                name=f"deepagent_{emp_id}",
            )
        except Exception as exc:  # noqa: BLE001 - 工厂失败退化
            logger.warning(
                "[%s] deepagents 工厂失败, 退化为单趟作答: %s",
                emp_id,
                exc,
            )
            return self._answer(question, context_text), [
                tool_loop_degradation(exc, "deep_agent_factory_failed")
            ]

        # ⭐ 把检索材料一并塞给模型(与 BaseEmployeeAgent._run_tool_loop 同款):
        #   HumanMessage 的 content 把上下文拼到问题后, 让模型有依据作答。
        #   deepagents 的 messages reducer 会保留这条 HumanMessage, 后续
        #   ToolMessage / AIMessage 按 reducer 顺序追加。
        user_content = f"任务: {question}\n\n检索到的资料:\n{context_text or '(无)'}"
        # 预算起点 = **真正开始跑**的时刻（与诊断侧同一口径：构造与调用之间可能隔着
        # 排队/上游耗时，把那段算进预算会让预算天然缩水）。
        budget.start()
        try:
            result = deep_agent.invoke(
                {"messages": [HumanMessage(content=user_content)]},
                config={
                    "configurable": {"thread_id": action_ctx.task_id},
                    # ⭐ 显式步数上限: 不用 deepagents 的默认 9999。
                    #   每轮 = 模型一步 + 工具一步 ⇒ +3 给首尾余量（与诊断侧同一算法）。
                    #   8 轮 = 与其他员工路径（MAX_TOOL_STEPS=8）同一上限:
                    #   超出部分由预算**如实降级**交回, 而不是无限跑把前端拖到超时。
                    "recursion_limit": self.MAX_TOOL_STEPS * 2 + 3,
                },
            )
        except AgentBudgetExceeded as exc:
            # ⭐ 预算超限 ⇒ 如实降级（不是"看起来正常"的答案）。
            #   理由要能从降级记录里看出来（员工 prompt 只被要求"用降级记录"），
            #   否则用户与运维都看不出这一轮是被掐断的。
            logger.warning(
                "[%s] deepagents 预算超限, 退化为单趟作答: kind=%s limit=%s",
                emp_id,
                exc.kind,
                exc.limit,
            )
            log_budget_exceeded(logger, exc)
            return self._degraded_answer(question, context_text, exc, budget), [
                tool_loop_degradation(exc, "deep_agent_budget_exceeded")
            ]
        except Exception as exc:  # noqa: BLE001 - invoke 失败退化
            logger.warning(
                "[%s] deepagents.invoke 失败, 退化为单趟作答: %s",
                emp_id,
                exc,
            )
            return self._answer(question, context_text), [
                tool_loop_degradation(exc, "deep_agent_invoke_failed")
            ]

        # ⚠️ 安全网: 工具侧登记的超限（工具异常会被 ToolNode 吞掉, 那里只能"登记"）
        #   —— 万一图在违约之后**正常收尾**了, 这里也必须把降级记录交出去,
        #   而不是当成一次成功的员工作答（与诊断侧同一道保险）。
        if budget.breach is not None:
            _exc = budget.breach
            logger.warning(
                "[%s] deepagents 预算超限（工具侧登记）, 退化为单趟作答: kind=%s limit=%s",
                emp_id,
                _exc.kind,
                _exc.limit,
            )
            log_budget_exceeded(logger, _exc)
            return self._degraded_answer(question, context_text, _exc, budget), [
                tool_loop_degradation(_exc, "deep_agent_budget_exceeded")
            ]

        # 提取最后一条 AI 文本(与 L4.08 demo 同款)
        msgs = result.get("messages") or []
        if not msgs:
            logger.warning("[%s] deepagents 没返回 messages", emp_id)
            return "", []
        last = msgs[-1]
        text = str(getattr(last, "content", "") or "").strip()
        if not text:
            logger.warning("[%s] deepagents 最后一条消息 content 为空", emp_id)
            return "", []
        return text, []


# ============================================================
# 上岗登记(与 employees.py:_EMPLOYEE_INSTANCES 同源机制)
# ============================================================
#
# ⭐ DeepAgentEmployee 实例**不在** employees.py 的 _EMPLOYEE_INSTANCES
#   里硬编码 —— 那是 5 个固定员工的"上岗表"。新增员工有两个选择:
#     a) 在 _EMPLOYEE_INSTANCES 里追加一行(简单但侵入);
#     b) 让 DeepAgentEmployee 自己注册(更解耦, 但要避免与现有表冲突)。
#   当前选 (a): DeepAgentEmployee 与现有 5 个员工**同质**, 让 supervisor
#   与 employee_instance(employee_id) 不用多写一条分支。
#   改动落在 employees.py:611-617 的 _EMPLOYEE_INSTANCES,
#   见该处的注释。


__all__ = [
    "DeepAgentEmployee",
    "build_deep_agent",
    "_safe_fs_tools",
    "_DEEPAGENT_FS_TOOLS",
]


if __name__ == "__main__":  # pragma: no cover - 手工自检
    # 模拟 employees.py 的自检风格
    print(
        f"DeepAgentEmployee: employee_id={DeepAgentEmployee.employee_id} "
        f"output_key={DeepAgentEmployee.output_key} "
        f"MAX_TOOL_STEPS={DeepAgentEmployee.MAX_TOOL_STEPS}"
    )
    # 不跑 _run_turn 因为它要真 LLM; build_deep_agent 单独可以跑
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    def _echo() -> str:
        return "echo"

    try:
        agent = build_deep_agent(
            model=FakeListChatModel(responses=["ok"]),
            mcp_tools=[],
            system_prompt="你是一个测试。",
            name="self_check",
        )
        # 取工具白名单(与 L4.08 demo 同款)
        tools_node = agent.get_graph().nodes.get("tools")
        exposed = []
        if tools_node is not None:
            inner = getattr(tools_node, "data", tools_node)
            exposed = list((getattr(inner, "tools_by_name", None) or {}).keys())
        print(f"deepagent self_check: 可见工具 {exposed}")
        forbidden = {"write_file", "edit_file", "delete", "execute"}
        leaked = forbidden & set(exposed)
        if leaked:
            print(f"FAIL: 暴露禁工具 {leaked}")
            raise SystemExit(1)
        print("OK: D-1 / D-2 不变量在 DeepAgentEmployee 构造路径上成立")
    except Exception as exc:
        print(f"self_check 失败(可能 deepagents 未装): {exc}")
