"""
================================================================
模块名: app/agents/employees.py
作用: 虚拟员工的图节点 —— 派单 / 干活(含工具循环) / 转交
级别: 数字员工重构 P0-C2b + P1 补全(工具循环 / 转交策略)
对应 SPEC: 重构计划 §2.4 多员工与 handoff / specs/task-action-spec.md
对应测试: tests/graph/test_employee_nodes.py + test_employee_tools.py
          + test_employee_handoff_strategy.py

设计思路:
  1. 为什么**新增**节点而不改造现有 4 个 subagent?
     → 现有 knowledge/business/troubleshooting/claim 是**意图**维度切分的
       (问什么类型的问题), 而员工是**岗位**维度切分的 (谁来干活)。两个维度
       正交, 强行合并会让"员工"变成"意图的别名", 也就回不到 Q9 要求的
       "独立 Agent 节点、差异在代码里可见"——现为 7 个岗位(初版 5)。
       新增分支也保证既有 48 条 Q&A 黄金集走的路径**一字不变**。

  2. 为什么 handoff 是一个**独立节点**而不是员工内的循环?
     → 转交必须留下可审计的一跳(task_events 里一条 + 交接摘要)。若做成
       员工内部 while 循环, 中间过程就淹没在一个节点里, 出问题时要靠日志
       复盘 —— 而"这个任务被谁接手过"是 handoff 存在的全部意义。

  3. 为什么转交后要**清空** requested_employee?
     → 否则 handoff 节点返回后, 下一个员工的 __call__ 若沿用旧的
       requested_employee, 条件边会再次判成"要转交", 于是两个员工无限对跳。
       清空是让"转交"成为**一次性事件**而不是一个粘在 state 上的标志。

  4. ⭐ 为什么 handoff_decider 是**可注入**的?
     → 转交时机是一个**策略**问题(该不该转), 而转交机制是**机制**问题
       (怎么转、限几次、留不留痕)。机制先交付; 策略做成可注入 callable
       (llm_handoff_decider, 由 EMPLOYEE_HANDOFF_STRATEGY=llm 启用), 让
       机制能被独立测试, 策略失败时缺省不转交(安全侧)。

  5. ⭐ 为什么员工内是一个**有上限的工具循环**而不是单趟 LLM?
     → 员工的能力 = extensions 里绑定给他的 MCP server(config.employee_id,
       计划 §3, 拓展管理里可改); 只检索作答的话这些能力就是纸面声明。
       循环复刻 LangGraph tools_condition 的语义: LLM 要工具就执行(经
       ActionBus —— 幂等/风险闸/审计全在), 不要工具就收尾。上限
       MAX_TOOL_STEPS 防死循环烧 token; **超限不再抛错**(2026-12-03 改),
       而是如实降级 —— 交单趟作答 + 降级记录 + 正文说明(用户看得见),
       而不是让上层把任务判 FAILED、用户只见到「服务暂时不可用」。
       每步独立 step_index 进幂等键: 同一工具
       同一参数在不同步骤是两个动作, 在同一步重试才是同一个动作。

  6. ⭐⭐ 为什么这条路径的墙钟预算**不在动作中间掐断**?
     → 员工的工具是**写工具**(HR 事务系统/工作区文档/工作区 Shell 都是
       WRITE / DESTRUCTIVE 档)。放弃一个在途的写调用 ≠ 取消它: MCP 那边
       已经收到请求、照样把动作做完; 而模型下一步会换 step_index 重试 ⇒
       幂等键不同 ⇒ **真执行** ⇒ 重复工单/重复提交。
       ⇒ 预算只做**动作之间**的安全边界检查(见 _run_tool_loop 的注释)。
       研究员路径(deepagents)可以把工具一起包进预算, 因为它今天没绑任何
       MCP server ⇒ 那个风险在它身上不存在 ⇒ 两把尺子不是双标, 是各自的风险。

LangChain/LangGraph 抽象映射:
  - 节点签名 (state) -> dict, 与 BaseAgent 一致
  - 员工答案写 agent_outputs[output_key], 由 fusion_priority 选中
  - 工具循环 = 节点内的 ReAct(bind_tools + ToolMessage 回填), 与
    LangGraph 预置 create_react_agent 同构, 但闸门审计由 ActionBus 承担

运行方式:
  python -m app.agents.employees
================================================================
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from app.agents.answer_prompt import context_block, context_section
from app.agents.base import BaseAgent
from app.agents.retrieval_args import retrieve_for_answer
from app.agents.retrieval_truth import append_unreliable_notice
from app.domain.employees import load_employees
from app.graph.state import append_degradation
from app.retrieval.graph_rag import grounded_retrieve
from app.tasks import repo
from app.tasks.handoff import plan_handoff

logger = logging.getLogger(__name__)

#: 转交决策器: 接收 state, 返回要转交给的 employee_id 或 ""(不转交)。
#: 默认**不转交** —— 机制先到位, 策略见 llm_handoff_decider。见设计思路 4。
HandoffDecider = Callable[[dict], str]


def _no_handoff(_state: dict) -> str:
    return ""


# ============================================================
# 工具循环的降级记录（2026-10-23, 批次 7-J · 审计 P7）
# ============================================================


def tool_loop_degradation(exc: Exception, reason: str = "bind_tools_failed") -> dict:
    """工具循环降级记录 —— **纯函数**, 便于逐字断言(守卫直接引用它)。

    ⭐ 为什么必须有一条**结构化**记录, 而不是只打一行 warning:
      工具循环降级(bind_tools 失败 → 退化为单趟作答)的症状是
      "**用户的答案看起来完全正常**" —— 员工照常检索、照常作答, 只是这一轮
      **一个工具都没调**。而员工 prompt 里恰好写着"必须调用工具, 不要只口头
      描述已经做了" ⇒ 用户拿到的答案可能是在描述一件**从未发生**的事。
      ⇒ 只留日志 ⇒ 没人观测得到; 只留 state ⇒ "可计算"但"看不见"(7-I 的教训)。

    ⭐ 为什么不另开一个 ``tool_loop_degraded`` 布尔字段:
      降级侧车 ``degradations`` 已经是本项目**唯一**的降级通道(safety/fusion/
      supervisor 都在用它), 再开一个布尔字段就是同一件事的**第二个真相源**
      —— 两者迟早不同步, 而"状态字段不许撒谎"(AGENTS.md §27)说的正是这个。

    ⭐ 为什么要留 ``reason`` 参数: 研究员员工(deep_employee)的工具循环有
      **五条**不同的退化路径(bind_tools 失败 / LLM 取不到 / deepagents 工厂失败
      / invoke 失败 / **预算超限**), 它们是**不同的现象** ⇒ 必须能区分,
      否则排查者只能靠猜。

    :param exc: 触发降级的异常(只记类型, 不记消息 —— 消息可能带内部细节)
    :param reason: 降级原因(默认 bind_tools 失败)
    """
    return {
        "stage": "tool_loop",
        "reason": reason,
        "fallback": "single_pass",
        "error": type(exc).__name__,
    }


# ============================================================
# 工具装配(extensions 里绑定给员工的 MCP server → 经 ActionBus 的工具)
# ============================================================


def _mcp_tools_for_employee(employee_id: str) -> list:
    """装配员工的能力: extensions 里 **config.employee_id 绑定给该员工** 的
    启用 MCP server。装配结果**必然经 ActionBus**(mcp_tools_to_langchain
    产出), 幂等/风险闸/审计自动生效。

    ⚠️ 绑定的唯一真相在 extensions.config 的 employee_id 字段(计划 §3),
      在拓展管理里可改 —— 改绑定/启停 = 直接改员工能力; 员工 profile
      不再声明 mcp_servers(两处各说各话必然漂移)。
    - 员工名下没有启用的 server → 空列表 = 单趟"检索+作答"(缺省行为)
    - 单个 server 工具发现失败 → 跳过 + logger.warning(§14: 降级必须吭声)
    - 装配整体失败 → 空列表 + warning: 宁可这轮不执行动作, 不可崩掉节点
    """
    try:
        from app.api.extensions import list_enabled
        from app.retrieval.mcp_client import mcp_tools_to_langchain

        tools: list = []
        for ext in list_enabled():
            if getattr(ext, "type", "") != "mcp":
                continue
            cfg = ext.config if isinstance(ext.config, dict) else {}
            if (cfg.get("employee_id") or "").strip() != employee_id:
                continue
            built = mcp_tools_to_langchain(cfg, server_label=ext.id)
            if built:
                tools.extend(built)
            else:
                logger.warning("[employees] 扩展源 %s 工具发现为空 (server 不可达或无工具)", ext.id)
        return tools
    except Exception as exc:  # noqa: BLE001 - 工具装配失败不崩节点
        logger.warning(
            "[employees] 员工 %s 工具装配失败, 本轮退化为单趟作答: %s: %s",
            employee_id,
            type(exc).__name__,
            exc,
        )
        return []


# ============================================================
# 转交时机策略(opt-in)
# ============================================================


def llm_handoff_decider(state: dict) -> str:
    """基于 LLM 的转交时机判定。由设置 EMPLOYEE_HANDOFF_STRATEGY=llm 启用,
    否则恒不转交(机制缺省, 见 _resolve_decider)。

    判定问题: "这个任务是否属于当前员工? 不属于则从 handoff_targets 挑一个"。
    ⚠️ LLM 的输出**不可信**: 只接受白名单(handoff_targets)里的 id, 其余一律
      视为不转交 —— 让模型"发明"一个不存在的员工会让转交节点回落兜底,
      而转给不在允许名单里的人是越权。
    判定失败/超时/输出不可解析 → 不转交(安全侧: 转错人比不转更糟)。
    代价: 启用时每轮员工作答多一次 LLM 调用。
    """
    from app.config import settings as _settings

    if (_settings.EMPLOYEE_HANDOFF_STRATEGY or "off").strip().lower() != "llm":
        return ""
    current = state.get("current_employee") or ""
    registry = load_employees()
    spec = registry.get(current)
    targets = [t for t in (spec.handoff_targets if spec else []) or [] if t in registry]
    if not targets:
        return ""

    question = ""
    for msg in reversed(state.get("messages") or []):
        content = getattr(msg, "content", None)
        if content:
            question = str(content)
            break
    roster = "; ".join(f"{eid}({registry[eid].title})" for eid in targets)
    prompt = (
        "你在企业数字员工系统里负责判断任务该由哪个岗位受理。\n"
        f"当前受理员工: {current}\n"
        f"任务内容: {question}\n"
        f"可转交的岗位: {roster}\n\n"
        "如果任务**不属于**当前员工的职责, 从可转交岗位里选出最合适的一个, "
        "只输出它的 id(例如 finance)。如果属于当前员工职责或无法判断, 只输出空。\n"
        "不要输出任何解释。"
    )
    from app.utils.llm import chat_invoke, get_llm

    try:
        resp = chat_invoke(get_llm(), prompt, node="handoff_decider")
        text = str(getattr(resp, "content", resp) or "").strip()
    except Exception as exc:  # noqa: BLE001 - 判定失败不转交
        logger.warning("[handoff] 转交判定 LLM 失败, 本轮不转交: %s", exc)
        return ""
    if text in targets:
        return text
    for eid in targets:  # 宽松兜底: 输出里带了白名单 id 也认, 但绝不越白名单
        if eid in text:
            return eid
    return ""


def _resolve_decider() -> HandoffDecider:
    """机制缺省 = 不转交; 显式启用策略时换 LLM 决策器。
    显式注入(self.handoff_decider 被替换)优先级最高 —— 测试与定制不受配置影响。"""
    from app.config import settings as _settings

    if (_settings.EMPLOYEE_HANDOFF_STRATEGY or "off").strip().lower() == "llm":
        return llm_handoff_decider
    return _no_handoff


# ============================================================
# 派单
# ============================================================


class EmployeeDispatchAgent(BaseAgent):
    """按任务声明的 employee_id 选出受理员工。

    选不中就落到 it_support —— 它是注册表里默认存在的那个, 保证派单节点
    **永不返回空**: 派不出员工意味着任务无人受理, 而那在界面上表现为
    "什么都没发生", 极难排查。
    """

    name = "employee_dispatch"
    description = "把任务派给对应岗位的虚拟员工"
    output_key = ""

    DEFAULT_EMPLOYEE = "it_support"

    def __call__(self, state) -> dict:
        # ⭐ 受理人来源有**两个**, 不是两个"兜底"而是两种**入口**:
        #   requested_employee = 转交链上的中转请求(瞬时态)
        #   current_employee   = 用户正对着哪位员工说话(员工工作台入口带过来)
        # 谁先到用谁; 都没有才去任务表按 task_id 查。顺序不能反:
        # 交接进来的中转请求应当压过"用户原先点开的是谁"。
        requested = (state.get("requested_employee") or "").strip()
        employee_id = requested
        reason = "沿用 state 里已指定的员工"

        if not employee_id:
            employee_id = (state.get("current_employee") or "").strip()
            if employee_id:
                reason = "按会话指定的受理员工"

        if not employee_id:
            task_id = state.get("task_id") or ""
            task = repo.get_task(task_id) if task_id else None
            employee_id = (task or {}).get("employee_id") or ""
            reason = "按任务声明的 employee_id 派单"

        registry = load_employees()
        if employee_id not in registry:
            if employee_id:
                logger.warning(
                    "[employee_dispatch] 任务声明的员工 %r 不在注册表, 回落到 %s",
                    employee_id,
                    self.DEFAULT_EMPLOYEE,
                )
            employee_id = self.DEFAULT_EMPLOYEE
            reason = f"未指定或未注册, 回落默认员工 {employee_id}"

        self.log(f"派单 → {employee_id} ({reason})")
        # ⭐ 派单也要**留痕** (2026-10-23, 批次 7-I · D-4):
        #   员工分支此前**一条派单记录都没有** —— 于是 trace 里看不出
        #   "这个任务为什么落到这个岗位", 上游 intent/entities 也一并被丢弃
        #   (D-4: "上游已产出的结构化证据被丢弃")。
        #   ⚠️ 类型用 "employee_dispatch" 而不是 "dispatch":
        #     dispatch_log.used_agents() 只认 "dispatch"/"produce" ——
        #     混进去会污染 supervisor 第二跳"已派过谁"的过滤口径, 改变路由。
        #     (base.py 的 with_producer 也是同一个理由才用 "produce"。)
        from app.graph.dispatch_log import append_dispatch, current_hop

        return {
            "current_employee": employee_id,
            "requested_employee": "",
            "handoff_hops": 0,
            "dispatch_log": append_dispatch(state, {
                "hop": current_hop(state),
                "type": "employee_dispatch",
                "decision": employee_id,
                "source": "employee_dispatch",
                "reason": reason,
            }),
        }


# ============================================================
# 转交
# ============================================================


class HandoffAgent(BaseAgent):
    """转交决策的**执行**节点: 跑 plan_handoff 并落审计。

    判定逻辑全在 tasks/handoff.py(纯函数), 本节点只负责把决策落到
    state 与 task_events 上 —— 机制与策略分开, 判定逻辑可被独立穷举测试。
    """

    name = "handoff"
    description = "把任务转交给另一个虚拟员工"
    output_key = ""

    def __call__(self, state) -> dict:
        task_id = state.get("task_id") or ""
        current = state.get("current_employee") or ""
        requested = state.get("requested_employee") or ""
        hops = int(state.get("handoff_hops") or 0)

        decision = plan_handoff(
            load_employees(),
            current_employee=current,
            requested_employee=requested,
            hops=hops,
            task_id=task_id,
        )

        if not decision.allowed:
            # 拒绝时**原样回写** current_employee / handoff_hops, 只清空请求 ——
            # 让流程继续往下走, 而不是卡在一个永远转不出去的状态。
            # ⚠️ 必须**显式回写**这两个字段而不是"不动": LangGraph 只把节点
            #   返回的 dict 与原 state 做合并, 没返回的键保持原值, 所以省掉它们
            #   在图里是对的; 但在**直接调用**本节点的测试/脚本里, 拿到的就只有
            #   返回的键, 于是"没抛异常"会被误读成"字段变了"。两处都要成立,
            #   显式回写才不依赖调用方式。
            self.log(f"转交被拒: {decision.reason}")
            return {
                "current_employee": current,
                "handoff_hops": hops,
                "requested_employee": "",
                "handoff_rejected_reason": decision.reason,
            }

        self.log(decision.reason)
        if task_id and decision.record:
            # ⚠️ task_events 的 from/to 是**状态机**的取值空间, 不是自由文本。
            #   曾把 to_status 写成 "HANDOFF" —— 那不是 TaskStatus 枚举值,
            #   事件流里混入非法状态名, 按状态聚合审计时它既不是起点也不是终点。
            #   转交不改变任务状态, 所以两侧记当前状态, 转交信息放 actor + reason。
            task_status = state.get("status") or "EXECUTING"
            repo.record_event(
                task_id,
                from_status=task_status,
                to_status=task_status,
                actor=f"employee:{current}",
                reason=f"转交 {current} → {decision.to_employee}: {decision.record['reason']}",
            )
        return {
            "current_employee": decision.to_employee,
            "requested_employee": "",  # 清空: 转交是一次性事件, 见设计思路 3
            "handoff_hops": decision.new_hops,
            "handoff_rejected_reason": "",
        }


# ============================================================
# 员工
# ============================================================


class BaseEmployeeAgent(BaseAgent):
    """一个岗位的虚拟员工: 检索 → (需要时)工具循环 → 作答 → (可选)请求转交。"""

    employee_id = ""
    #: 写进 agent_outputs 的键, 必须登记进 profile.fusion_priority
    output_key = ""

    @property
    def spec(self):
        """该员工在注册表里的薄声明 —— 身份的**唯一真相源**。

        查不到就抛, **不**返回 None: 返回 None 只会把错误推迟到某个下游
        读 `.display_name` 的地方, 症状是 AttributeError 而不是"这个员工
        没注册"。上岗表与注册表不一致是加载期问题, 就该响亮地炸。
        """
        spec = load_employees().get(self.employee_id)
        if spec is None:
            raise RuntimeError(
                f"员工 {self.employee_id!r} 不在注册表里 —— "
                "上岗表与 domain/employees.py 注册表不一致"
            )
        return spec

    @property
    def system_prompt(self) -> str:
        """身份由 EmployeeSpec 组合生成, 不是这里硬编码的一段话。

        ⭐ 曾经的写法是每个员工类各写一个 `system_prompt = "..."` 字符串。
          那是**第二份真相源**, 写完就与注册表脱节: 名册上写着
          「财务专员 · 报销/发票/结算/预算口径」, 它却自称
          "我是企业内部知识库助手"。改成从 spec 渲染后, "名册上是什么"
          与"它自称是什么"在结构上不可能不一致。
          生成规则见 app/agents/employee_prompt.py。
        """
        from app.agents.employee_prompt import bound_systems_for, build_system_prompt

        return build_system_prompt(self.spec, bound_systems=bound_systems_for(self.employee_id))

    handoff_decider: HandoffDecider = staticmethod(_no_handoff)
    #: 工具循环步数上限(计划 §2.4: 防死循环烧 token)。每"一轮 LLM 调用"计一步,
    #: 一步里可以并行发多个工具调用。
    #: ⚠️ 2026-12-03: **超限不再抛错**(旧行为: raise RuntimeError ⇒ 上层把任务
    #:   判 FAILED ⇒ 用户只见「服务暂时不可用」)。现在按"预算用尽"如实降级:
    #:   单趟作答 + 降级记录 + 答案正文前置说明(用户看得见)。
    #:   它同时是墙钟预算的 max_rounds(同一来源 ⇒ 两个"上限"不会各自漂)。
    #:
    #: ⚠️ 2026-12-04(技术总监裁定): 这个 8 与**研究员路径**的 8 是一处**已知耦合**
    #:   —— 两者是**各自独立的类属性**(DeepAgentEmployee.__dict__ 里自己有一份,
    #:   覆盖基类这份 ⇒ 改一个不影响另一个), 但**值恰好相同**。
    #:   语义其实不同: 研究员路径的 8 = deepagents 图的轮数; 这里的 8 = ReAct 步数。
    #:   ⇒ **暂不拆成两个旋钮**: 墙钟额度已经拆开(EMPLOYEE_AGENT_* 给研究员路径 /
    #:     EMPLOYEE_TOOL_LOOP_* 给普通员工路径 —— 那才是实打实的耗时结构差异),
    #:     而步数共用 8 有依据(生产 task_actions 有动作的任务**最多 4 个、中位 3 个**)。
    #:   ⇒ 这里用注释把这个耦合**钉住**: 将来若要分别调整, 记得两处都改。
    MAX_TOOL_STEPS = 8

    def __call__(self, state) -> dict:
        emp_id = state.get("current_employee") or self.employee_id
        # ⭐ 主管咨询优先 (2026-10-26, 咨询回环): supervisor 经 consult 工具
        #   发起的追问写在 consult_question 里, 员工**优先读它** ——
        #   第一跳咨询不写它(主管转述的问题走工具实参, 不占这个键), 员工
        #   自然回落到 messages 的最后一条用户消息。
        #   ⚠️ 消费后必须**回传空串**(见下面 result): state 更新是按键覆盖的,
        #     不回传 = 上一轮的追问残留到下一轮 —— 症状是"用户问了新问题,
        #     员工还在回答上一轮的追问"(handoff_rejected_reason 同款纪律)。
        question = (state.get("consult_question") or "").strip()
        if not question:
            for msg in reversed(state.get("messages") or []):
                content = getattr(msg, "content", None)
                if content:
                    question = str(content)
                    break

        # ⭐ 岗位自述: 答案就是 EmployeeSpec 本身。
        #   放在**检索之前**是有意的 —— "你能干什么"没有任何东西可检索,
        #   走一遍 grounded_retrieve 只会把共享 IT 语料捞回来喂给模型, 让它
        #   照着无关材料编一段自我介绍(事故原样)。这里直接确定性渲染:
        #   逐条来自 capabilities, 逐字可测, 还省一次检索 + 一次 LLM。
        from app.agents.employee_prompt import (
            bound_systems_for,
            is_self_intro,
            render_self_intro,
        )

        if is_self_intro(question):
            answer = render_self_intro(self.spec, bound_systems=bound_systems_for(self.employee_id))
            self.log(f"[{emp_id}] 岗位自述(确定性渲染, 未检索)")
            return self.with_producer(state, {
                "agent_outputs": {self.output_key: answer},
                # 自述**不触发转交**: 用户问的是"你是谁", 答完就完了。
                # 走 handoff 会让他看到一张莫名其妙的转接卡片。
                "requested_employee": "",
                # 同上: 岗位自述也要带权威 intent, 否则转人工会按暂定值分流。
                "intent": self.spec.intent or (state.get("intent") or "general"),
                # 咨询追问即使命中自述也要清空(消费即清, 防跨轮残留)
                "consult_question": "",
            })

        # 必须把动作上下文**绑在作用域里**, 否则经 ActionBus 走的 MCP 工具
        #   会因 require_action_context() 抛错 —— 症状是"员工一调工具就 500"。
        #   绑定放在**检索之后、作答之前**这个位置是有意的: 检索本身是只读的,
        #   不该被动作上下文的约束波及; 而真正要发副作用的阶段一定在它之后。
        from app.actions.bus import ActionContext, action_scope

        # ⚠️ 调用形状必须与真身一致: grounded_retrieve(question, linked_entities,
        #   *, permitted_doc_ids, ...)。曾经写成 query= 关键字且漏掉必填的
        #   linked_entities —— 所有测试都替身了本模块的 grounded_retrieve,
        #   替身签名比生产宽容, 于是全绿、上线第一次跑员工节点就 TypeError。
        # ⭐ 2026-10-22(批次 7-F): 参数装配改走 app/agents/retrieval_args.py
        #   —— 与业务 4 agent **同一份**装配点, 三态权限语义也只剩一份。
        #   ⚠️ `retrieve=grounded_retrieve` 里的名字是**本模块的全局名**:
        #     测试靠 monkeypatch 本模块属性来替身它 ⇒ 必须在调用时解析,
        #     内核不能自己 import(否则那些替身全部失效)。
        retrieval = retrieve_for_answer(
            state,
            question=question,
            retrieve=grounded_retrieve,
        )
        context_text = (retrieval.get("context_text") or "").strip()
        action_ctx = ActionContext(
            task_id=state.get("task_id") or "",
            requested_by=state.get("user_id") or "",
            # status 由 AgentState 承载(必须已声明, 否则被图静默丢弃),
            # 任务运行器会把它设成任务的真实状态机状态。
            task_status=state.get("status") or "EXECUTING",
        )
        with action_scope(action_ctx):
            answer, degradations = self._run_turn(emp_id, question, context_text, action_ctx)
        # ⭐⭐ 说真话（2026-11-23 · 员工路径补齐）：检索「半残」时答案**仍然要给**
        #   （降级档下产品必须仍能回答），但必须**标注依据有多弱** ——
        #   否则用户会把"BM25 词面命中"当成"语义检索找到的答案"。
        #   ⚠️ 判据与文案在 app/agents/retrieval_truth.py（唯一真相源），
        #     与知识/业务/工单三个 agent 走**同一个出口** ——
        #     各写一份判据 ⇒ 迟早有一个 agent 悄悄拿弱证据冒充答案。
        #   ⚠️ 反向纪律: 证据健康时**不许**加说明（不许把怀疑撒在所有答案上）。
        answer = append_unreliable_notice(answer, retrieval)
        self.log(f"[{emp_id}] 已作答(检索{'命中' if context_text else '未命中'})")

        result = {
            "agent_outputs": {self.output_key: answer},
            # ⭐ 回传检索结果 (2026-10-21 修复): 员工路径此前**丢弃**了
            #   grounded_retrieve 的结果 → state 的 retrieval_results 恒空 →
            #   · safety 的 context_text 恒为 "" → has_evidence 恒 False →
            #     citations 侧车恒空(引用合规率在员工路径恒 0)
            #   · SSE 的 sources 事件只从 retrieval_results 取 → 用户看不到来源
            #   · 答案里也不会有 [n] 引用
            #   症状与"检索全空"完全同形, 且员工恰是产品门面与最新分支。
            #   与业务 agent 的形状保持一致(整个 retrieval 字典)。
            "retrieval_results": retrieval,
            # ⭐ 回写**权威** intent (2026-10-21): 员工路径不跑 intent 的 LLM,
            #   所以岗位自己声明的 EmployeeSpec.intent 才是真相源。
            #   ⚠️ 必须回写: safety 层按 intent 决定转人工的受理组
            #   (TRANSFER_HANDOFF), 而员工节点跑在 safety **之前** ——
            #   不回写的话转人工会按暂定值(general)转到通用客服,
            #   于是"转给 IT 服务台"变成"转给综合客服", 用户还得再转一次。
            "intent": self.spec.intent or (state.get("intent") or "general"),
            # 转交决策在**最后**跑: 它可能因为工单没做完而把活交给更合适的岗位,
            # 而答案仍然要写(用户此刻就该看到进展)。
            "requested_employee": self._decide_handoff(state, retrieval) or "",
            # ⭐ 咨询追问**消费即清** (2026-10-26): 本轮已经用它作答, 不回传
            #   空串的话它会残留到下一轮 —— "用户问了新问题, 员工还在回答
            #   上一轮的追问"。state 更新是按键覆盖的, 每个出口都要回传。
            "consult_question": "",
        }
        # ⭐ 降级留痕 (2026-10-23, 批次 7-J · P7): 工具循环降级写进
        #   degradations 侧车 —— 这是本项目**唯一**的降级通道。
        #   ⚠️ 只在**真的有降级**时才写这个键: state 更新是按键覆盖的,
        #     无脑写一个空列表会把上游(supervisor/上一轮)写的降级记录清空。
        if degradations:
            result["degradations"] = append_degradation(state, degradations)
        return self.with_producer(state, result)

    # ------------------------------------------------------------------
    def _run_turn(self, emp_id: str, question: str, context_text: str, action_ctx) -> tuple[str, list[dict]]:
        """一轮员工工作: 有绑定工具且带任务上下文就走工具循环, 否则单趟作答。

        ⚠️ 工具循环要求 task_id 非空: 循环里发的每个动作都要有任务归属,
          无归属的副作用会被 require_action_context / 总线拒绝 —— 那是有意的,
          所以纯对话路径(无任务)干脆不进循环, 而不是进去后每个工具都失败。

        ⭐ 2026-10-23(批次 7-J · P7): 返回值从 ``str`` 变成 ``(答案, 降级记录)``。
          工具循环降级此前只有一行 warning ⇒ 用户的答案"看起来完全正常",
          而这一轮**一个工具都没调** ⇒ 无人观测得到(审计 P7)。
          ⇒ 降级必须沿**返回值**流回节点, 由节点写进 state 的 degradations 侧车。
          ⚠️ 为什么不挂在实例属性上: 员工 agent 实例是**长生命**的(节点对象随图
            编译一次就长期复用) ⇒ 实例级状态会**跨请求泄漏**(上一单员工的
            降级会出现在下一单员工的节点返回值里)。state 是唯一安全的载体。
        """
        tools = _mcp_tools_for_employee(emp_id)
        if not tools or not action_ctx.task_id:
            return self._answer(question, context_text), []
        return self._run_tool_loop(emp_id, question, context_text, tools, action_ctx)

    def _run_tool_loop(
        self, emp_id: str, question: str, context_text: str, tools: list, action_ctx
    ) -> tuple[str, list[dict]]:
        """ReAct 工具循环。每步的动作上下文带独立 step_index(进幂等键);
        高风险动作会停在 PENDING_APPROVAL 并把等待语义回给模型。

        ⭐ 墙钟预算（2026-12-03 · 普通员工路径护栏 · 方案 A）:
          三道闸，**检查点全部落在动作之间**，绝不在动作中间:
            ① 每轮模型调用**之前**: budget.begin_round() + budget.call(...)
               —— 模型调用**无副作用** ⇒ 在这里被掐断是安全的（被放弃的线程
                 不会留下任何"已经发生过"的写）。
            ② 每个**工具调用之前**: 查剩余预算 ⇒ 不足就**不再启动新动作**。
               ⚠️⚠️ **绝不**掐断在途的写工具: ActionBus 的幂等键含 step_index
                 （app/actions/bus.py:69-90），被放弃的那次调用仍会在 MCP 侧
                 把动作做完；而模型下一步会**换 step_index** 重试 ⇒ 另一把键
                 ⇒ 真执行 ⇒ 重复工单/重复提交。
            ③ 每轮**结束**: note_tool_round() 记账；轮数用满 ⇒ **如实降级**
               （**不再 raise RuntimeError**: 步数用满是"预算用尽"不是崩溃 ——
                 用户该拿到答案 + 说明，而不是「服务暂时不可用」）。

        ⚠️ 步数用满从"抛错 → 任务 FAILED"改成"降级答案"= **改了任务状态机
          语义**（上游 supervisor/fusion 把"带降级的答案"按正常答案处理）。
          研究员路径（deep_employee.py）已经这么跑 ⇒ 有先例。

        ⭐ 返回 (答案, 降级记录): 降级路径见 `_run_turn` 的说明。
        """
        from app.actions.bus import action_scope
        from app.agents.diagnostic_budget import (
            KIND_ROUND,
            KIND_ROUNDS,
            KIND_TOTAL,
            AgentBudget,
            AgentBudgetExceeded,
            log_budget_exceeded,
        )
        from app.agents.employee_prompt import bound_systems_for, build_system_prompt
        from app.config import settings
        from app.utils.llm import chat_invoke, get_llm

        # ⭐ 工具循环的 prompt 走同**一个**生成器, 只是多传 tool_names ——
        #   身份、能力、边界三段与单趟作答逐字相同。之前这里是
        #   `self.system_prompt + "你可以调用以下工具..."` 手工拼接,
        #   于是两条路径的岗位身份可能各自漂移。
        system = build_system_prompt(
            self.spec,
            tool_names=[t.name for t in tools],
            bound_systems=bound_systems_for(emp_id),
        )
        messages = [
            SystemMessage(content=system),
            # ⭐ 2026-10-22(批次 7-F): 上下文段落用**统一标题**
            #   (answer_prompt.context_section) —— 引用契约写的是
            #   "若「上下文信息」里的段落带有 [n] 形式的编号",
            #   这里若仍叫"检索到的资料", 契约就指向一个不存在的段落。
            #   ⚠️ 工具循环里不放"## 你的回答"脚手架: 那是单趟作答的收尾提示,
            #     ReAct 循环里模型要么调工具要么自己收尾, 加它只会添噪声。
            HumanMessage(content=f"任务: {question}\n\n{context_section(context_text)}"),
        ]
        try:
            llm_with_tools = get_llm().bind_tools(tools)
        except Exception as exc:  # noqa: BLE001 - bind_tools 失败退化为单趟作答
            logger.warning("[%s] bind_tools 失败, 退化为单趟作答: %s", emp_id, exc)
            # ⭐ 降级必须**留痕**(P7): 这一轮一个工具都没调, 而用户的答案
            #   看起来完全正常 ⇒ 只打日志等于"降级没人知道"。
            return self._answer(question, context_text), [tool_loop_degradation(exc)]

        # ⭐ 预算账本（与 deepagents 路径**同一套**内核 app/agents/diagnostic_budget.py
        #   的 AgentBudget 别名 ⇒ 闸门只有一份, 行为才有单一真相源）。
        #   max_rounds = MAX_TOOL_STEPS: 轮数上限与步数上限**同一个来源**,
        #   否则两个"上限"迟早漂（一个 8 一个 5 时用户看到的说明会自相矛盾）。
        budget = AgentBudget(
            max_rounds=self.MAX_TOOL_STEPS,
            round_limit=settings.EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT,
            total_limit=settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT,
        )
        budget.start()

        for step in range(self.MAX_TOOL_STEPS):
            # ---- ① 模型调用之前: 开轮(查总预算) + 掐表(可安全放弃) ----
            # ⚠️ 经 chat_invoke (唯一出口): 熔断 + 限流 + llm span。
            #    工具循环的每一步都是一次真实 LLM 调用, 必须逐次计量 ——
            #    这个循环最多 8 步, 是单次请求里最贵的部分。
            try:
                budget.begin_round()
                resp = budget.call(
                    lambda: chat_invoke(llm_with_tools, messages, node=self.name),
                    label="model",
                )
            except AgentBudgetExceeded as exc:
                # 模型调用是**无副作用**的 ⇒ 在这里被掐断是安全的:
                # 被放弃的线程最多白跑一次, 不会留下已发生的写。
                log_budget_exceeded(logger, exc)
                return self._degraded_answer(question, context_text, exc, budget), [
                    self._budget_degradation(exc)
                ]
            calls = list(getattr(resp, "tool_calls", None) or [])
            if not calls:
                return str(getattr(resp, "content", "") or "").strip(), []
            messages.append(resp)
            # ---- 轮数记账: 本轮要用工具 ⇒ 计一轮（用满 ⇒ 超限）----
            # ⚠️ 记账在**执行工具之前**: 轮数用满 ⇒ 这一轮的工具**不启动**
            #   （动作还没开始 ⇒ MCP 那边没收到请求 ⇒ 没有"已发生却装作没发生"）;
            #   已经在途的动作仍**一律不掐**。
            #   ⭐ max_rounds 与 MAX_TOOL_STEPS 同源 ⇒ 正常路径下这里不会抛;
            #     万一将来两者解耦, 它就是"轮数用满"的权威判据（不会两处漂）。
            try:
                budget.note_tool_round()
            except AgentBudgetExceeded as exc:
                log_budget_exceeded(logger, exc)
                return self._degraded_answer(question, context_text, exc, budget), [
                    self._budget_degradation(exc)
                ]
            for tc in calls:
                # ---- ② 工具调用之前: 查剩余预算 ⇒ 不足就不再启动新动作 ----
                # ⭐ 这条是本路径与 deepagents 路径的**本质差别**:
                #   deepagents 路径把工具也包进 budget.call(超时就放弃线程),
                #   对**写工具**而言"放弃 ≠ 取消" ⇒ 会造成重复写。
                #   这里只在**启动之前**看一眼: 预算不足 ⇒ 这个动作**不开始**
                #   （MCP 那边根本没收到请求 ⇒ 没有"已发生但被装作没发生"）;
                #   已经在途的动作**一律不掐**。
                if budget.remaining() <= 0:
                    kind = KIND_TOTAL if budget.elapsed >= budget.total_limit else KIND_ROUND
                    # ⚠️ 变量名不叫 exc: Python 3 的 `except ... as exc` 会在
                    #   except 块结束时**删掉**那个名字 ⇒ 后面再给同名变量赋值
                    #   会被 mypy 判成"在 except 块外给已删除的变量赋值"。
                    budget_exc = AgentBudgetExceeded(
                        kind,
                        limit=(
                            budget.total_limit if kind == KIND_TOTAL else budget.round_limit
                        ),
                        detail="预算耗尽, 不再启动新的动作",
                    )
                    log_budget_exceeded(logger, budget_exc)
                    return self._degraded_answer(question, context_text, budget_exc, budget), [
                        self._budget_degradation(budget_exc)
                    ]
                tool = next((t for t in tools if t.name == tc.get("name")), None)
                if tool is None:
                    messages.append(
                        ToolMessage(
                            content=f"[错误] 未知工具 {tc.get('name')!r}",
                            tool_call_id=str(tc.get("id") or ""),
                        )
                    )
                    continue
                # ⭐ 每步一个独立作用域: step_index 参与幂等键 —— 同一步里的
                #   重试是同一个动作(幂等命中), 不同步骤的同名同参调用是两个动作。
                with action_scope(replace(action_ctx, step_index=step)):
                    try:
                        args = tc.get("args")
                        out = tool.invoke(args if isinstance(args, dict) else {})
                        out_text = str(out)
                    except Exception as exc:  # noqa: BLE001 - 单工具失败回填给模型
                        # 审计行已由总线记 FAILED; 这里把失败如实回给 LLM,
                        # 让它决定换路径还是收尾 —— 但不能渲染成"执行成功"。
                        out_text = f"[动作失败] {type(exc).__name__}: {exc}"
                messages.append(ToolMessage(content=out_text, tool_call_id=str(tc.get("id") or "")))
        # ---- 步数用满 ⇒ 如实降级（不再 raise RuntimeError）----
        # ⚠️ 旧行为是 raise RuntimeError ⇒ 上层把任务判 FAILED ⇒ 用户只见
        #   「服务暂时不可用」, 而**看不出**"这一轮到底干了什么"。
        #   步数用满是**预算用尽**, 不是崩溃 ⇒ 交答案 + 降级记录 + 正文说明。
        step_exc = AgentBudgetExceeded(
            KIND_ROUNDS, limit=self.MAX_TOOL_STEPS, detail="工具步数用满"
        )
        log_budget_exceeded(logger, step_exc)
        return self._degraded_answer(question, context_text, step_exc, budget), [
            self._budget_degradation(step_exc)
        ]

    @staticmethod
    def _budget_degradation(exc: Exception) -> dict:
        """预算超限的降级记录 —— reason 必须能区分三种超限。

        ⚠️ 三个码都写成 **tool_loop_degradation(...) 的字面量参数**:
          前端码表覆盖守卫（QA N6 / 本批守卫）就是按这个形状扫源码的
          ⇒ 码一旦改成变量推导, 守卫就看不见它 ⇒ 前端会显示原始码。
        """
        from app.agents.diagnostic_budget import KIND_ROUND, KIND_ROUNDS

        kind = getattr(exc, "kind", "")
        if kind == KIND_ROUNDS:
            return tool_loop_degradation(exc, "employee_tool_loop_max_steps")
        if kind == KIND_ROUND:
            return tool_loop_degradation(exc, "employee_tool_loop_round_timeout")
        return tool_loop_degradation(exc, "employee_tool_loop_total_timeout")

    def _degraded_answer(self, question: str, context_text: str, exc: Exception, budget) -> str:
        """超预算后的单趟答案 —— **前置**一段「工具调用未完成」的说明。

        ⭐⭐ 为什么提示必须进**答案正文**（QA 评审 C1 的核心）:
          降级后的答案来自单趟作答（没有工具调用的证据），而员工 prompt
          里写着"需要执行操作时**必须调用工具**" ⇒ 两段话放在一起时，
          用户看到的答案**与正常作答无异** ⇒ "如实降级"只存在于 trace 抽屉
          里的结构化记录里 ⇒ **用户看不见**。
          ⇒ 提示前置在答案里, 说清"这是单趟作答、工具调用没跑完"。

        ⚠️ 话术走 employee_prompt 的**纯函数层**（唯一副本, 可逐字断言）——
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
            # ⚠️ 提示是"锦上添花的诚实", 不是答案本身 —— 渲染失败就退回
            #   纯单趟答案(照常交回答案 + 降级记录), 绝不让提示把整轮带崩。
            logger.warning(
                "[%s] 降级提示渲染失败, 退回纯单趟答案: %s",
                self.employee_id,
                render_exc,
            )
            return answer
        if not answer:
            return notice
        return f"{notice}\n\n---\n\n{answer}"

    def _decide_handoff(self, state: dict, ctx: dict) -> str:
        # 显式注入的决策器优先; 缺省时按配置解析(off=不转交, llm=LLM 判定)
        decider = self.handoff_decider
        if decider is _no_handoff:
            decider = _resolve_decider()
        try:
            return decider(state) or ""
        except Exception as exc:  # noqa: BLE001
            # 决策器出错绝不能连带把任务带崩: 不转交就是当前员工自己扛。
            logger.warning("[%s] 转交决策器异常, 本轮不转交: %s", self.employee_id, exc)
            return ""

    def _answer(self, question: str, context_text: str) -> str:
        from app.utils.llm import chat_invoke, get_llm

        if not context_text:
            # ⚠️ 缺省方向要与失败方向一致: 检索不到就说**没查到**, 不能拿
            #   别的领域的资料凑一段像样的答案。
            # ⭐ 2026-10-22(批次 7-F): 话术归 employee_prompt.render_no_result
            #   (纯函数层, 唯一副本) —— 此前它硬编码在这里, 与"员工 prompt 生成"
            #   混在一起, 既不可单测又容易被改 prompt 时顺手改掉。
            from app.agents.employee_prompt import render_no_result

            return render_no_result(self.spec)
        try:
            llm = get_llm()
            # ⚠️ 经 chat_invoke (唯一出口): 熔断 + 限流 + llm span。
            # ⭐ 2026-10-22(批次 7-F): 形状与业务路径同形 ——
            #   SystemMessage = 身份+能力+边界+**回答契约**,
            #   HumanMessage = 「## 上下文信息 / ## 用户问题 / ## 你的回答」脚手架。
            #   此前这里是字符串拼接, 上下文段落**没有标题**, 而引用契约写的是
            #   "若「上下文信息」里的段落带有 [n] 形式的编号" ⇒ 契约指向一个
            #   **不存在的段落**, 等于给模型一条无法执行的指令;
            #   而且员工答案因此**没有 [n] 引用编号**, 引用溯源在员工路径恒失效。
            resp = chat_invoke(
                llm,
                [
                    SystemMessage(content=self.system_prompt),
                    HumanMessage(content=context_block(context_text, question)),
                ],
                node=self.name,
            )
            answer = str(getattr(resp, "content", resp) or "").strip()
            if not answer:
                # 模型返回空内容时**不能**原样把空串交给用户 —— 界面上会看到
                # 一条空白回答, 而后端日志里什么都没有, 极难排查。
                logger.warning("[%s] 模型返回空答复", self.employee_id)
                return "我这轮没整理出有效内容, 麻烦换个说法再问一次。"
            return answer
        except Exception as exc:  # noqa: BLE001
            logger.warning("[%s] 生成答案失败: %s", self.employee_id, exc)
            # ⚠️ 不把 type(exc).__name__ 拼进用户可见文本: 那是内部实现细节,
            #   出现在界面上既不解决问题又泄露结构。细节留在上面的日志里。
            return "我这轮生成答复时出了点问题, 麻烦稍后再试一次。"


