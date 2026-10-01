"""
================================================================
模块名: app/agents/employees.py
作用: 虚拟员工的图节点 —— 派单 / 干活 / 转交
级别: 数字员工重构 P0-C2b
对应 SPEC: 重构计划 §2.4 多员工与 handoff（拓扑部分）
对应测试: tests/graph/test_employee_nodes.py

设计思路:
  1. 为什么**新增**节点而不改造现有 4 个 subagent?
     → 现有 knowledge/business/troubleshooting/claim 是**意图**维度切分的
       (问什么类型的问题), 而员工是**岗位**维度切分的 (谁来干活)。两个维度
       正交, 强行合并会让"员工"变成"意图的别名", 也就回不到 Q9 要求的
       "5 个独立 Agent 节点、差异在代码里可见"。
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
       (怎么转、限几次、留不留痕)。本 slice 只交付后者。做成可注入的
       callable, 让机制能被独立测试, 策略由后续切片以 LLM 或规则实现 ——
       机制没到位之前先定策略, 会出现"策略写好了但根本触发不了"的假完成。

LangChain/LangGraph 抽象映射:
  - 节点签名 (state) -> dict, 与 BaseAgent 一致
  - 员工答案写 agent_outputs[output_key], 由 fusion_priority 选中
  - 转交通过 requested_employee 字段驱动条件边, 而不是节点内部跳转

运行方式:
  python -m app.agents.employees
================================================================
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from app.agents.base import BaseAgent
from app.domain.employees import load_employees
from app.retrieval.graph_rag import grounded_retrieve
from app.tasks import repo
from app.tasks.handoff import plan_handoff

logger = logging.getLogger(__name__)

#: 转交决策器: 接收 state, 返回要转交给的 employee_id 或 ""(不转交)。
#: 默认**不转交** —— 机制先到位, 策略后续单独接。见设计思路 4。
HandoffDecider = Callable[[dict], str]


def _no_handoff(_state: dict) -> str:
    return ""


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
        requested = (state.get("requested_employee") or "").strip()
        employee_id = requested
        reason = "沿用 state 里已指定的员工"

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
                    employee_id, self.DEFAULT_EMPLOYEE,
                )
            employee_id = self.DEFAULT_EMPLOYEE
            reason = f"未指定或未注册, 回落默认员工 {employee_id}"

        self.log(f"派单 → {employee_id} ({reason})")
        return {
            "current_employee": employee_id,
            "requested_employee": "",
            "handoff_hops": 0,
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
            repo.record_event(
                task_id,
                from_status=(state.get("current_employee") and "") or "",
                to_status="HANDOFF",
                actor=f"employee:{current}",
                reason=decision.record["reason"],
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
    """一个岗位的虚拟员工: 检索 → 作答 → (可选)请求转交。"""

    employee_id = ""
    #: 写进 agent_outputs 的键, 必须登记进 profile.fusion_priority
    output_key = ""
    system_prompt = "你是企业内部数字员工, 基于检索到的制度与流程回答。"
    handoff_decider: HandoffDecider = staticmethod(_no_handoff)

    def __call__(self, state) -> dict:
        emp_id = state.get("current_employee") or self.employee_id
        question = ""
        for msg in reversed(state.get("messages") or []):
            content = getattr(msg, "content", None)
            if content:
                question = str(content)
                break

        # ⭐ 必须把动作上下文**绑在作用域里**, 否则经 ActionBus 走的 MCP 工具
        #   会因 require_action_context() 抛错 —— 症状是"员工一调工具就 500"。
        #   绑定放在**检索之后、作答之前**这个位置是有意的: 检索本身是只读的,
        #   不该被动作上下文的约束波及; 而真正要发副作用的阶段一定在它之后。
        #
        #   ⚠️ 这层绑定目前只覆盖"员工自己的直接调用"。若将来有别处经总线
        #   调工具, 它**同样**必须自己绑 action_scope —— 绑不到就抛错, 这是
        #   有意的(宁可失败也不留无归属的副作用), 但代价是新接入点必须知道
        #   要绑。P1 接 mock MCP server 时会撞上这条, 届时需要收口。
        from app.actions.bus import ActionContext, action_scope

        ctx = grounded_retrieve(
            query=question,
            permitted_doc_ids=list(state.get("permitted_doc_ids") or []) or None,
        )
        context_text = (ctx.get("context_text") or "").strip()
        action_ctx = ActionContext(
            task_id=state.get("task_id") or "",
            requested_by=state.get("user_id") or "",
            task_status=state.get("status") or "EXECUTING",
        )
        with action_scope(action_ctx):
            answer = self._answer(question, context_text)
        self.log(f"[{emp_id}] 已作答(检索{'命中' if context_text else '未命中'})")

        return {
            "agent_outputs": {self.output_key: answer},
            # 转交决策在**最后**跑: 它可能因为工���没做完而把活交给更合适的岗位,
            # 而答案仍然要写(用户此刻就该看到进展)。
            "requested_employee": self._decide_handoff(state, ctx) or "",
        }

    def _decide_handoff(self, state: dict, ctx: dict) -> str:
        try:
            return self.handoff_decider(state) or ""
        except Exception as exc:  # noqa: BLE001
            # 决策器出错绝不能连带把任务带崩: 不转交就是当前员工自己扛。
            logger.warning("[%s] 转交决策器异常, 本轮不转交: %s", self.employee_id, exc)
            return ""

    def _answer(self, question: str, context_text: str) -> str:
        from app.utils.llm import get_llm

        if not context_text:
            return f"[{self.employee_id}] 未在知识库中检索到相关制度条文。"
        try:
            llm = get_llm()
            resp = llm.invoke(
                self.system_prompt
                + f"\n\n问题: {question}\n\n检索到的资料:\n{context_text}\n\n请给出可执行的答复。"
            )
            return str(getattr(resp, "content", resp) or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[%s] 生成答案失败: %s", self.employee_id, exc)
            return f"[{self.employee_id}] 生成答复时出错: {type(exc).__name__}"


class ItSupportEmployee(BaseEmployeeAgent):
    """IT 服务台员工 —— 保留 it_support 域的全部知识与话术。"""

    employee_id = "it_support"
    output_key = "knowledge"   # 复用现有 fusion 优先级里的键
    name = "it_support_employee"
    description = "IT 服务台: 系统故障排查 / 权限申请 / 内部系统咨询"
    system_prompt = (
        "你是企业 IT 服务台数字员工。擅长排查系统故障、处理权限申请、"
        "解释内部系统功能。回答要给出可执行步骤。"
    )


class HrAssistantEmployee(BaseEmployeeAgent):
    """HR 助理员工 —— P0 的第二个员工。"""

    employee_id = "hr_assistant"
    output_key = "business"    # 复用现有 fusion 优先级里的键
    name = "hr_assistant_employee"
    description = "HR 助理: 入职/转正/请假/报销等人事流程办理"
    system_prompt = (
        "你是企业 HR 助理数字员工。擅长解答并办理人事流程: 入职、转正、"
        "请假、报销、社保。涉及不可逆操作时必须走审批。"
    )


class FinanceEmployee(BaseEmployeeAgent):
    """财务专员员工 —— P1。"""

    employee_id = "finance"
    output_key = "knowledge"   # 财务问答与流程解释走知识类答案
    name = "finance_employee"
    description = "财务专员: 报销/发票/结算/预算口径"
    system_prompt = (
        "你是企业财务专员数字员工。擅长解答与办理: 报销审核标准、发票合规、"
        "离职结算、预算口径。涉及金额变动与审批的操作必须走审批流程。"
    )


class SalesEmployee(BaseEmployeeAgent):
    """销售助理员工 —— P1。"""

    employee_id = "sales"
    output_key = "business"
    name = "sales_employee"
    description = "销售助理: 线索跟进/商机/报价与折扣流程"
    system_prompt = (
        "你是企业销售助理数字员工。擅长: 线索登记与跟进、商机阶段推进、"
        "报价与折扣规则说明。涉及对外承诺与客户数据写入时必须走审批。"
    )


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
    system_prompt = (
        "你是企业数据运营专员数字员工。擅长: 经营看板解读、指标口径说明、"
        "例行运营报表的生成与核对。口径变更与对外发布必须走审批。"
    )


#: employee_id → 实例。supervisor 用它建图节点; 测试可整体替换。
#:
#: ⚠️ 这里**不能**用 dict 推导自动收集类 —— 那样"新增一个员工类"与
#: "让某个员工上岗"就解耦了, 容易写出一个永远不会被实例化的类, 而
#: 测试若也用同样的方式收集, 两边就一起漏掉, 静默通过。
#: 所以显式列出: 上岗 = 在这张表里。
_EMPLOYEE_INSTANCES: dict[str, BaseEmployeeAgent] = {
    ItSupportEmployee.employee_id: ItSupportEmployee(),
    HrAssistantEmployee.employee_id: HrAssistantEmployee(),
    FinanceEmployee.employee_id: FinanceEmployee(),
    SalesEmployee.employee_id: SalesEmployee(),
    OpsEmployee.employee_id: OpsEmployee(),
}


def employee_instance(employee_id: str) -> BaseEmployeeAgent | None:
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
