"""
============================================================
模块名: diagnostic_budget.py
作用: 诊断取证循环的**墙钟预算**（N 轮上限 + T 单轮上限 + 总预算）与超限终态文案
级别: L0 工业基线（与 app/agents/retrieval_truth.py 同级）
对应约定: AGENTS.md 关键约定 #14（降级必须吭声）/ #14.1.1（状态字段不许撒谎）

------------------------------------------------------------
为什么要有这个模块（2026-11-23 · 浏览器级「180 秒无追问」的第二根因）
------------------------------------------------------------
上一批修的是「**弱证据冒充命中**」⇒ 图挂不起来 ⇒ 前端空等 180 秒。
本批修的是**另一根因**：就算检索判定正确，诊断取证循环本身也可能
**永远不返回** —— 于是前端同样只能空等到 180 秒超时。

  · 轮数上限 N：`recursion_limit = max_rounds*2+3`（每轮=模型节点+工具节点）
    **只管轮数，不管时间**。而 LangGraph 的节点超时策略
    (`_internal/_timeout.py`) **只支持 async 节点**（同步 Python 无法安全取消），
    而诊断走的是**同步** `agent.invoke` ⇒ 框架层给不了时间闸。
  · 单次 LLM 调用最坏耗时：`LLM_TIMEOUT=60s` × `LLM_MAX_RETRIES=2` ⇒
    **一次挂死的模型调用就能吃掉 180 秒**（正好是前端的等待窗口）。
    生产 agent_traces 里 llm span 的 max = 61538ms —— 单次调用 61 秒是**实测发生过**的。

⇒ 所以必须自己管一道**墙钟闸**：轮数、单轮、总预算三道，任意一道到点
  就**立刻**返回终态，而不是继续挂着。

⭐ 三道闸的分工（别混）：
  · N（轮数）—— 防"无限取证"，是**语义**约束（工具调用次数）。
  · T（单轮）—— 防"单轮挂死"，是**单步**约束（一轮 = 模型决策 + 其触发的工具调用）。
  · 总预算 —— 防"每轮都不致命但轮数多/每轮都慢"的累积拖垮，
    它是**整场诊断**的墙钟上限，也是最终的前端安全垫。

⚠️ 为什么用「线程 + join(timeout)」而不是 LangGraph 的节点超时：
  框架的 timeout 策略只对 async 节点有效；同步节点无法被安全取消。
  这里把**被测调用**放进一个 daemon 线程，主线程 `join(timeout)`：
  · 到点 ⇒ 主线程抛 `DiagnosticBudgetExceeded` ⇒ 立刻返回终态（用户不等）；
  · 被放弃的线程继续跑完（LLM 侧还有自己的 request_timeout 兜底），
    它**不会**阻塞进程退出（daemon=True），也不会改写已返回的答案。
  ⚠️ 代价（已知风险）：被放弃的那次调用**不会**计入熔断失败计数
    （熔断在 chat_invoke 里，而异常发生在被放弃的线程里）——
    所以"反复超时"不会自动打开熔断，兜底完全依赖本模块的闸。

⭐ 终态文案纪律（与 app/agents/retrieval_truth.py 同族但**不是**同一件事）：
  · 必须**如实说「本轮没有定位到根因」**，不许写成「已完成 / 成功 / 已解决」——
    把"没定位到"说成"已完成"是**撒谎**（AGENTS.md §27：状态字段不许撒谎）。
  · ⚠️⚠️ 文案**不许**含 safety 的转人工关键词
    （"联系运维" / "联系IT服务台" / "建议联系" / "无法解决" / "未找到"，
    见 app/agents/safety.py::TRANSFER_KEYWORDS）——
    这里是"如实告知取证进度"，不是"回答不上来"，
    不该顺手把对话推向转人工（否则用户刚补完信息又被踢走）。
  · 必须给出**下一步**（补充哪些现场信息），否则用户只能干瞪眼。
"""

from __future__ import annotations

import contextvars
import logging
import threading
import time
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel

from app.utils.llm import MeteredChatModel, MeteredRunnable