class ItSupportEmployee(BaseEmployeeAgent):
    """IT 服务台员工 —— 保留 it_support 域的全部知识与话术。"""

    employee_id = "it_support"
    output_key = "knowledge"  # 复用现有 fusion 优先级里的键
    name = "it_support_employee"
    description = "IT 服务台: 系统故障排查 / 权限申请 / 内部系统咨询"


class HrAssistantEmployee(BaseEmployeeAgent):
    """HR 助理员工 —— P0 的第二个员工。"""

    employee_id = "hr_assistant"
    output_key = "business"  # 复用现有 fusion 优先级里的键
    name = "hr_assistant_employee"
    description = "HR 助理: 入职/转正/请假/报销等人事流程办理"


class FinanceEmployee(BaseEmployeeAgent):
    """财务专员员工 —— P1。"""

    employee_id = "finance"
    output_key = "knowledge"  # 财务问答与流程解释走知识类答案
    name = "finance_employee"
    description = "财务专员: 报销/发票/结算/预算口径"


class SalesEmployee(BaseEmployeeAgent):
    """销售助理员工 —— P1。"""

    employee_id = "sales"
    output_key = "business"
    name = "sales_employee"
    description = "销售助理: 线索跟进/商机/报价与折扣流程"


class OpsEmployee(BaseEmployeeAgent):
    """运营专员员工 —— P1。

    岗位边界刻意收窄在"数据看板与例行运营报表": 计划 §7 记过"运营语义最宽、
    交付物不易定义", 若让它成为什么都能接的兜底员工, 多员工转交就退化成了
    甩锅通道。
    """

    employee_id = "ops"
    output_key = "knowledge"
    name = "ops_employee"
    description = "运营专员: 数据看板与例行运营报表"


