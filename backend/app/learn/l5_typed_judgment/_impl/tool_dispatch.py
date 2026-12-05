"""
================================================================
模块名: learn/l5_typed_judgment/_impl/tool_dispatch.py
作用: 工具调用调度 — Choice 选工具 + Choice 填闭集参数 + stated Noul 省略
级别: L5 结构化判定 (判定层自足副本 · 切入点 5)

对应 SPEC: 工具唯一来源约定 (教学包内: _impl/tool_catalog.py)
对应面试题: Function Calling 与"判定式调度"的取舍;为什么参数要能省略
对比课程: L5.04 (调度演示)

设计思路:
  1. ⭐ 判定模型**不支持 Function Calling** (官方能力表明确列为不支持)。
     所以这里不是"让模型输出 tool_calls", 而是把工具调用**拆成判定问题**:
       第 1 问: 该用哪个工具?   (Choice, options = registry 全部工具描述)
       第 2 组: 该工具的每个闭集参数取哪个值? (Choice) + 用户是否提到了它? (Noul)
     工具描述是"选项说明"本身, 这正是 Choice 擅长的事。
  2. 为什么必须是**两次**请求而不是一次?
     → System One 的问题之间互相独立, 你没法先知道选了什么工具再问它的参数
        —— 选项集合取决于第一次的答案。这是官方明确认可的"真实依赖"场景。
     → 拆开还有一个好处: 每次请求的问题数远低于 16 的建议上限。
  3. ⭐ `stated` Noul 是闭集参数调度最容易漏掉的一环。
     假设 ask_code 的 repo_scope 是 Choice(all/current), 用户只说了
     "帮我看看代码", 没提范围。没有 stated 问的话, Choice 无论如何都必须
     挑一个值, 而且会挑得很自信 (这是模型的义务, 不是它的错)。
     加一个配套 Noul「用户是否提到了检索范围?」, 答 no 就**省略该参数**,
     让函数默认值生效 —— 答案里保留"用户没说"的真实状态。
  4. call confidence 取**所有参与判定的最小值**, 不相乘。
     → 任何一个参数错了整个调用就废, 所以要看最弱的一环;
        相乘会随参数个数机械下降, 与实际质量脱钩 (工具一多就永远低分)。
  5. 工具描述从工具目录取 (约定 #13), 本模块只补签名表达不出来的
     "这个参数是什么意思"—— 签名里的 str 默认值说明不了"用户说'本季度'
     到底对应哪个窗口"。
     ⭐ 教学包自足: 工具目录是 _impl/tool_catalog.py (本包内的副本),
     不 import 产品侧的 app/agents/tools/registry.py —— 那个模块会随
     产品重构被删, 而判定层已整体搬进教学包。

LangChain/LangGraph 抽象映射:
  - Dispatcher → 与 supervisor.py 的 bind_tools 路径同一件事 ("决定调谁"),
    区别是本模块产出 typed 判定 (choice + noul), 而 bind_tools 产出 tool_calls
  - Dispatcher.__call__ → 像一条 ToolNode 的替代路径: 失败返回空 ToolCall,
    调用方据此回落到 bind_tools

运行方式:
  python -m app.learn.l5_typed_judgment.l5_04_tool_dispatch   # L5.04 演示

================================================================
"""

from __future__ import annotations

import logging
import typing
from dataclasses import dataclass, field
from typing import Any, Literal, get_args, get_origin

from app.learn.l5_typed_judgment._impl.config import settings
from app.learn.l5_typed_judgment._impl.decision_client import get_decision_client
from app.learn.l5_typed_judgment._impl.primitives import Choice, Noul
from app.learn.l5_typed_judgment._impl.thresholds import (
    TOOL_DISPATCH_MIN_CONFIDENCE,
    TOOL_DISPATCH_STATED_MIN,
)

logger = logging.getLogger(__name__)

QID_TOOL = "__tool__"

# ============================================================
# 只读工具白名单 — 有状态/终止语义的工具不进判定调度
# ============================================================
#   conclude_tool   : 终止诊断流程并给出结论, 有副作用
#   ask_user_tool   : 会挂起图 (interrupt), 有副作用
#   give_up_tool    : 终止流程
#   query_db_tool   : 写查询意图, 误判代价高, 暂不自动化
# 判定调度只对"读了不会出事"的工具做预测。
READ_ONLY_TOOLS: frozenset[str] = frozenset({
    "search_code_tool",
    "read_file_tool",
    "search_kb_tool",
    "search_log_tool",
})


# ============================================================
# 闭集参数 spec — 签名表达不出来的那部分知识
# ============================================================