logger = logging.getLogger(__name__)

# ============================================================
# 超限类型（终态的原因分类）
# ============================================================

#: 取证轮数用满（N）
KIND_ROUNDS = "rounds"
#: 单轮墙钟超时（T）
KIND_ROUND = "round"
#: 整场诊断墙钟超时（总预算）
KIND_TOTAL = "total"


class DiagnosticBudgetExceeded(RuntimeError):
    """诊断超出墙钟预算 —— 这是**终态**，不是崩溃。

    ⚠️ 为什么是 RuntimeError 的子类而不是自定义 BaseException：
      LangGraph 的节点异常**原样向上传播**（探针实测：模型节点抛的
      RuntimeError 会原样冒到 `agent.invoke` 的调用方），
      所以本异常从模型节点/工具节点抛出后，能被
      `DiagnosticAgent._diagnose_loop` 的 except 精确收口。
    """

    def __init__(self, kind: str, *, limit: float, detail: str = "") -> None:
        self.kind = kind
        self.limit = limit
        self.detail = detail
        super().__init__(f"诊断预算超限({kind}): {detail or limit}")


# ============================================================
# 预算账本
# ============================================================


class DiagnosticBudget:
    """诊断取证的墙钟账本（纯逻辑，不碰 LLM，便于逐项断言）。

    三个额度:
        max_rounds  —— N: 取证轮数上限（一轮 = 一次模型决策 + 其触发的工具调用）
        round_limit —— T: 单轮墙钟上限（秒）
        total_limit —— 整场诊断墙钟上限（秒）

    ⭐ 为什么"轮数"按**工具轮**计而不是按**工具调用**计：
      模型一轮里可以并行发多个工具调用（LangGraph 的 ToolNode 会逐个执行），
      按调用数计会把"一轮查三个文件"算成三轮 ⇒ 轮数上限形同虚设。
      所以轮数由**模型节点**在看到 tool_calls 时记账（见 `note_tool_round`）。
    """

    def __init__(
        self,
        *,
        max_rounds: int,
        round_limit: float,
        total_limit: float,
        clock: Any = time.monotonic,
    ) -> None:
        self.max_rounds = int(max_rounds)
        self.round_limit = float(round_limit)
        self.total_limit = float(total_limit)
        self._clock = clock
        self._started = clock()
        self._round_deadline: float | None = None
        #: 已经**开始**的取证轮数（模型请求了工具才记一轮）
        self.rounds_started = 0
        #: 模型调用次数（含最后那次收尾）
        self.model_calls = 0
        #: 本轮是否已经记过工具轮（同一轮里多个工具只算一轮）
        self._round_counted = False
        #: ⭐ 已记录的超限（"违约"）。见 `record_breach` 的说明。
        self._breach: DiagnosticBudgetExceeded | None = None

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def start(self) -> None:
        """诊断开始（重置总预算起点与计数）。

        ⚠️ 必须在**真正开始取证时**调，而不是构造时 ——
        构造与调用之间可能隔着排队/上游耗时，把那段算进预算里
        会让预算**天然缩水**（用户还没开始等就被判超时）。
        """
        self._started = self._clock()
        self._round_deadline = None
        self.rounds_started = 0
        self.model_calls = 0
        self._round_counted = False
        self._breach = None

    # ------------------------------------------------------------------
    # 额度计算
    # ------------------------------------------------------------------

    @property
    def elapsed(self) -> float:
        return self._clock() - self._started

    def _remaining(self) -> tuple[float, str]:
        """返回 (还能等多少秒, 到点是哪种超限)。"""
        now = self._clock()
        total_left = (self._started + self.total_limit) - now
        if self._round_deadline is None:
            return (total_left, KIND_TOTAL)
        round_left = self._round_deadline - now
        if round_left <= total_left:
            return (round_left, KIND_ROUND)
        return (total_left, KIND_TOTAL)

    def remaining(self) -> float:
        return max(0.0, self._remaining()[0])

    # ------------------------------------------------------------------
    # 记账
    # ------------------------------------------------------------------

    def begin_round(self) -> None:
        """一次模型调用 = 一个取证轮的开始（重置单轮计时）。"""
        # ⭐⭐ 先看有没有"已记录的违约"——
        #   上一轮的工具超了预算 ⇒ 这一轮**根本不该开始**。
        #   为什么不在工具里直接抛：LangGraph 的 ToolNode 默认
        #   `handle_tool_errors=_default_handle_tool_errors` ⇒ **工具异常会被吞掉**
        #   并变成一条错误消息喂回模型 ⇒ 模型接着调下一个工具，
        #   循环直到轮数上限才停 ⇒ 用户等的是"N 轮"而不是"一轮超时"，
        #   而且报出来的原因也是错的（"轮数用满"而不是"单轮超时"）。
        #   ⇒ 工具侧只**记录**违约，模型侧（begin_round）**抛出**违约。
        self.check_breach()
        self.model_calls += 1
        self._round_counted = False
        # ⚠️ 这里**只**看总预算: 上一轮的单轮 deadline 可能已经过了,
        #   拿它一起判会把"上一轮超时"误报成"总预算用尽"。
        total_left = (self._started + self.total_limit) - self._clock()
        if total_left <= 0:
            raise DiagnosticBudgetExceeded(
                KIND_TOTAL, limit=self.total_limit, detail="总预算用尽"
            )
        self._round_deadline = self._clock() + self.round_limit

    # ------------------------------------------------------------------
    # 违约登记（工具超时的专用通道）
    # ------------------------------------------------------------------

    @property
    def breach(self) -> DiagnosticBudgetExceeded | None:
        """已登记的超限（没有则 None）。"""
        return self._breach

    def record_breach(self, exc: DiagnosticBudgetExceeded) -> None:
        """登记一次超限（**先到先得**，后来的不覆盖先到的）。"""
        if self._breach is None:
            self._breach = exc

    def check_breach(self) -> None:
        """已登记超限 ⇒ 抛出去（终止整场诊断）。"""
        if self._breach is not None:
            raise self._breach

    def note_tool_round(self) -> None:
        """模型请求了工具 ⇒ 开始一轮取证。

        ⚠️ 记账与"轮数上限"判定都在这里，且**先判后记**：
          判定放在记账之前 ⇒ 越界时 `rounds_started` 停在 max_rounds，
          终态文案里显示的 "8 / 8" 才是真的（不是 "9 / 8"）。
        """
        if self._round_counted:
            return
        self._round_counted = True
        if self.rounds_started >= self.max_rounds:
            raise DiagnosticBudgetExceeded(
                KIND_ROUNDS, limit=self.max_rounds, detail="取证轮数用满"
            )
        self.rounds_started += 1

    # ------------------------------------------------------------------
    # 有界调用
    # ------------------------------------------------------------------

    def call(self, fn: Any, args: tuple = (), kwargs: dict | None = None, *, label: str = "") -> Any:
        """在预算内执行 `fn(*args, **kwargs)`；到点抛 `DiagnosticBudgetExceeded`。

        ⚠️ 为什么必须换线程：LangGraph 的节点超时只对 async 节点有效，
          同步节点无法被安全取消（langgraph/_internal/_timeout.py 明写）。
          ⇒ 只能"放弃"而不是"取消"：主线程到点就走，被放弃的线程
          由 daemon 标记保证不阻塞进程退出。
        ⚠️ `contextvars.copy_context()`：新线程默认**拿不到**当前 contextvar，
          而 llm span 的 run_id/thread_id/db_path 全在 contextvar 里
          ⇒ 不复制的话，诊断的 llm span 会掉进"本地 run"里（大盘对不上账）。
        """
        kwargs = kwargs or {}
        timeout, kind = self._remaining()
        if timeout <= 0:
            raise DiagnosticBudgetExceeded(
                kind, limit=self.round_limit if kind == KIND_ROUND else self.total_limit,
                detail=label or kind,
            )

        box: dict[str, Any] = {}
        ctx = contextvars.copy_context()

        def _runner() -> None:
            try:
                box["value"] = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - 原样转交给调用方
                box["error"] = exc

        worker = threading.Thread(
            target=ctx.run,
            args=(_runner,),
            daemon=True,
            name=f"diagnostic-budget-{label or 'call'}",
        )
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            logger.warning(
                "[diagnostic-budget] %s 超过预算(%.1fs, kind=%s) ⇒ 放弃并返回终态",
                label or "调用",
                timeout,
                kind,
            )
            raise DiagnosticBudgetExceeded(
                kind,
                limit=self.round_limit if kind == KIND_ROUND else self.total_limit,
                detail=label or kind,
            )
        if "error" in box:
            raise box["error"]
        return box.get("value")