class FrontDeskEmployee(BaseEmployeeAgent):
    """虚拟前台 —— 入口分流型岗位 (2026-10-26, 主管编排升级)。

    承接"怎么提问/找谁办事/入口在哪"这类零检索深度的引导问题,
    复杂问题转交对应岗位。不绑 MCP server → 单趟"检索+作答"路径。
    岗位声明见 domain/employees_profiles/front_desk.py。
    """

    employee_id = "front_desk"
    # 复用 general: fusion_priority 里已有该键, 且前台的引导话术本来就
    # 与通用闲聊同属"非业务答案"档 —— 优先级最低, 不会压过业务产出。
    output_key = "general"
    name = "front_desk_employee"
    description = "虚拟前台: 迎宾指引 / 事务分流 / 入口指引"


#: employee_id → 实例。supervisor 用它建图节点; 测试可整体替换。
#:
#: ⚠️ 这里**不能**用 dict 推导自动收集类 —— 那样"新增一个员工类"与
#: "让某个员工上岗"就解耦了, 容易写出一个永远不会被实例化的类, 而
#: 测试若也用同样的方式收集, 两边就一起漏掉, 静默通过。
#: 所以显式列出: 上岗 = 在这张表里。
#:
#: ⭐ 延迟填充(PEP 562): 包含 DeepAgentEmployee 会形成循环引用
#:   (employees.py ← _EMPLOYEE_INSTANCES ← DeepAgentEmployee ← employees.py)。
#:   用模块级 __getattr__ 在第一次访问 _EMPLOYEE_INSTANCES 时再 import
#:   DeepAgentEmployee, 既保留"上岗=在这张表里"的显式语义, 又不破坏
#:   import 图。测试 `from app.agents.employees import _EMPLOYEE_INSTANCES`
#:   仍走 __getattr__ 路径(PEP 562 标准行为)。
#:
#: ⚠️ **不要**给这里加 `= {}` 初始化 —— 一旦模块 __dict__ 里有这个键(哪怕
#:   是空 dict), PEP 562 __getattr__ 就不触发, 永远是空 dict。运行时验证:
#:   `from app.agents import employees; employees._EMPLOYEE_INSTANCES` 应该
#:   触发 __getattr__ → _populate_employee_instances() → 真实填好的 dict。
_EMPLOYEE_INSTANCES: dict[str, BaseEmployeeAgent]


