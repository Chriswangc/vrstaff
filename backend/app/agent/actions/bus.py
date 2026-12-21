"""
================================================================
模块名: app/agent/actions/bus.py
作用: ActionBus —— 所有副作用的唯一收口点(幂等 + 双闸 + 审计)
级别: 数字员工重构 Slice 5
对应 SPEC: 重构计划 §2.3 动作总线
对应测试: tests/actions/test_idempotency.py
守护测试: tests/actions/test_bypass_guard.py (AST 强制所有 MCP 工具经此)

设计思路:
  1. 为什么总线**不认识 MCP**?
     → 执行器是一个注入进来的 callable。这样总线里不会出现任何传输层细节,
       MCP 只是"众多执行器之一"。带来两个好处: (a) 能用一个记录调用次数的
       假执行器验证"到底执行没执行", 而不必 mock 一个 MCP 服务器;
       (b) 将来接别的业务系统(HTTP/内部 RPC)不用改总线。
  2. 为什么幂等键要含 args 而不是只含 task+step+tool?
     → 同一个步骤里换一个参数发起另一个动作是**正常**的(比如先查再建)。
       键里没有 args, 第二个动作会被第一个的记录顶掉, 永远执行不到。
       所以键里必须放**规范化后的 args** —— sort_keys 保证仅键序不同
       不会被算成两个动作。
  3. 为什么失败的动作重放时**不自动重跑**?
     → 自动重试一个可能已部分生效的动作("创建工单"请求已到服务端但响应
       丢了)会造成重复副作用。是否重跑必须由调用方显式决定。失败保持失败,
       这是"重放=读结果"这条不变量的必然推论。
  4. 为什么要"双闸"而不是一个?
     → 状态机答"这个任务此刻能不能动", 风险闸答"这个人批没批"。两者不可
       互替: EXECUTING 下一个已审批的 DESTRUCTIVE 该放行(状态机放), 而
       WAITING_APPROVAL 下一个已审批的 DESTRUCTIVE 仍不放行(状态机拦)。
       缺任何一个都会漏。

LangChain/LangGraph 抽象映射:
  - ActionRequest/ActionOutcome: 纯数据契约, 不依赖 LangGraph
  - executor: 与 LangGraph 的 Tool 节点对接时, 传入 StructuredTool.func 即可

运行方式:
  python -m app.agent.actions.bus   (自检: 幂等/双闸/审计三条链路)
================================================================
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from app.agent.actions.risk import (
    RiskLevel,
    evaluate,
    normalize_risk,
    requires_approval,
    requires_human_approval,
)
from app.storage import dbx
from app.agent.tasks import repo, state_machine

#: 动作终态取值。与 task_actions.status 列一致。
STATUS_EXECUTED = "EXECUTED"
STATUS_FAILED = "FAILED"
STATUS_REJECTED = "REJECTED"
STATUS_PENDING_APPROVAL = "PENDING_APPROVAL"
#: 设备控制层联锁拒绝（独立于 agent 参数、审批与契约校验）
STATUS_INTERLOCKED = "INTERLOCKED"
#: 瞬时态: 审批通过后被某个调用**认领**为执行中。存在它是为了让并发下
#: 只有一个调用能真正执行(见 repo.claim_pending_action)。若没这个状态,
#: 两个并发重放会同时看到"已批准"并各执行一次不可逆动作。
STATUS_EXECUTING = "EXECUTING"
#: 仅出现在返回值里, 不入库 —— 库中那行是 PENDING_APPROVAL, 重放时也要还原成它
STATUS_REPLAYED = "REPLAYED"
STATUS_DENIED = "DENIED"


def idempotency_key_for(*, task_id: str, step_index: int, tool_name: str, args: dict | None) -> str:
    """算幂等键。args 参与键, 且按 key 排序。

    ⚠️ 用 sort_keys: 重试时 args 的键序完全可能不同(不同代码路径构造的 dict)。
      不排序会让"同一次意图"被算成两个动作, 幂等在最需要它的重试场景失效。
    ⚠️ default=str: args 里混入不可 JSON 序列化的对象(datetime/Decimal)时
      不该让整条动作崩掉 —— 退化到 str 仍然能保证"同输入同键"。

    ⚠️⚠️ **risk_level 刻意不进键**, 这是刻意取舍, 别"顺手补上":
      若把 risk 塞进键, 同一个 (task, step, tool, args) 在风险档位被上调
      (比如某个 MCP server 被重新标注成 DESTRUCTIVE) 后会得到**另一个键**,
      于是"已经执行过"的保护失效, 不可逆动作被执行两次。
      反过来, 风险档位上调时漏过闸的代价只是"没重新拦一次**已经发生过**
      的动作" —— 它挽回不了任何东西, 而重复执行能。
      风险标注变更的正确处置是: 清理该 server 的 PENDING_APPROVAL 行,
      而不是让键变多。
    """
    payload = json.dumps(
        args or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    raw = f"{task_id}|{int(step_index)}|{tool_name}|{payload}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _idempotency_scope_task_id(task_id: str, level: RiskLevel) -> str:
    """这次动作用**哪个任务 id**参与幂等键的计算。

    ⭐⭐ B0-2（AI 应用工程师 表②-9 / 增量规约 V2-5「幂等键必须跨重试血缘稳定」）:
      看门狗判杀一个卡死任务后会**新建重试子任务**（新 task_id, parent_task_id
      指回父任务）⇒ 父任务**已经执行过**的 WRITE/EXTERNAL 动作会被子任务
      **再执行一次** ⇒ 判杀+重试 = 重复工单/重复提交。
      ⇒ 修法: 让**整条重试血缘共享同一个幂等命名空间**（取血缘根任务 id）
        ⇒ 子任务的同名同参动作命中父任务那一行 ⇒ 重放 ⇒ 不重复动手脚。

    ⚠️ **三条保守边界**（每条都指向"宁可重复也不漏做"）:
      ① READ 动作**不换命名空间**: 读没有副作用, 重读无害;
        换命名空间会让子任务连"读一次"都省掉 ⇒ 反而可能拿不到新数据。
      ② 开关 `super_agent.watchdog` 关闭 ⇒ **不换**（本批纪律:
        开关关闭时行为与未上线逐字一致）。
      ③ 任务没有血缘 / 谱系断了 / 成环 ⇒ **不换**（见
        `repo.lineage_root_task_id` 的三种 None 情形）。

    ⚠️ 为什么只换**命名空间**而不另开一套"跨任务查重":
      键变了 ⇒ 子任务的命中走的是**既有那条**重放路径（读存储结果、
        不重跑、留一行审计）⇒ 不引入新状态、不改 schema、不加第二套查重口径。
    """
    if level == "READ" or not task_id:
        return task_id
    from app import settings_store

    try:
        if not settings_store.is_switch_enabled("super_agent.watchdog"):
            return task_id
    except Exception:  # noqa: BLE001 - 读不到开关 ⇒ 按"关闭"处理(不换命名空间)
        return task_id
    root = repo.lineage_root_task_id(task_id)
    return root or task_id


@dataclass(frozen=True)
class ActionRequest:
    """一次动作调用的输入。"""

    task_id: str
    tool_name: str
    args: dict = field(default_factory=dict)
    step_index: int = 0
    server_id: str = ""
    declared_risk: object = None
    requested_by: str = ""
    task_status: str = "EXECUTING"
    approved_by: str | None = None
    #: 工具声明绑定的本体动作 id（写类工具必填；空 = 未声明动作）
    action_id: str = ""
    #: 工具声明的 RBAC 权限码（非空时要求在 permissions 中）
    permission: str = ""
    #: 动作审批口径（auto | required；空 = 按风险档）
    approval: str = ""
    #: 调用者持有的权限码集合
    permissions: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActionOutcome:
    """一次动作调用的结果。**每种结果都有对应的 task_actions 行**, 不留无痕路径。

    ⚠️ executed 与 status 是**两件事**, 混用会写出错误的重放逻辑:
      - `executed`  = **本次调用**是否真的跑了执行器
      - `status`     = 该动作**当前**处于什么状态
      于是重放一个已 EXECUTED 的动作时, status="EXECUTED" 而 executed=False。
      曾经把 executed 写成"曾执行过", 结果重放返回 True, 上层据此重复计
      进度 —— 幂等最需要它的地方反而出了错。
    """

    status: str
    executed: bool
    replayed: bool
    needs_approval: bool
    result: str
    reason: str
    level: RiskLevel
    idempotency_key: str
    action_id: int | None = None
    error: str | None = None
    #: 执行后复核结论（ok / mismatch / unverified / skipped；空 = 未复核）
    verification: str = ""


def _dump(text: str) -> str:
    return json.dumps({"text": text}, ensure_ascii=False, default=str)


def _load(blob: str | None) -> str:
    if not blob:
        return ""
    try:
        return (json.loads(blob) or {}).get("text", "")
    except (TypeError, ValueError):
        return ""


# ============================================================
# 任务上下文
# ============================================================


@dataclass(frozen=True)
class ActionContext:
    """一次任务执行期间的动作上下文。

    为什么用 contextvars 而不是模块级全局变量:
      服务端是并发的, 多个请求同时跑任务。全局变量会让 A 任务的动作带上
      B 任务的 task_id —— 审计表直接串行错位, 而每个动作看起来都"成功"。
      ContextVar 在 asyncio 里按 Task 隔离, 这是它唯一正确的用途。
    """

    task_id: str
    step_index: int = 0
    requested_by: str = ""
    task_status: str = "EXECUTING"
    approved_by: str | None = None
    permissions: tuple[str, ...] = ()


_CURRENT: ContextVar[ActionContext | None] = ContextVar("vrstaff_action_context", default=None)

#: ⭐ 动作事件 sink —— 让总线把"刚发生了什么"通知给**总线之外**的观察者。
#:
#: 挂载点: `_record` —— 所有**新写入** action 行的唯一收口点。
#:
#: ⚠️⚠️ 已知边界: **审批重放不经过这里, 因此观察者看不到重放事件。**
#:   审批通过后的执行走 `_resume_after_approval`, 它对**已存在**的动作行
#:   直接调 `repo.finish_action(...)` 改状态, 不再走 _record。
#:   这与前端方案(决策 #8)是一致的: 动作停在 PENDING_APPROVAL 时那条 chat
#:   流**已经结束**, 重放发生在另一次请求(审批定案)里, 流不存在了;
#:   前端靠轮询 /api/approvals 与 /api/tasks 感知结果。
#:   守卫: tests/tasks/test_approval_seam_e2e.py::test_04b_replay_is_invisible_to_the_stream_sink
#:   把这条边界写成了可执行断言 —— 将来若有人让重放也发事件, 该测试会红,
#:   提醒同时更新前端接收方式。
#:
#: 为什么用 contextvars 而不是构造函数注入 / 模块级全局:
#:   一次 SSE 流的 sink 只在那条流期间有效, 且必须能安全地并存多条流。
#:   contextvar 天然是"按执行上下文隔离"的 —— 两条流各设各的, 互不串味,
#:   异常退出时也随上下文一起消失, 不会漏掉 reset。
#:
#: 契约(三条, 缺一不可):
#:   1. 默认 None —— 没有观察者时行为与没有这个功能**完全一致**
#:   2. sink 抛异常绝不能改变动作结局(观察者不该有能力搞坏被观察者)
#:   3. 只在**新写入** action 行时通知; 重放不重复通知,
#:      否则前端会对同一个幂等键收到两条事件
_SINK: ContextVar[Callable[[dict], None] | None] = ContextVar("vrstaff_action_sink", default=None)


@contextmanager
def action_sink(fn: Callable[[dict], None] | None) -> Iterator[None]:
    """在本作用域内把动作事件 sink 绑为 fn。退出时复原。

    典型用法(SSE):
        with action_sink(lambda ev: sse(_sse("action", ev))):
            await run_graph(...)
    """
    token = _SINK.set(fn)
    try:
        yield
    finally:
        _SINK.reset(token)


def _emit(event: dict) -> None:
    """把事件交给 sink。**任何失败都只记日志, 绝不影响动作本身。**

    为什么必须吞异常: sink 是观察者(比如一个已经断开的 SSE 连接)。
    观察者出问题不该让"创建工单"这种已经落账的动作变成 FAILED ——
    那会让用户以为动作没发生, 从而重复发起, 制造真正的重复副作用。
    """
    sink = _SINK.get()
    if sink is None:
        return
    try:
        sink(event)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "[bus] 动作事件 sink 异常, 已忽略(不影响动作落账): %s: %s",
            type(exc).__name__, exc,
        )


@contextmanager
def action_scope(ctx: ActionContext) -> Iterator[None]:
    """在本作用域内把动作上下文绑定为 ctx。退出时复原。"""
    token = _CURRENT.set(ctx)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def current_action_context() -> ActionContext | None:
    return _CURRENT.get()


def require_action_context() -> ActionContext:
    """取当前上下文, 取不到就**立刻报错**。

    ⚠️ 绝不退化成"无上下文也放行"。MCP 工具的 func 拿不到任务上下文,
      说明它被在任务之外被调用了(比如某个老代码路径直接 bind_tools)。
      那时若悄悄放行, 这个动作在 task_actions 里**没有归属**, 事后查不出
      是谁干的 —— 而这正是整套审计要防的那类洞。
    """
    ctx = _CURRENT.get()
    if ctx is None:
        raise RuntimeError(
            "动作上下文未绑定: MCP 工具只能在 action_scope() 内调用。"
            "无上下文执行会留下无归属的副作用, 不允许发生。"
        )
    return ctx


def _approval_expiry(approval_id: int | None) -> str:
    """读回审批单的过期时间。取不到就返回空串(展示字段, 不阻断事件)。

    ⚠️ 不在这里重算 72h: TTL 的唯一真值是建表时写下的那一行, 重算会与
    库里的真实值漂移(配置改了就对不上)。
    """
    if not approval_id:
        return ""
    try:
        row = repo.get_approval(approval_id) or {}
        return row.get("expires_at") or ""
    except Exception:  # noqa: BLE001
        return ""


class ActionBus:
    """所有副作用的唯一收口点。

    典型接线(Slice 5b): 把 mcp_client 的 StructuredTool.func 换成
    ``functools.partial(bus.invoke_as_tool, bus)`` —— 届时 bypass 守卫会
    因为不再存在直连 MCP 的构造点而允许删除那张豁免登记表。
    """

    def __init__(
        self,
        executor: Callable[[str, dict], str],
        *,
        gate: Callable[[str, dict], Any] | None = None,
    ) -> None:
        if not callable(executor):
            raise TypeError("executor 必须是可调用对象 —— 总线自己不碰任何传输层")
        self._executor = executor
        #: 可注入的动作前领域校验闸（默认走 app.agent.validation.action_gate）。
        #: 仅供测试替身使用；生产路径不传 ⇒ 恒走真实契约 + 联锁判定。
        self._gate = gate

    @staticmethod
    def _task_source_of(task_id: str) -> str | None:
        """投机 READ 闸用: 查任务 source。读不到按 None(不拦 —— 查不到
        任务的动作走既有状态闸/风险闸, 投机闸不越权扩大拒绝范围)。"""
        try:
            from app.agent.tasks import repo

            return (repo.get_task(task_id) or {}).get("source")
        except Exception:  # noqa: BLE001 - 查询失败不拦(与上面注释一致)
            return None

    # ------------------------------------------------------------------
    def invoke(self, req: ActionRequest) -> ActionOutcome:
        """执行一次动作。永不抛异常: 失败以 outcome.status 表达。

        ⭐⭐ 2026-12-04: 本方法是**工具计量埋点的唯一收口点**
          （kind='tool' 的 span 在这里写，见 app/observability/tool_span.py）。

          为什么埋在这里，而不是在两个 agent 里各写一份:
            · 两条 ReAct 路径（普通员工 app/agents/employees.py / 研究员
              app/agents/deep_employee.py）与审批恢复路径（app/agent/actions/resume.py）
              **全部**经由本方法 ⇒ **一处**埋点覆盖三条链路
              （在 agent 里埋点 = 两份实现 = 迟早漂）；
            · 这里是**唯一**同时知道「风险档」「实际执行了没有」「执行器耗时」
              「成败」的地方 —— 在 agent 里埋点拿不到风险档,
              在 MCP 客户端埋点拿不到闸门结果。

          ⚠️ 埋点**只读**闸门结果, **不改**任何一道闸的位置或语义
            （app/agents/employees.py / deep_employee.py / diagnostic_budget.py
            一行未动）。
        """
        t_start = time.perf_counter()
        probe: dict[str, Any] = {}
        outcome = self._invoke(req, probe)
        total_ms = (time.perf_counter() - t_start) * 1000.0
        self._write_tool_span(req, outcome, probe, total_ms)
        return outcome

    def _write_tool_span(
        self,
        req: ActionRequest,
        outcome: ActionOutcome,
        probe: dict[str, Any],
        total_ms: float,
    ) -> None:
        """落一条 kind='tool' 的 span。**失败静默** —— 可观测不反噬业务。

        ⚠️ 只记元数据（工具名/耗时/成败/风险档/参数与结果的**长度与类型**/
          是否被预算掐断）—— 参数与结果的**正文一个字都不落库**
          （业务内容会被采集并长期留存）。
        """
        try:
            from app.observability.tool_span import record_tool_span

            # ⚠️⚠️ 这两行**必须**先取成局部变量: 变异注册表有一条锚点
            #   `^                server_id=req\.server_id,$`（"服务端记账漏掉 server_id 赋值",
            #   scripts/dev/verify_e2e_catches_regressions.py）, 它要求**恰好命中 1 次** ——
            #   这里再写一遍同缩进的 `server_id=req.server_id,` 会让它命中 2 次
            #   ⇒ 变异落到哪一处就变成"谁先出现"(不可复现) ⇒ 注册表守卫当场红。
            server_id = req.server_id
            tool_name = req.tool_name
            record_tool_span(
                tool_name=tool_name,
                server_id=server_id,
                risk_level=probe.get("risk_level", ""),
                status=outcome.status,
                ok=outcome.status == STATUS_EXECUTED,
                executed=outcome.executed,
                args=req.args,
                result_text=outcome.result,
                error_type=str(probe.get("error_type", "") or ""),
                exec_ms=float(probe.get("exec_ms", 0.0)),
                total_ms=total_ms,
            )
        except Exception:  # noqa: BLE001 - 计量失败绝不能把动作带崩
            logging.getLogger(__name__).debug(
                "[bus] 工具 span 写入失败, 已忽略", exc_info=True
            )

    def _invoke(self, req: ActionRequest, probe: dict[str, Any]) -> ActionOutcome:
        """闸门 + 执行 + 审计。**顺带**把风险档与执行器耗时写进 probe。

        ⚠️ probe 只是给埋点用的**旁路**: 里面装的全是"已经发生的事实",
          写它**不改变**任何一道闸的判定 —— 闸门逻辑与埋点之前逐字相同。
        """
        level = normalize_risk(req.declared_risk)
        probe["risk_level"] = level.value
        scope_task_id = _idempotency_scope_task_id(req.task_id, level)
        key = idempotency_key_for(
            task_id=scope_task_id,
            step_index=req.step_index,
            tool_name=req.tool_name,
            args=req.args,
        )

        # --- 1. 幂等: 已存在同键动作 → 返回存储结果, 不重跑 ---
        existing = repo.find_action_by_key(key)
        if existing is not None:
            return self._replay(existing, level, key)
        args_blob = json.dumps(req.args or {}, sort_keys=True, ensure_ascii=False, default=str)

        # --- 2. 状态闸 ---
        status = state_machine.normalize_status(req.task_status)
        verdict = state_machine.may_execute(
            req.task_status, level, has_approval=bool(req.approved_by)
        )
        if status is None or status in state_machine.TERMINAL_STATES:
            return self._record(req, level, key, args_blob, STATUS_DENIED, verdict.reason)
        approval_blocked = bool(
            not verdict.allowed
            and requires_approval(level)
            and not req.approved_by
        )
        if not verdict.allowed and not approval_blocked:
            return self._record(req, level, key, args_blob, STATUS_DENIED, verdict.reason)

        # --- 2.5 风险闸(自审批等) ---
        if not approval_blocked:
            gate = evaluate(
                level,
                has_approval=bool(req.approved_by),
                approved_by=req.approved_by,
                requested_by=req.requested_by,
            )
            if not gate.allowed:
                return self._record(req, level, key, args_blob, STATUS_REJECTED, gate.reason)

        # --- 2.6 权限闸（工具声明的 RBAC 权限码必须命中调用者权限集） ---
        if req.permission and req.permission not in tuple(req.permissions or ()):
            return self._record(
                req,
                level,
                key,
                args_blob,
                STATUS_DENIED,
                f"permission:缺少权限 {req.permission}（当前权限: {sorted(req.permissions or ())}）",
            )

        # --- 2.7 动作前领域校验闸（契约规则 + 控制层联锁） ---
        decision = None
        if req.action_id:
            decision = self._domain_gate(req.action_id, req.args)
            if not decision.allowed:
                gate_status = (
                    STATUS_INTERLOCKED
                    if decision.status == "INTERLOCKED"
                    else STATUS_DENIED
                )
                return self._record(req, level, key, args_blob, gate_status, decision.reason)
        elif level != RiskLevel.READ.value:
            # 写类调用必须绑定本体动作 id（缺声明 ⇒ 拒绝，不静默放行）
            return self._record(
                req,
                level,
                key,
                args_blob,
                STATUS_DENIED,
                "domain:missing_action —— 写类工具必须声明本体动作 id",
            )

        # --- 3. 审批判定（风险档 EXTERNAL/DESTRUCTIVE 或动作声明 approval=required） ---
        action_approval = req.approval or (decision.approval if decision is not None else "")
        needs_approval = requires_human_approval(level, action_approval)
        if needs_approval and not req.approved_by:
            reason = (
                verdict.reason
                if approval_blocked
                else f"{level.value} 档/动作要求审批: 等待人工批准"
            )
            return self._record(req, level, key, args_blob, STATUS_PENDING_APPROVAL, reason)
        if needs_approval and req.approved_by and req.approved_by == req.requested_by:
            return self._record(
                req,
                level,
                key,
                args_blob,
                STATUS_REJECTED,
                f"{level.value} 档(动作要求审批)自审批被拒: 发起人与审批人同为 {req.approved_by}",
            )

        # --- 4. 真执行 ---
        # ⭐ 计时只包住**执行器**（= 真正的 MCP 往返）: 闸门与落库的耗时
        #   不该混进"工具耗时"里 —— 那是两笔不同的账。
        t_exec = time.perf_counter()
        try:
            text = self._executor(req.tool_name, dict(req.args or {}))
        except Exception as exc:  # noqa: BLE001 - 降级哲学: 单动作失败不炸整条链
            probe["exec_ms"] = (time.perf_counter() - t_exec) * 1000.0
            probe["error_type"] = type(exc).__name__
            return self._record(
                req,
                level,
                key,
                args_blob,
                STATUS_FAILED,
                f"{type(exc).__name__}: {exc}",
                error=f"{type(exc).__name__}: {exc}",
            )
        probe["exec_ms"] = (time.perf_counter() - t_exec) * 1000.0

        # --- 5. 执行后复核（比对契约 effects 与实际状态，写 verification_events） ---
        post = self._run_post_check(
            req.action_id, req.task_id, req.args, text, record=False
        )
        err = post.get("reason") or None if post.get("verdict") == "mismatch" else None
        outcome = self._record(
            req,
            level,
            key,
            args_blob,
            STATUS_EXECUTED,
            f"已执行 {req.tool_name}",
            result=text,
            error=err,
        )
        return self._attach_verification(outcome, post, req.task_id)

    # ------------------------------------------------------------------
    def _domain_gate(self, action_id: str, args: dict | None):
        """调动作前领域校验闸（异常收敛为拒绝 —— 闸门失败必须 fail-closed）。"""
        from app.agent.validation.action_gate import (
            GateDecision,
            STATUS_DENIED,
            evaluate_action_gate,
        )

        try:
            if self._gate is not None:
                return self._gate(action_id, args or {})
            return evaluate_action_gate(action_id, args or {})
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "[bus] 领域校验闸异常，按拒绝处理: %s: %s", type(exc).__name__, exc
            )
            return GateDecision(
                allowed=False,
                status=STATUS_DENIED,
                reason=f"domain:gate_error:{type(exc).__name__}",
                action_id=action_id,
            )

    def _run_post_check(
        self,
        action_id: str,
        task_id: str,
        params: dict | None,
        result_text: str,
        *,
        record: bool,
        action_row_id: int | None = None,
    ) -> dict:
        try:
            from app.agent.validation import post_check

            return post_check.run_post_check(
                action_id or "",
                action_row_id=action_row_id,
                task_id=task_id if not str(task_id).startswith("conversation:") else "",
                params=params or {},
                result_text=result_text or "",
                record=record,
            )
        except Exception as exc:  # noqa: BLE001 - 复核观测失败不把已执行动作带崩
            logging.getLogger(__name__).warning(
                "[bus] 执行后复核异常，已忽略: %s: %s", type(exc).__name__, exc
            )
            return {"verdict": "unverified", "reason": "", "expected": {}, "actual": {}}

    def _attach_verification(self, outcome: ActionOutcome, post: dict, task_id: str) -> ActionOutcome:
        from dataclasses import replace

        verdict = str(post.get("verdict") or "")
        if verdict and verdict != "skipped" and outcome.action_id is not None:
            try:
                from app.agent.validation import post_check

                post_check.record_verification_event(
                    task_id="" if str(task_id).startswith("conversation:") else task_id,
                    action_id=str(outcome.action_id),
                    expected=post.get("expected") or {},
                    actual=post.get("actual") or {},
                    verdict=verdict,
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).debug(
                    "[bus] 复核事件写入失败，已忽略", exc_info=True
                )
        if verdict == "mismatch" and task_id and not str(task_id).startswith("conversation:"):
            try:
                from app.agent.validation import post_check

                post_check.escalate_task(task_id, str(post.get("reason") or "verification: failed"))
            except Exception:  # noqa: BLE001
                pass
        return replace(outcome, verification=verdict)


    # ------------------------------------------------------------------
    def _record(
        self,
        req: ActionRequest,
        level: RiskLevel,
        key: str,
        args_blob: str,
        status: str,
        reason: str,
        *,
        result: str = "",
        error: str | None = None,
        probe: dict[str, Any] | None = None,
    ) -> ActionOutcome:
        """落一行审计并返回 outcome。撞唯一约束 = 并发已做, 退回读。

        ⭐ 2026-12-17 S6: 被闸门拦下的行（DENIED/INTERLOCKED/REJECTED）必须把**原因**
          落进 `error` —— 否则账本只写"被拒"不写"为什么被拒"，
          审核者与评估守门器都无法区分"领域约束拒绝 / 权限不足 / 联锁激活 / 自审批被拒"
          （拦截不可见等于拦截不存在）。
        """
        if error is None and status in (
            STATUS_DENIED,
            STATUS_INTERLOCKED,
            STATUS_REJECTED,
        ):
            error = reason
        try:
            action_id = repo.insert_action(
                task_id=req.task_id,
                step_index=req.step_index,
                server_id=req.server_id,
                tool_name=req.tool_name,
                args_json=args_blob,
                risk_level=level.value,
                status=status,
                idempotency_key=key,
                result_json=_dump(result),
                error=error,
            )
        except dbx.IntegrityError:
            # 并发: 有人在我们 find 之后、insert 之前写下了同键的一行。
            # 这不是异常情况, 是"已经做过了"的正常信号。
            # ⚠️ 切片 5.3: 异常类型换成适配层的 dbx.IntegrityError ——
            #   它按 SQLSTATE 分类（唯一冲突 23505 → IntegrityError）,
            #   与 sqlite3 时代的 except 子句语义**逐字一致**。
            existing = repo.find_action_by_key(key)
            if existing is not None:
                return self._replay(existing, level, key, probe)
            raise  # noqa: B904 - 真查不到就说明不是幂等冲突, 必须暴露

        # 审批单必须**自动**建。交给调用方"记得去建"的话, 一定会出现
        # "动作等人批、审批中心里却看不到它"的漏接 —— 而那种漏接不报错。
        approval_id: int | None = None
        if status == STATUS_PENDING_APPROVAL:
            # ⚠️ 建单结果**不能丢**: approval_id 与 expires_at 只有这里拿得到,
            #   而 SSE 的 approval_required 事件要把它们下发给前端(用户据此
            #   知道"这道审批有 72 小时窗口")。丢掉返回值 = 事件少两个字段,
            #   且不报错 —— 前端只会静默少显示一个过期时间。
            #
            # ⭐ S2 · C1 (SPEC orchestration-review-fix-spec): 建单 + 任务挂起
            #   合并为**同一事务**(create_approval_and_suspend_task), 且纳入
            #   try —— 此前 create_approval 在 try 外, 失败异常从 _record 穿透
            #   invoke 的「永不抛异常」契约; 与 CAS 又是两个独立事务, 建单后
            #   崩溃会留下"动作等人批、任务却没挂起"的半态。失败路径把动作行
            #   收敛为 FAILED 并吞异常(契约: 失败以 outcome 表达)。
            #   任务不在 EXECUTING(如纯数据态演练)时 CAS 落空(suspended=False)
            #   不是错误, 与旧 best-effort 语义逐字一致。
            try:
                approval_id, _suspended = repo.create_approval_and_suspend_task(
                    req.task_id,
                    action_id,
                    requested_by=req.requested_by,
                    reason=f"{req.tool_name}({level.value}) 等待审批: {reason}",
                )
            except Exception as exc:  # noqa: BLE001 - 契约优先: 失败以 outcome 表达
                err = f"审批单创建失败: {type(exc).__name__}: {exc}"
                logging.getLogger(__name__).warning(
                    "[bus] 动作 %s 建审批单失败, 收敛为 FAILED: %s", action_id, err
                )
                try:
                    repo.finish_action(action_id, STATUS_FAILED, error=err)
                except Exception:  # noqa: BLE001 - 收尾失败也不能打断契约
                    pass
                return ActionOutcome(
                    status=STATUS_FAILED,
                    executed=False,
                    replayed=False,
                    needs_approval=False,
                    result="",
                    reason=err,
                    level=level,
                    idempotency_key=key,
                    action_id=action_id,
                    error=err,
                )

        # ── 通知外部观察者(SSE / 审计 UI)─────────────────────────────
        #   放在审批单创建与任务挂起**之后**: 只有当"动作真的停在等人批"
        #   且"任务真的进了 WAITING_APPROVAL"之后, 才值得让前端弹提示。
        #   放前面会让前端先收到请求、再收到状态已变的重复信号。
        _emit(
            {
                "task_id": req.task_id,
                "action_id": action_id,
                "step_index": req.step_index,
                "server_id": req.server_id,
                "tool_name": req.tool_name,
                # args 原样带上: 脱敏/截断是**观察者**的责任(api/chat.py 的
                # _args_preview), 总线只负责如实转交。放总线里做反而会让
                # "谁决定脱敏"变成一个隐式约定。
                "args": req.args or {},
                "risk_level": level.value,
                "status": status,
                "idempotency_key": key,
                "requested_by": req.requested_by,
                # 仅待审批时有意义(其余档位这两个键为 None / 空串)。
                # 读回一次审批行拿 expires_at —— 建表时写下的 72h TTL 只在
                # 这一行里, 重新算一遍会与库里的真实值漂移。
                "approval_id": approval_id,
                "approval_expires_at": _approval_expiry(approval_id),
            }
        )

        return ActionOutcome(
            status=status,
            executed=status == STATUS_EXECUTED,
            replayed=False,
            needs_approval=status == STATUS_PENDING_APPROVAL,
            result=result,
            reason=reason,
            level=level,
            idempotency_key=key,
            action_id=action_id,
            error=error,
        )

    def _replay(
        self,
        row: dict,
        level: RiskLevel,
        key: str,
        probe: dict[str, Any] | None = None,
    ) -> ActionOutcome:
        stored = row.get("status") or STATUS_FAILED
        if stored == STATUS_PENDING_APPROVAL:
            return self._resume_after_approval(row, level, key, probe)
        return ActionOutcome(
            status=stored,
            # executed 恒为 False: 本次调用**没有**跑执行器。status 仍如实
            # 报出 stored, 两者不能混。
            executed=False,
            replayed=True,
            needs_approval=stored == STATUS_PENDING_APPROVAL,
            result=_load(row.get("result_json")),
            reason=f"命中幂等键, 返回已存储结果(status={stored}); 未重复执行",
            level=level,
            idempotency_key=key,
            action_id=row.get("id"),
            error=row.get("error"),
        )

    def _resume_after_approval(
        self,
        row: dict,
        level: RiskLevel,
        key: str,
        probe: dict[str, Any] | None = None,
    ) -> ActionOutcome:
        """审批闭环: 重放时先读审批状态, 批过了才真正执行。

        ⚠️ 没有这一步, 审批就是死路: 第一次调用落 PENDING_APPROVAL 并记了
        幂等键, 审批通过后再调一次走的是重放分支。若重放只是"返回存储结果",
        动作永远停在待审批 —— 而表里每一步看起来都正常, 任务却永远完不成。

        ⚠️ 批过之后还要先 claim 再执行: 同一个幂等键可能被并发调用多次,
        大家都会看到"已批准"。行已存在、不会撞唯一约束, 幂等键在这里救不了
        场, 必须靠行状态迁移来仲裁。
        """
        action_id = row.get("id")
        # ⚠️ 动作行必有主键 (AUTOINCREMENT), assert 收拢 Any | None 的类型面
        assert action_id is not None, "动作行必有主键 id"
        # ⚠️ 重放路径此前不查任务状态: 任务已进终态(CANCELLED/FAILED)后,
        #   已批准的 PENDING_APPROVAL 行重放仍会 claim 并执行 —— 终态闸
        #   (invoke 第 2 步)只护非重放路径, 这里必须补上同一道闸。
        task = repo.get_task(row.get("task_id") or "")
        if task is not None and (task.get("status") or "") in state_machine.TERMINAL_STATES:
            repo.finish_action(
                action_id,
                STATUS_REJECTED,
                error=f"任务已终态({task.get('status')}), 不再执行该动作",
            )
            return ActionOutcome(
                status=STATUS_REJECTED,
                executed=False,
                replayed=True,
                needs_approval=False,
                result="",
                reason=f"任务已终态({task.get('status')}), 已批准的动作不再执行",
                level=level,
                idempotency_key=key,
                action_id=action_id,
            )
        approval = repo.find_pending_approval_by_action(action_id)
        if approval is None:
            return ActionOutcome(
                status=STATUS_DENIED,
                executed=False,
                replayed=True,
                needs_approval=False,
                result="",
                reason="找不到对应的审批单, 按未获批处理(查不到批过就当没批过)",
                level=level,
                idempotency_key=key,
                action_id=action_id,
            )

        st = approval.get("status")
        if st == repo.APPROVAL_PENDING:
            return ActionOutcome(
                status=STATUS_PENDING_APPROVAL,
                executed=False,
                replayed=True,
                needs_approval=True,
                result="",
                reason=f"审批状态={st}, 动作仍在等人批",
                level=level,
                idempotency_key=key,
                action_id=action_id,
            )
        if st == repo.APPROVAL_EXPIRED:
            # ⭐ 2026-12-16 评审修复: 过期审批**不可能再获批** (decide_approval 对
            #   过期直接返回 expired) —— 此前与 pending 同分支 ⇒ 动作行永久停在
            #   PENDING_APPROVAL 且向模型宣称"等人工批准后自动继续"。过期 = 未获批,
            #   与"审批被拒"同类: 收敛为 REJECTED。
            repo.finish_action(
                action_id, STATUS_REJECTED, error="审批已过期(超时未决), 按未获批处理"
            )
            return ActionOutcome(
                status=STATUS_REJECTED,
                executed=False,
                replayed=True,
                needs_approval=False,
                result="",
                reason="审批已过期(超时未决), 按未获批处理",
                level=level,
                idempotency_key=key,
                action_id=action_id,
            )
        if st == repo.APPROVAL_REJECTED:
            repo.finish_action(
                action_id, STATUS_REJECTED, error=approval.get("decision_note") or "审批被拒"
            )
            return ActionOutcome(
                status=STATUS_REJECTED,
                executed=False,
                replayed=True,
                needs_approval=False,
                result="",
                reason=f"审批被拒: {approval.get('decision_note') or '(无理由)'}",
                level=level,
                idempotency_key=key,
                action_id=action_id,
            )

        if not repo.claim_pending_action(action_id):
            fresh = repo.get_action(action_id) or {}
            return ActionOutcome(
                status=fresh.get("status") or STATUS_EXECUTING,
                executed=False,
                replayed=True,
                needs_approval=False,
                result=_load(fresh.get("result_json")),
                reason="另一个调用已认领该动作, 本次不重复执行",
                level=level,
                idempotency_key=key,
                action_id=action_id,
            )

        # 审批人身份回写动作行: task_approvals 只在审批中心可见, 动作账本的
        # approved_by 恒空会让"谁批的"在审计主表上断档(评估守卫 G1 也会误报)。
        repo.mark_action_approved(
            action_id,
            approved_by=approval.get("decided_by") or "",
            approved_at=approval.get("decided_at") or "",
        )

        try:
            args = json.loads(row.get("args_json") or "{}")
        except (TypeError, ValueError):
            args = {}

        # --- 审批恢复重查领域校验闸（防 TOCTOU：等待期间状态可能已变） ---
        tool_name = row.get("tool_name") or ""
        contract_action = self._contract_action_for_tool(tool_name)
        if contract_action:
            decision = self._domain_gate(contract_action, args)
            if not decision.allowed:
                fail_status = (
                    STATUS_INTERLOCKED
                    if decision.status == "INTERLOCKED"
                    else STATUS_DENIED
                )
                repo.finish_action(action_id, fail_status, error=decision.reason)
                return ActionOutcome(
                    status=fail_status,
                    executed=False,
                    replayed=True,
                    needs_approval=False,
                    result="",
                    reason=f"审批恢复重查领域校验闸拒绝: {decision.reason}",
                    level=level,
                    idempotency_key=key,
                    action_id=action_id,
                    error=decision.reason,
                )

        # ⚠️ 审批通过后的**真执行**同样是一次 MCP 往返 ⇒ 同样要计时
        #   （这条路径的写操作往往最慢: 它要落库、要等下游）。
        t_exec = time.perf_counter()
        try:
            text = self._executor(tool_name, args)
        except Exception as exc:  # noqa: BLE001
            if probe is not None:
                probe["exec_ms"] = (time.perf_counter() - t_exec) * 1000.0
                probe["error_type"] = type(exc).__name__
            err = f"{type(exc).__name__}: {exc}"
            repo.finish_action(action_id, STATUS_FAILED, error=err)
            return ActionOutcome(
                status=STATUS_FAILED,
                executed=False,
                replayed=True,
                needs_approval=False,
                result="",
                reason=f"审批通过后执行失败: {err}",
                level=level,
                idempotency_key=key,
                action_id=action_id,
                error=err,
            )
        post = self._run_post_check(
            contract_action, row.get("task_id") or "", args, text, record=False
        )
        post_error = post.get("reason") if post.get("verdict") == "mismatch" else None
        repo.finish_action(action_id, STATUS_EXECUTED, result_json=_dump(text), error=post_error)
        if probe is not None:
            probe["exec_ms"] = (time.perf_counter() - t_exec) * 1000.0
        outcome = ActionOutcome(
            status=STATUS_EXECUTED,
            executed=True,
            replayed=True,
            needs_approval=False,
            result=text,
            reason=f"审批({approval.get('decided_by')})通过后执行",
            level=level,
            idempotency_key=key,
            action_id=action_id,
            error=post_error,
        )
        return self._attach_verification(outcome, post, row.get("task_id") or "")

    def _contract_action_for_tool(self, tool_name: str) -> str:
        """由工具名解析其声明的本体动作 id（审批恢复重查用）。"""
        try:
            from app.packs.runtime import get_active_pack

            pack = get_active_pack()
        except Exception:  # noqa: BLE001
            return ""
        for srv in getattr(pack, "mcp_servers", ()) or ():
            tmap = getattr(srv, "tool_map", {}) or {}
            decl = tmap.get(tool_name)
            if decl is None:
                for name, d in tmap.items():
                    if tool_name == name or tool_name.endswith(f"_{name}"):
                        decl = d
                        break
            if decl is not None:
                return str(getattr(decl, "action", "") or "")
        return ""


def render_outcome(out: ActionOutcome) -> str:
    """把 outcome 渲染成给 LLM 看的文本。

    ⚠️ 待审批与被拒必须**说清是哪一种**。都写成"没执行"的话, 模型下一次
    很可能换个参数再试一次不可逆动作 —— 它看不出"等一下人批就行"和
    "这条路被封了"的区别。
    """
    if out.status == STATUS_EXECUTED:
        return out.result
    if out.status == STATUS_PENDING_APPROVAL:
        return f"[动作待审批] {out.reason}（任务已挂起, 等人工批准后自动继续）"
    if out.status == STATUS_INTERLOCKED:
        return f"[动作未执行·联锁拒绝] {out.reason}"
    if out.status in (STATUS_REJECTED, STATUS_DENIED):
        return f"[动作未执行·被拒] {out.reason}"
    if out.status == STATUS_FAILED:
        return f"[动作失败] {out.error or out.reason}"
    return out.result or out.reason


def _self_check() -> None:  # pragma: no cover - 手工自检
    """不依赖 pytest/conftest 的独立自检。临时库, 不碰生产。"""
    import tempfile
    from pathlib import Path

    seen: list[tuple] = []

    def _executor(tool, args):
        seen.append((tool, dict(args)))
        return "created-42"

    with tempfile.TemporaryDirectory(prefix="vrstaff_bus_selfcheck_") as tmp:
        with repo.using_db(str(Path(tmp) / "bus.db")):
            repo.ensure_schema()
            bus = ActionBus(executor=_executor)
            tid = repo.create_task(
                title="t", employee_id="emp_selfcheck", source="manual", created_by="u1"
            )
            # ⭐ 显式标注参数类型: 裸 dict 字面量推断 dict[str, object],
            #   **base 展开进 ActionRequest 时 mypy 报 arg-type (8-AI)
            base: dict[str, Any] = {
                "task_id": tid,
                "step_index": 0,
                "server_id": "ext_hr",
                "tool_name": "create_ticket",
                "requested_by": "u1",
                "task_status": "EXECUTING",
            }

            def _req(amount, risk, approved_by=None):
                # ⚠️ 每个场景必须用**不同的 args**: 幂等键含 args, 同参数的
                #    第二个调用会命中重放, 根本走不到审批/拒绝分支 —— 这条
                #    自检一开始就是这么写错的(22 个测试全绿、自检全红)。
                return ActionRequest(
                    args={"amount": amount},
                    declared_risk=risk,
                    approved_by=approved_by,
                    **base,
                )

            a = bus.invoke(_req(100, "READ"))
            b = bus.invoke(_req(100, "READ"))
            assert a.executed and not b.executed and b.replayed, (a, b)
            assert len(seen) == 1, f"执行器被调 {len(seen)} 次, 幂等失效"
            assert b.result == "created-42", b.result

            c = bus.invoke(_req(200, "DESTRUCTIVE"))
            assert c.needs_approval and not c.executed, c
            d = bus.invoke(_req(300, "DESTRUCTIVE", approved_by="u1"))
            assert d.status == STATUS_REJECTED, f"自审批竟然通过了: {d}"

            e = bus.invoke(_req(400, "READ", approved_by="boss"))
            assert e.executed, e

            assert len(repo.list_actions(tid)) == 4, "审计行数不对"
    print("OK: 幂等重放 / 双闸 / 自审批拦截 / 审计完整性 全部通过")


if __name__ == "__main__":  # pragma: no cover
    import sys

    try:
        _self_check()
    except AssertionError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