# ============================================================
# 计量壳的对偶: 预算壳
# ============================================================


# ============================================================
# 共用别名（2026-12-03 · 员工侧 ReAct 循环也用同一套闸门）
# ============================================================
# ⭐ 模块名 `diagnostic_budget` 是**历史叫法**：它最早只服务"诊断取证"，
#   现在**员工侧的 deepagents ReAct 循环**（deep_employee.py）也用同一套闸门 ——
#   闸门只有一套，行为才有单一真相源（两套预算实现 = 两套口径 = 迟早漂）。
#   别名是**加法**：原名与诊断侧代码、守卫一字未动。
AgentBudget = DiagnosticBudget
AgentBudgetExceeded = DiagnosticBudgetExceeded


class BudgetedRunnable(MeteredRunnable):
    """在**计量壳**之上再加一道墙钟预算（bind_tools 之后拿到的是 Runnable）。

    ⚠️ 必须是 Runnable 子类: create_react_agent 会把
      `prompt | model` 组合成 RunnableSequence，普通的裸对象不支持运算符。

    ⭐⭐ 为什么**继承** MeteredRunnable 而不是自己再写一份:
      计量壳里已经有一整套东西（chat_invoke 出口 / llm span / 熔断 / 限流 /
      回调抑制）。平行再写一份 = **两份计量实现** = 迟早漂移。
      ⇒ 这里只加"掐表"这一件事，其余全部**继承**。

    ⭐⭐ 轮数记账**必须**放在这里（而不是只放在 BudgetedChatModel._generate）：
      create_react_agent 走的是 `model.bind_tools(tools)` 那条路
      ⇒ 图里跑的是**绑定后的 Runnable**，`_generate` 根本不会被调用。
      只在 `_generate` 记账的话，轮数上限在真实链路里**形同虚设**
      （单测能过、生产不生效 —— 最坏的一类假绿）。
    """

    def __init__(self, inner: Any, budget: DiagnosticBudget, node: str = "") -> None:
        super().__init__(inner, node=node)
        self.budget = budget

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        self.budget.begin_round()
        # ⚠️ 先把父类实现**取出来**再放进线程: 零参 super() 在 lambda 里
        #   既不被 mypy 接受, 也不如"先取引用"直观。
        parent_invoke = super().invoke
        response = self.budget.call(
            lambda: parent_invoke(input, config, **kwargs),
            label="model",
        )
        # 模型请求了工具 ⇒ 这一轮取证开始（轮数记账在模型侧，不在工具侧 ——
        # 一轮里可能并行发多个工具调用，按调用数记会把轮数算虚）。
        if getattr(response, "tool_calls", None):
            self.budget.note_tool_round()
        return response