@dataclass
class ArgSpec:
    """一个闭集参数的调度说明"""

    options: dict[str, str]          # 选项值 → 选项说明 (key 必须是函数能接受的值)
    question: str                    # 问的是"想法"而非"参数名", 匹配才准
    stated: str                      # Noul: 用户是否提到了这个参数


# 当前只读工具里唯一的真闭集参数
ARG_SPECS: dict[str, dict[str, ArgSpec]] = {
    "search_code_tool": {
        "repo_scope": ArgSpec(
            options={
                "all": "在所有代码仓库里搜索 (用户没有限定范围时的默认含义)",
                "current": "只在当前正在处理的这个仓库里搜索 (用户明确说\"当前/这个项目\")",
            },
            question="用户想要在所有代码仓库里搜索, 还是只在当前这个仓库里搜索?",
            stated="用户是否说明了代码检索的范围 (比如\"全部仓库\"或\"当前项目\")?",
        ),
    },
    "search_log_tool": {
        "time_window": ArgSpec(
            options={
                "1h": "最近一小时",
                "24h": "最近一天",
                "7d": "最近七天",
                "30d": "最近三十天",
            },
            question="用户想看多长时间范围内的日志?",
            stated="用户是否说明了要看多长时间范围的日志?",
        ),
    },
}


# ============================================================
# 签名自动检测 (工具将来声明了 Literal 就能自动纳管)
# ============================================================


def extract_closed_sets(fn) -> dict[str, tuple[str, Any]]:
    """
    从函数签名里找出闭集参数, 分成三种形状。

    返回 {参数名: (shape, 取值集合)}, shape ∈ {choice, set, flag}。
    非闭集参数 (str / int / 无默认自由文本) 不在结果里 —— 它们留函数默认值。

    价值在于: 工具作者一旦把 repo_scope: str 改成 Literal["all", "current"],
    本模块自动纳管, 不必再写 ArgSpec。
    """
    out: dict[str, tuple[str, Any]] = {}
    try:
        hints = typing.get_type_hints(fn)
    except Exception:
        return out

    for name, hint in hints.items():
        origin = get_origin(hint)

        # list[Literal[...]] → set (多选)
        if origin in (list, set, frozenset, tuple):
            (inner,) = get_args(hint) or (None,)
            if get_origin(inner) is Literal:
                out[name] = ("set", get_args(inner))
            continue

        if origin is Literal:
            out[name] = ("choice", get_args(hint))
            continue

        if hint is bool:
            out[name] = ("flag", [True, False])
    return out


def _merged_closed_sets(tool_name: str, fn) -> dict[str, tuple[str, Any]]:
    """签名自动检测的结果与手写 ArgSpec 合并 (ArgSpec 优先)"""
    out = extract_closed_sets(fn) if fn is not None else {}
    for name, spec in ARG_SPECS.get(tool_name, {}).items():
        out[name] = ("choice", list(spec.options))
    return out


# ============================================================
# Dispatcher
# ============================================================


@dataclass
class ToolCall:
    """一次调度预测的结果"""

    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    tool_probability: float = 0.0
    omitted: list[str] = field(default_factory=list)
    detail: dict[str, float] = field(default_factory=dict)

    @property
    def trusted(self) -> bool:
        return bool(self.tool) and self.confidence >= TOOL_DISPATCH_MIN_CONFIDENCE

    def __str__(self) -> str:
        args = ", ".join(f"{k}={v!r}" for k, v in self.arguments.items())
        return f"{self.tool}({args}) confidence={self.confidence:.2f}"