def _populate_employee_instances() -> dict[str, BaseEmployeeAgent]:
    """填充上岗表。模块级 __getattr__ 调用, **只**在第一次访问 _EMPLOYEE_INSTANCES
    时跑 —— 缓存到 globals, 后续直读。

    这里集中了"上岗"的所有事实: 上岗 = 在这张表里; 加新员工 = 加一行。
    """
    # 在函数内 import 避免模块顶层的循环 import
    from app.agents.deep_employee import DeepAgentEmployee

    d: dict[str, BaseEmployeeAgent] = {
        ItSupportEmployee.employee_id: ItSupportEmployee(),
        HrAssistantEmployee.employee_id: HrAssistantEmployee(),
        FinanceEmployee.employee_id: FinanceEmployee(),
        SalesEmployee.employee_id: SalesEmployee(),
        OpsEmployee.employee_id: OpsEmployee(),
        # ⭐ 第 7 个员工 —— 入口分流型岗位(2026-10-26 主管编排升级)。
        #   注册前请确认 domain/employees_profiles/front_desk.py 已就绪且
        #   load_employees() 能找到该 spec(否则派单节点会爆)。
        FrontDeskEmployee.employee_id: FrontDeskEmployee(),
        # ⭐ 第六个员工 —— 由 deepagents.create_deep_agent 提供长程编排能力。
        #   见 app/agents/deep_employee.py; D-1/D-2/D-3/D-4 不变量由该模块
        #   白盒测试守住。注册前请确认 domain/employees_profiles/researcher.py
        #   已就绪且 load_employees() 能找到该 spec(否则派单节点会爆)。
        DeepAgentEmployee.employee_id: DeepAgentEmployee(),
    }
    globals()["_EMPLOYEE_INSTANCES"] = d
    return d