class BudgetedChatModel(MeteredChatModel):
    """在**计量壳**之上再加一道墙钟预算（与 app/utils/llm.py::MeteredChatModel 同族）。

    ⭐ 与计量壳的差别：计量壳只**记账**（llm span），预算壳**掐表**——
      到点就把这次调用从用户的等待里摘掉，返回终态。

    ⭐⭐ 继承计量壳（而不是平行实现）⇒ 出口、span、熔断、限流**一行没少**，
      只是多了一道墙钟闸；也不会出现"两份计量实现"。
    """

    budget: Any = None

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        # ⭐ 先开一轮（掐表从**这一次模型决策**开始算）——
        #   上一轮的单轮预算不累积到这一轮。
        #   ⚠️ 这条路径只在"模型没绑工具"时才会走到（诊断总是绑工具 ⇒
        #     实际走的是 BudgetedRunnable.invoke）；两处都记, 免得
        #     "单测走 _generate 绿了、生产走 Runnable 记账失效"。
        self.budget.begin_round()
        parent_generate = super()._generate
        result = self.budget.call(
            lambda: parent_generate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            ),
            label="model",
        )
        # 模型请求了工具 ⇒ 这一轮取证开始。
        message = result.generations[0].message if result.generations else None
        if getattr(message, "tool_calls", None):
            self.budget.note_tool_round()
        return result

    def bind_tools(self, tools, **kwargs):
        # 父类返回 MeteredRunnable（计量壳）⇒ 这里再包一层预算壳。
        metered = super().bind_tools(tools, **kwargs)
        return BudgetedRunnable(metered, budget=self.budget, node=self.node)