class Dispatcher:
    """
    把自然语言命令映射到 registry 里的工具调用。

    两次请求:
      1. __tool__ Choice   —— 选工具
      2. 该工具的 arg Choice + stated Noul —— 填参数 (依赖第 1 步的结果)
    """

    def __init__(self, tool_descriptions: list[dict], fn_lookup: dict | None = None):
        """
        参数:
            tool_descriptions: get_registry() 的可读描述 [{name, description}]
            fn_lookup: {name: callable} 用于签名自动检测; 缺省则只用手写 ArgSpec
        """
        self.tools = {
            d["name"]: d.get("description", "")
            for d in tool_descriptions
            if d["name"] in READ_ONLY_TOOLS
        }
        self._fn_lookup = fn_lookup or {}
        self._arg_questions_cache: dict[str, dict[str, dict]] = {}

    # ---------- 问题构造 ----------

    def tool_question(self) -> dict:
        if not self.tools:
            raise ValueError("只读工具白名单为空, 无法构造调度问题")
        return Choice("用户想让这个助手做什么? 请选择最匹配的一个工具。", self.tools)

    def arg_questions(self, tool: str) -> dict[str, dict]:
        """构造该工具的参数问题 (带缓存 —— 同一工具的命令不重复构造)"""
        if tool in self._arg_questions_cache:
            return self._arg_questions_cache[tool]

        fn = self._fn_lookup.get(tool)
        closed = _merged_closed_sets(tool, fn)
        questions: dict[str, dict] = {}
        for name in closed:
            spec = ARG_SPECS.get(tool, {}).get(name)
            if spec is not None:
                questions[name] = Choice(spec.question, spec.options)
                questions[f"{name}?"] = Noul(spec.stated)
            else:
                # 签名里声明了 Literal 但还没写 spec: 退化成"是否提到了"一问
                questions[f"{name}?"] = Noul(f"用户是否明确指定了 {name} 这个参数?")

        self._arg_questions_cache[tool] = questions
        return questions

    # ---------- 执行 ----------

    def __call__(self, command: str, client=None) -> ToolCall:
        """
        预测工具调用。**从不抛异常** —— 失败返回空 ToolCall(trusted=False),
        调用方据此回落到 supervisor 的 bind_tools 路径。
        """
        cli = client or get_decision_client()

        # ---- 第 1 步: 选工具 ----
        picked = cli.ask(command, {QID_TOOL: self.tool_question()}, purpose="tool_dispatch")
        if picked is None:
            return ToolCall()
        tool = picked.choice(QID_TOOL)
        if tool is None or not isinstance(tool, str) or tool not in self.tools:
            logger.info("[tool_dispatch] 工具选择越界或不可用: %r", tool)
            return ToolCall()

        tool_conf = picked.confidence(QID_TOOL) or 0.0
        tool_prob = picked.probabilities(QID_TOOL).get(tool, 0.0)

        # ---- 第 2 步: 填参数 ----
        questions = self.arg_questions(tool)
        confidences: list[float] = [tool_conf]

        arguments: dict[str, Any] = {}
        omitted: list[str] = []
        detail: dict[str, float] = {}

        if questions:
            filled = cli.ask(command, questions, purpose="tool_dispatch")
            if filled is not None:
                for name in list(questions):
                    if name.endswith("?"):
                        continue
                    stated = filled.noul(f"{name}?")
                    if stated is None or stated < TOOL_DISPATCH_STATED_MIN:
                        # 用户没提到 → 省略, 让函数默认值生效
                        omitted.append(name)
                        continue
                    value = filled.choice(name)
                    if value is None:
                        omitted.append(name)
                        continue
                    arguments[name] = value
                    confidences.append(filled.confidence(name) or 0.0)
                    detail[name] = filled.probabilities(name).get(value, 0.0)

        return ToolCall(
            tool=tool,
            arguments=arguments,
            # 取最弱的一环, 不相乘 (见设计思路 4)
            confidence=round(min(confidences), 4) if confidences else 0.0,
            tool_probability=tool_prob,
            omitted=omitted,
            detail=detail,
        )


# ============================================================
# Public API
# ============================================================


def build_dispatcher() -> Dispatcher:
    """
    从工具目录构造调度器 —— 工具描述与函数签名都取自唯一来源,
    本模块不硬编码工具清单 (约定 #13)。

    ⭐ 教学包自足: 来源是本包的 _impl/tool_catalog.py, 而不是产品侧的
    app/agents/tools/registry.py (后者会随产品重构被删除)。
    """
    from app.learn.l5_typed_judgment._impl.tool_catalog import describe_registry, get_registry

    descriptions = describe_registry(include_mcp=False)
    fn_lookup = {}
    for t in get_registry(include_mcp=False):
        fn = getattr(t, "func", None) or getattr(t, "_run", None)
        if callable(fn):
            fn_lookup[t.name] = fn
    return Dispatcher(descriptions, fn_lookup)


def is_enabled() -> bool:
    """判定式工具调度是否生效。

    ⭐ 判定层未上线 (纯观测/纯开销项): 建议**不参与任何决策**, 开启后每轮
    supervisor 多 2 次 HTTP(选工具 + 填参数)。子开关默认关, 且被 config
    构造期硬闸一并挡住 —— 阈值回填前不可能真的跑起来。
    阈值回填后本标注必须撤掉。
    """
    return bool(settings.JUDGMENT_ENABLED and settings.JUDGMENT_TOOL_DISPATCH_ENABLED)


def suggest(command: str) -> ToolCall | None:
    """
    建议一次工具调用。开关关闭或判定模型缺席时返回 None,
    调用方回落到 supervisor 现有的 bind_tools 路径。
    """
    if not is_enabled():
        return None
    try:
        call = build_dispatcher()(command)
    except Exception as e:
        logger.warning("[tool_dispatch] 调度失败, 回落 bind_tools: %s: %s", type(e).__name__, e)
        return None
    return call if call.tool else None