def __getattr__(name: str):
    """PEP 562 模块级延迟属性 —— 首次访问 _EMPLOYEE_INSTANCES 时触发填充。"""
    if name == "_EMPLOYEE_INSTANCES":
        return _populate_employee_instances()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def employee_instance(employee_id: str) -> BaseEmployeeAgent | None:
    # ⭐ 显式触发 PEP 562 延迟填充: 函数体里 _EMPLOYEE_INSTANCES 是
    #   模块全局名查找, 不会自动触发 __getattr__。这里调一次
    #   _populate_employee_instances() 把全局名绑好, 后续访问走缓存。
    global _EMPLOYEE_INSTANCES  # noqa: PLW0603 - 显式声明我们改全局
    if "_EMPLOYEE_INSTANCES" not in globals() or not globals()["_EMPLOYEE_INSTANCES"]:
        _populate_employee_instances()
    return _EMPLOYEE_INSTANCES.get(employee_id)


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys

    problems = []
    for eid, inst in sorted(_EMPLOYEE_INSTANCES.items()):
        print(f"  {eid} → node={inst.name} output_key={inst.output_key}")
        if not inst.output_key:
            problems.append(f"{eid} 缺 output_key —— 答案永远选不中")
        from app.domain.loader import get_profile

        if inst.output_key not in get_profile().fusion_priority:
            problems.append(f"{eid} 的 {inst.output_key} 不在 fusion_priority")

    from app.domain.employees import load_employees

    reg = load_employees()
    for eid in _EMPLOYEE_INSTANCES:
        if eid not in reg:
            problems.append(f"{eid} 有实例但不在注册表里")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print(f"OK: {len(_EMPLOYEE_INSTANCES)} 个员工节点, output_key 均已登记")