def build_budgeted_model(inner: Any, budget: DiagnosticBudget, node: str = "") -> Any:
    """把真实模型包进预算壳（返回 BaseChatModel 实例）。

    ⚠️ `inner` 传**裸模型**（不是计量壳）—— 预算壳已经**继承**了计量壳，
      再套一层会记两次 llm span（计量壳内部就会调 chat_invoke）。
    """
    return BudgetedChatModel(inner=inner, budget=budget, node=node)


def build_budgeted_tool(tool: Any, budget: DiagnosticBudget) -> Any:
    """把一个诊断工具包进预算里（同名同 schema，只有执行被加了闸）。

    ⚠️ 为什么必须包工具：单轮 = 模型决策 + 工具执行。
      只给模型加闸的话，**工具挂死**（Milvus/Neo4j 不可达）那一轮照样吊死 ——
      而那正是"单轮耗时上限"要防的东西。
    ⚠️ 为什么用 `StructuredTool.from_function` 而不是自己写 BaseTool 子类：
      BaseTool 是 pydantic 模型，`args_schema`/`name`/`description` 都是受校验字段；
      from_function 能直接沿用原工具的 args_schema ⇒ 模型看到的工具签名**逐字不变**
      （工具签名变了 ⇒ 模型行为变了 ⇒ 这就不是"加个闸"而是"改产品"）。
    """
    name = getattr(tool, "name", "")
    if not isinstance(name, str) or not name:
        name = "diagnostic_tool"
    description = getattr(tool, "description", "")
    if not isinstance(description, str):
        description = ""
    args_schema = getattr(tool, "args_schema", None)
    # ⚠️ 只认**真的** args_schema(BaseModel 子类或 dict):
    #   测试替身(MagicMock)的 .args_schema 是个 MagicMock 实例,
    #   直接透传会让 StructuredTool 的校验器抛 TypeError ——
    #   症状是"构造诊断 agent 就炸", 与预算毫无关系, 极难定位。
    if not (
        isinstance(args_schema, dict)
        or (isinstance(args_schema, type) and issubclass(args_schema, BaseModel))
    ):
        args_schema = None

    def _call(**kwargs: Any) -> Any:
        try:
            return budget.call(
                lambda: tool.invoke(kwargs),
                label=name,
            )
        except DiagnosticBudgetExceeded as exc:
            # ⚠️⚠️ 这里**不能**把异常抛出去: LangGraph 的 ToolNode 默认会
            #   吞掉工具异常(handle_tool_errors 默认 callable)并把它变成一条
            #   错误消息喂回模型 ⇒ 模型接着调下一个工具 ⇒ 循环到轮数上限才停,
            #   报出来的原因还是错的("轮数用满"而不是"单轮超时")。
            #   ⇒ 工具侧只**登记**违约, 由下一次模型调用(begin_round)抛出。
            budget.record_breach(exc)
            return f"[取证中止] 工具「{name}」超过时间预算，本轮取证到此为止。"

    return StructuredTool.from_function(
        func=_call,
        name=name,
        description=description,
        args_schema=args_schema,
        infer_schema=False,
    )


# ============================================================
# 超限终态文案（唯一真相源）
# ============================================================


def log_budget_exceeded(log: logging.Logger, exc: DiagnosticBudgetExceeded) -> None:
    """把「取证预算超限」记成**一行** warning（可观测性唯一出处）。

    ⚠️⚠️ 文案纪律（守卫逐条验，见 tests/agents/test_hitl_observability_guard.py）：
      · **只许**出现「kind」与「限额值」—— 不许出现用户输入 / 答案正文 /
        文档内容 / 文件名 / 任何业务内容（日志会被采集进监控系统并长期留存）。
      · **不许**含 safety 的 TRANSFER_KEYWORDS 五词 —— 否则运维在日志里搜
        "未找到"会看到一堆假转人工信号。
      · 三种 kind（rounds / round / total）**必须能一眼分开**：
        它们对应完全不同的处置（轮数用尽 ⇒ 让用户补信息；单轮超时 ⇒ 上游慢；
        总预算用尽 ⇒ 该拆任务）。
      · **在哪一处打的**由 logger 的名字给出（调用方传自己模块的 logger）。
    """
    log.warning(
        "[diagnostic-budget] 预算超限 kind=%s limit=%s",
        exc.kind,
        f"{exc.limit:g}",
    )
#: 现场信息清单（终态文案里给用户的"下一步"）
_EVIDENCE_CHECKLIST = (
    "1. 完整报错信息与堆栈（原始文本，不要转述）\n"
    "2. 故障发生时间点（精确到分钟）与受影响的接口/服务名\n"
    "3. 相关日志片段（含时间、级别、trace id）\n"
    "4. 可定位标识: 案件号 / 保单号 / 工单号 / 错误码 / 接口路径"
)


def _fmt_seconds(value: float) -> str:
    """秒数的展示口径（30.0 → "30"；0.3 → "0.3"）。

    ⚠️ 不用 `:.0f`：亚秒级的预算会被显示成 "0 秒" —— 用户看到
    "单轮取证耗时超过 0 秒"会以为系统在胡说。
    """
    return f"{float(value):g}"


def budget_terminal_notice(
    kind: str,
    *,
    rounds_started: int,
    max_rounds: int,
    round_limit: float,
    total_limit: float,
) -> str:
    """超限时给用户看的**终态**文案（纯函数，便于逐字断言）。

    ⚠️⚠️ 三条硬纪律（守卫会逐条验）：
      1. **必须说"本轮没有定位到根因"** —— 不许写成"已完成/成功/已解决"。
      2. **不许含 safety 的转人工关键词** —— 这里是"如实告知取证进度"，
         不是"回答不上来"，不该把对话推向转人工。
      3. **必须给出下一步**（补充哪些现场信息）—— 否则用户只能干瞪眼。
    """
    reason = {
        KIND_ROUNDS: f"取证轮数用满（上限 {max_rounds} 轮）",
        KIND_ROUND: f"单轮取证耗时超过 {_fmt_seconds(round_limit)} 秒",
        KIND_TOTAL: f"整场取证耗时超过 {_fmt_seconds(total_limit)} 秒",
    }.get(kind, "取证预算用尽")
    return (
        "## 诊断未完成（本轮没有定位到根因）\n\n"
        f"自动取证因「{reason}」停止，"
        "**本轮没有定位到根因**，因此不给出定位结论。\n\n"
        f"- 取证轮次: {rounds_started} / {max_rounds}\n"
        f"- 单轮时间上限: {_fmt_seconds(round_limit)} 秒\n"
        f"- 整场时间上限: {_fmt_seconds(total_limit)} 秒\n\n"
        "请补充下面的现场信息，我再继续定位:\n"
        f"{_EVIDENCE_CHECKLIST}\n\n"
        "补充后我会重新进入取证循环。"
    )


if __name__ == "__main__":  # pragma: no cover - 手工自检
    for _kind in (KIND_ROUNDS, KIND_ROUND, KIND_TOTAL):
        print(budget_terminal_notice(
            _kind,
            rounds_started=8,
            max_rounds=8,
            round_limit=30.0,
            total_limit=75.0,
        ))
        print("-" * 60)
