"""
============================================================
QA 独立守卫：普通员工路径（employees.py::_run_tool_loop）的
ReAct 循环护栏 —— C2 批次
============================================================

⛔ 本文件**只写测试**, 不改实现（employees.py / config.py /
   employee_prompt.py 都不动）。

────────────────────────────────────────────────────────────
为什么要有这一份（背景，全部是实测不是推断）
────────────────────────────────────────────────────────────
· 普通员工路径 `_run_tool_loop`（employees.py:560-633）在 C2 之前
  **没有墙钟预算**：只有步数上限 `MAX_TOOL_STEPS = 8`（:421/:600），
  模型调用 `chat_invoke(llm_with_tools, messages)`（:604）无单次超时，
  MCP 写操作工具默认超时 300s（app/retrieval/mcp_client.py:407）
  ⇒ 最坏 8 × (模型 60s + 工具 300s) ＝ 一次请求拖几十分钟。
· 步数用满 ⇒ `raise RuntimeError`（:631-633）⇒ 上层把任务判 FAILED
  ⇒ 用户只看到「服务暂时不可用」。
· 幂等键 = sha256(task_id | step_index | tool_name | args)
  （app/actions/bus.py:69-90）⇒ **跨步重试 = 另一把键 = 真执行**
  ⇒ 所以预算**不能**掐断在途的写动作，只能"不再启动新动作"。

────────────────────────────────────────────────────────────
本守卫钉的四条不变式（效果级为主，结构级只作补充）
────────────────────────────────────────────────────────────
效果级① 预算耗尽时**不再启动新的工具动作**（不是"把在途动作杀掉"）
效果级② 步数用满 ⇒ **返回降级答案而不是抛异常**；答案正文含**前置**的
        降级说明；降级记录能区分「轮数用满」与「墙钟超限」
效果级③ 模型调用挂死时会被预算掐断（不是无限等）
效果级④ 写操作在途时**不被掐断**，且幂等键不变（不产生重复写）
结构级  额度配置**取值被 AST 求值判定**（不是文本子串）+ 预算检查在
        工具调用**之前** + 步数用满不再抛异常

⚠️ 为什么结构级只作补充（上一批实测踩到的坑，别再踩）：
  结构级守卫**认不出「数值被改大」** —— 用 AST 查「键存在/调用存在」的
  守卫，把 recursion_limit 19 改成 9999 照样绿（只查键在不在）；
  把 max_rounds 改大也绿（"MAX_TOOL_STEPS" 是字符串出现判定，方法里的
  **注释**就能满足）。⇒ 限额取值必须**求值判定**。
  而"预算到底有没有生效"只能靠**效果级**用例证明。

⚠️ 断言窗口纪律（上一批踩到的第二个坑）：
  效果级用例的窗口必须是「**挂死开始 → 收口**」，不是「整条函数的耗时」
  ⇒ 冷启动/导入成本会被误判成"挂死没被掐断"（上一批那条用例单独跑红、
  跟在别的用例后跑绿）。本文件**不用 sleep 猜窗口**，而是把预算额度
  压到亚秒级（探针预算），窗口由额度本身决定。

⚠️ 为什么用"子类化真实预算内核"而不是鸭子类型 stub：
  实现侧调用的方法名/调用顺序还没定 ⇒ stub 会在实现换了个方法名时
  **静默通过**（假绿）。子类化真实内核可以：
    ① 保留真实 API（实现调什么方法都还在）；
    ② 只压额度（20s/45s → 0.4s/1.2s ⇒ 测试秒级完成）；
    ③ isinstance 检查照样成立。
  找不到预算内核时**直接判失败**（不 skip）：找不到 = 没实现，不是"不适用"。
"""

from __future__ import annotations

import ast
import os
import re
import sys
import time
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# ── 断言用的常量 ────────────────────────────────────────────────
#: 降级说明的**逐字**标记。与 app/agents/employee_prompt.py 的
#: render_budget_degraded_notice() 产出的文案同源（研究员路径已在用）⇒
#: 普通员工路径必须复用同一份提示，不能自己另写一套（否则用户看到两种
#: 说法，排查者也要认两套文案）。
_NOTICE_MARK = "说明：工具调用未完成"

#: 假模型在"单趟作答"路径上返回的正文。用它做锚点，断言降级说明
#: **前置**在正文之前（设计口径：说明必须在答案正文里，且前置）。
_SINGLE_PASS_BODY = "这是单趟作答正文"

#: 额度类配置项的名字判定。必须是"轮数/总时长"+"额度"两段都有，
#: 否则会把 NEO4J_QUERY_BUDGET / MILVUS_QUERY_BUDGET 这类检索预算
#: 误当成员工侧循环预算。
_BUDGET_NAME_RE = re.compile(
    r"(?i)(ROUND|TOTAL|LOOP).*(TIMEOUT|LIMIT|BUDGET)|(TIMEOUT|LIMIT|BUDGET).*(ROUND|TOTAL|LOOP)"
)

#: "额度查询"的名字白名单 —— 问"还剩多少"的那一下。
#: ⚠️ 为什么单列一份：`budget.call(...)` / `budget.start()` / `note_tool_round()`
#:   也是预算相关调用，但它们**不**回答"还剩多少" ⇒ 用它们判顺序会假绿。
_BALANCE_NAMES = {
    "remaining",
    "breach",
    "check_breach",
    "can_start",
    "has_budget",
    "exhausted",
    "left",
    "available",
    "afford",
    "allow",
}

#: 预算内核上的"动作"类调用 —— 判"额度查询"时要排除它们。
#: ⚠️ `check_breach` **不在**这里：它问的是"有没有已登记的超限" ⇒ 算查询。
_BUDGET_ACTION_NAMES = {
    "call",
    "start",
    "begin_round",
    "note_tool_round",
    "record_breach",
}


def _is_balance_query(name: str, receiver: str = "") -> bool:
    """这个调用名算不算"额度查询"。

    ⚠️ 两条教训（都是探针挖出来的洞，2026-12-04）：
      ① 用"名字里含 budget 就算"的启发式，会把 `log_budget_exceeded(...)`
         （**记录**超限，不是查询额度）算进去 ⇒ 顺序检查永远能找到"一个
         额度查询"⇒ 守卫假绿。
      ② 收紧到"名字含 budget"还不够：`self._budget_degradation(exc)`
         （**生成**降级记录）同样会被算进去。
      ⇒ 启发式必须再加一条：**调用要挂在预算对象上**（receiver 名含 budget）。
    """
    if not name:
        return False
    lowered = name.lower()
    if lowered in _BUDGET_ACTION_NAMES:
        return False
    if lowered.startswith("log"):
        return False
    if name in _BALANCE_NAMES:
        return True
    return "budget" in lowered and "budget" in receiver.lower()


# ── 被测对象的小工具 ────────────────────────────────────────────
def _state(**over):
    base = {
        "messages": [HumanMessage(content="帮我建个工单")],
        "task_id": "task_toolloop",
        "current_employee": "it_support",
        "user_id": "u1",
        "status": "EXECUTING",
        "entities": [],
        "permitted_doc_ids": [],
    }
    base.update(over)
    return base


class _BoundLLM:
    """绑了工具的假模型：每次都**要工具**。

    ⭐ 为什么要单独一个类（而不是同一个对象里用第几次调用来区分）：
      工具循环走的是 `get_llm().bind_tools(tools)`，单趟作答走的是
      `get_llm()` 本身 ⇒ 两者是**两个不同的对象** ⇒ 用 `bind_tools` 返回
      一个独立对象，就能把"循环里要工具"与"降级后的单趟作答"分开控制，
      不用猜第几次调用是哪个用途（实现换调用顺序也不会把测试带歪）。

    ⭐ `calls_per_round` 为什么重要：模型一轮里可以**并行**发多个工具调用
      ⇒ 第一个工具跑完时预算可能已经到期 ⇒ **第二个工具还该不该启动？**
      这正是"每个工具调用之前查剩余预算"这条不变式的**唯一**咬合点
      （如果只在模型调用前查预算，这一轮里的第二个工具照样会启动）。
    """

    def __init__(self, tool_name: str, args: dict, calls_per_round: int = 1):
        self.tool_name = tool_name
        self.args = args
        self.calls_per_round = calls_per_round
        self.invocations = 0
        #: >0 ⇒ 这次模型调用挂死（用来验"挂死被掐断"）
        self.hang_seconds = 0.0

    def bind_tools(self, _tools):
        return self

    def invoke(self, _messages, **_kwargs):
        self.invocations += 1
        if self.hang_seconds:
            time.sleep(self.hang_seconds)
        tool_calls = []
        for i in range(self.calls_per_round):
            args = dict(self.args)
            args["x"] = self.args.get("x", 1) + i
            tool_calls.append(
                {
                    "name": self.tool_name,
                    "args": args,
                    "id": f"c{self.invocations}_{i}",
                }
            )
        return AIMessage(content="", tool_calls=tool_calls)


class _FakeLLM:
    """`get_llm()` 的替身。

    · `bind_tools(...)` ⇒ 返回**要工具**的模型（工具循环路径）
    · 裸 `invoke(...)`  ⇒ 返回单趟作答正文（降级后的兜底路径）
    """

    def __init__(self, tool_name: str, args: dict, final_content: str, calls_per_round: int = 1):
        self.bound = _BoundLLM(tool_name, args, calls_per_round=calls_per_round)
        self.final_content = final_content
        self.single_pass_calls = 0
        self.bound_tools = None

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self.bound

    def invoke(self, _messages, **_kwargs):
        self.single_pass_calls += 1
        return AIMessage(content=self.final_content)


def _probe_tool(seen: list, name: str = "probe_tool", sleep: float = 0.0):
    """记录 (启动时刻, 完成时刻, step_index, task_id, 幂等键) 的假工具。

    ⚠️ 幂等键用**真函数** `idempotency_key_for` 算 —— 断言"键没变"必须
    对着真的那把键算，自己拼一个字符串比等于没比。
    """
    from app.actions.bus import idempotency_key_for, require_action_context

    def _call(x: int = 0):
        ctx = require_action_context()
        started = time.monotonic()
        if sleep:
            time.sleep(sleep)
        key = idempotency_key_for(
            task_id=ctx.task_id,
            step_index=ctx.step_index,
            tool_name=name,
            args={"x": x},
        )
        seen.append(
            {
                "started_at": started,
                "finished_at": time.monotonic(),
                "step_index": ctx.step_index,
                "task_id": ctx.task_id,
                "key": key,
                "args": {"x": x},
            }
        )
        return "ok-result"

    return StructuredTool.from_function(func=_call, name=name, description="probe")


# ── 探针预算（把额度压到亚秒级；不猜实现的方法名）──────────────
def _employees_src() -> str:
    from app.agents import employees

    return Path(employees.__file__).read_text(encoding="utf-8")


def _root_name(node: ast.AST) -> str | None:
    """取属性链最底下的变量名（`settings.X` → "settings"）。"""
    cur = node
    while isinstance(cur, ast.Attribute):
        cur = cur.value
    return cur.id if isinstance(cur, ast.Name) else None


def _ast_budget_refs() -> list[tuple[str, str]]:
    """扫 employees.py，找出所有**可能的**预算内核 (模块名, 类名)。

    三条来源都要覆盖，因为实现可能：
      · 函数内 import（`from app.agents.diagnostic_budget import AgentBudget`）
      · 模块级 import（`from ... import AgentBudget` 写在文件头）
      · `import x.y.budget as b` 后 `b.SomeBudget(...)`

    ⚠️ 必须排除**异常类**（`AgentBudgetExceeded` / `*Exceeded` / `*Error`）：
      它们也带 "Budget" 字样，但压额度对它们没意义 ⇒ 压上去会直接抛
      TypeError（构造函数签名不同）。
    """
    tree = ast.parse(_employees_src())
    refs: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if "budget" in alias.name.lower() and not _is_exception_name(alias.name):
                    refs.append((node.module, alias.name))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and "budget" in func.attr.lower():
                root = _root_name(func.value)
                if root:
                    refs.append((root, func.attr))
    return refs


def _is_exception_name(name: str) -> bool:
    """名字看起来是不是异常类。"""
    lowered = name.lower()
    return lowered.endswith(("exceeded", "error", "exception"))


def _resolve_module(name: str):
    import importlib

    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    try:
        return importlib.import_module(name)
    except Exception:
        return None


def _budget_candidates() -> list[tuple[object, str]]:
    """找出 employees.py 会用到的预算内核（去重 + 排除异常类）。"""
    cands: list[tuple[object, str]] = []
    try:
        import app.agents.diagnostic_budget as db
    except Exception:
        db = None
    if db is not None:
        for name in ("AgentBudget", "DiagnosticBudget"):
            if _is_budget_class(getattr(db, name, None)):
                cands.append((db, name))
    try:
        from app.agents import employees as emp

        for name in ("AgentBudget", "DiagnosticBudget"):
            if _is_budget_class(getattr(emp, name, None)):
                cands.append((emp, name))
    except Exception:
        pass
    for mod_name, attr in _ast_budget_refs():
        mod = _resolve_module(mod_name)
        if mod is not None and _is_budget_class(getattr(mod, attr, None)):
            cands.append((mod, attr))

    seen: set[tuple[int, str]] = set()
    out: list[tuple[object, str]] = []
    for mod, name in cands:
        key = (id(mod), name)
        if key in seen:
            continue
        seen.add(key)
        out.append((mod, name))
    return out


def _is_budget_class(obj) -> bool:
    """是不是"预算内核"（类 + 不是异常类）。"""
    if not isinstance(obj, type):
        return False
    if issubclass(obj, BaseException):
        return False
    return True


def _probe_budget_class(real, *, round_limit: float, total_limit: float, max_rounds: int = 8):
    """子类化真实预算内核，只压额度 —— 保留真实 API 与 isinstance 语义。

    ⚠️ 为什么记 `_qa_original`：同一个测试里可能装**两次**探针预算
      （两个场景各装一次）⇒ 第二次会子类化第一次的探针类 ⇒ 第一次的额度
      会把第二次的覆盖掉（参数被外层 `__init__` 重写）⇒ 第二个场景的额度
      静默失效 ⇒ 用例测的其实是第一个场景的额度（假绿）。记原始类即可绕开。
    """
    base = getattr(real, "_qa_original", real)

    class _ProbeBudget(base):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            kwargs["round_limit"] = round_limit
            kwargs["total_limit"] = total_limit
            kwargs.setdefault("max_rounds", max_rounds)
            super().__init__(*args, **kwargs)

    _ProbeBudget.__name__ = "ProbeBudget"
    _ProbeBudget._qa_original = base
    return _ProbeBudget


def _install_probe_budget(monkeypatch, *, round_limit: float, total_limit: float, max_rounds: int = 8):
    """把实现侧用的预算内核换成探针预算（额度压到亚秒级）。

    找不到预算内核 ⇒ **判失败**（不 skip）：找不到 = C2 还没实现这条不变式，
    属于"未覆盖"，不属于"不适用"。
    """
    cands = _budget_candidates()
    if not cands:
        pytest.fail(
            "employees.py 里找不到预算内核（AST 扫不到名字含 Budget 的类/导入）—— "
            "普通员工路径的墙钟预算还没实现。守卫不能在这种状态下变绿。"
        )
    patched = []
    for mod, name in cands:
        real = getattr(mod, name)
        monkeypatch.setattr(
            mod,
            name,
            _probe_budget_class(
                real, round_limit=round_limit, total_limit=total_limit, max_rounds=max_rounds
            ),
        )
        patched.append(f"{getattr(mod, '__name__', mod)}.{name}")
    return patched


def _shrink_budget_settings(monkeypatch, *, round_limit: float, total_limit: float) -> list[str]:
    """把配置里的额度也压到亚秒级。

    为什么连配置一起压：实现可能**不**走预算内核、而是自己从 settings 读
    一个 deadline。只压内核不压配置 ⇒ 测试要等真实的 20s/45s。
    """
    from app.config import settings

    changed: list[str] = []
    for name in dir(settings):
        if not name.isupper() or not _BUDGET_NAME_RE.search(name):
            continue
        value = getattr(settings, name, None)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            continue
        target = round_limit if "ROUND" in name else total_limit
        monkeypatch.setattr(settings, name, target)
        changed.append(f"{name}: {value} → {target}")
    return changed


# ── 夹具 ────────────────────────────────────────────────────────
@pytest.fixture
def tool_env(tmp_db_path, monkeypatch):
    """与 tests/graph/test_employee_tools.py 同一套环境（同一路径、同一夹具语义）。"""
    from app.tasks import repo

    repo.ensure_schema()

    from app.agents import employees as emp

    monkeypatch.setattr(
        emp,
        "grounded_retrieve",
        lambda question, linked_entities=None, top_k=None, *, permitted_doc_ids=None,
        user_id=None, user_roles=None: {
            "merged": [], "context_text": "条文", "has_results": True,
            "is_high_risk": False, "vector_results": [], "bm25_results": [],
            "graph_results": [], "weknora_results": [], "reranked": False,
        },
    )
    return emp


def _run_loop(
    emp,
    monkeypatch,
    *,
    tool_sleep: float = 0.0,
    round_limit: float = 30.0,
    total_limit: float = 300.0,
    hang_model: float = 0.0,
    tool_name: str = "probe_tool",
    tool_args: dict | None = None,
    calls_per_round: int = 1,
):
    """跑一次员工节点的工具循环路径，返回 (out, seen, elapsed, fake, t0)。"""
    seen: list = []
    args = tool_args if tool_args is not None else {"x": 1}
    tool = _probe_tool(seen, name=tool_name, sleep=tool_sleep)
    monkeypatch.setattr(emp, "_mcp_tools_for_employee", lambda _eid: [tool])
    _install_probe_budget(
        monkeypatch, round_limit=round_limit, total_limit=total_limit
    )
    _shrink_budget_settings(monkeypatch, round_limit=round_limit, total_limit=total_limit)
    fake = _FakeLLM(tool_name, args, _SINGLE_PASS_BODY, calls_per_round=calls_per_round)
    fake.bound.hang_seconds = hang_model
    monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: fake)

    agent = emp.ItSupportEmployee()
    t0 = time.monotonic()
    out = agent(_state())
    elapsed = time.monotonic() - t0
    return out, seen, elapsed, fake, t0


def _degradation_reasons(out) -> list[str]:
    entries = out.get("degradations") or []
    return [str(e.get("reason") or "") for e in entries if isinstance(e, dict)]


# ================================================================
# 效果级：预算到底有没有生效
# ================================================================
class TestEffectLevel:
    def test_step_limit_ends_with_degraded_answer_not_exception(self, tool_env, monkeypatch):
        """效果级② 前半：步数用满 ⇒ **返回降级答案**，不抛异常。

        ⚠️ 旧实现是 `raise RuntimeError`（employees.py:631-633）⇒ 上层把
        任务判 FAILED ⇒ 用户只看到「服务暂时不可用」。本用例现在应当**红**
        （后端 C2 还没实现）—— 红是预期的，红的原因写清楚即可。
        """
        emp = tool_env
        # 额度给得很大 ⇒ 只有"步数用满"能结束这条循环
        out, _seen, _elapsed, _fake, _t0 = _run_loop(
            emp, monkeypatch, tool_sleep=0.0, round_limit=30.0, total_limit=300.0
        )

        answer = out["agent_outputs"]["knowledge"]
        assert answer.strip(), "降级路径也必须给用户一个答案（不能是空串）"
        assert _NOTICE_MARK in answer, (
            f"降级答案正文里没有降级说明（找 {_NOTICE_MARK!r}）—— "
            f"实际答案: {answer[:200]!r}"
        )
        assert _SINGLE_PASS_BODY in answer, (
            f"降级答案里没有单趟作答正文 —— 设计口径是「单趟作答 + 降级说明」，"
            f"实际答案: {answer[:200]!r}"
        )
        assert answer.index(_NOTICE_MARK) < answer.index(_SINGLE_PASS_BODY), (
            "降级说明必须**前置**在单趟作答正文之前（用户在正文第一眼就能看到）"
        )

    def test_step_limit_leaves_a_degradation_record(self, tool_env, monkeypatch):
        """效果级② 后半：步数用满必须**留痕**（degradations 侧车）。

        ⚠️ 只留日志 = 没人观测得到 ⇒ 用户看到的答案"看起来完全正常"。
        """
        emp = tool_env
        out, _seen, _elapsed, _fake, _t0 = _run_loop(
            emp, monkeypatch, tool_sleep=0.0, round_limit=30.0, total_limit=300.0
        )

        reasons = _degradation_reasons(out)
        assert reasons, (
            "步数用满没有留降级记录 ⇒ 降级不可观测 "
            f"（out 的键: {sorted(out)}）"
        )
        assert all(r.strip() for r in reasons), f"降级记录的 reason 不能是空串: {reasons}"

    def test_exhausted_budget_starts_no_new_action(self, tool_env, monkeypatch):
        """效果级①：预算耗尽 ⇒ **不再启动新的工具动作**。

        场景：模型**一轮里并行要了两个工具**；第一个写工具跑得比总预算还久
        ⇒ 预算在它**在途**时到期 ⇒ 同一轮里的第二个工具**不许再启动**
        （模型调用前查预算查不到这一条 —— 这一轮里根本没有新的模型调用）。

        ⚠️ 断言的是"没有启动新动作"，**不是**"把在途动作杀掉"（那是效果级④）。
        """
        emp = tool_env
        # 工具睡 0.9s > 总预算 0.8s ⇒ 预算在第一个动作在途时到期
        out, seen, elapsed, _fake, t0 = _run_loop(
            emp,
            monkeypatch,
            tool_sleep=0.9,
            round_limit=0.3,
            total_limit=0.8,
            calls_per_round=2,
        )

        assert len(seen) == 1, (
            f"预算耗尽后不该再启动新的动作，实际启动了 {len(seen)} 次 "
            f"（step_index: {[s['step_index'] for s in seen]}）—— "
            "跨步/同轮重试 = 另一把幂等键 = 重复执行"
        )
        for action in seen:
            assert action["started_at"] - t0 < 0.8 + 0.5, (
                f"有个动作在预算窗口之外启动（t0+{action['started_at'] - t0:.2f}s > "
                f"总预算 0.8s）—— 预算耗尽后启动的动作就是重复写"
            )
        reasons = _degradation_reasons(out)
        assert reasons, "预算耗尽必须留降级记录"
        assert elapsed < 20.0, f"预算没有生效（整条循环跑了 {elapsed:.1f}s）"

    def test_in_flight_write_is_not_cancelled_and_key_is_stable(self, tool_env, monkeypatch):
        """效果级④：写操作**在途时不被掐断**，且幂等键不变 ⇒ 不产生重复写。

        ⚠️ 为什么这是独立的一条：方案 A 明确"不掐断在途的写操作"。如果实现
        把工具也丢进 `budget.call(...)`（线程 + join 超时）⇒ 被放弃的线程
        **仍会把动作做完**（MCP 那边已经收到请求）⇒ 我们这边却告诉模型
        "失败了" ⇒ 模型下一步重试 ⇒ **重复工单**。
        """
        from app.actions.bus import idempotency_key_for

        emp = tool_env
        # 工具睡 0.9s > 单轮 0.3s（会被"掐在途动作"的实现杀掉）
        #        > 总预算 0.8s（预算在它跑的过程中到期 ⇒ 之后不许再启动新动作）
        out, seen, _elapsed, _fake, _t0 = _run_loop(
            emp, monkeypatch, tool_sleep=0.9, round_limit=0.3, total_limit=0.8
        )

        assert len(seen) == 1, f"在途写动作不应被重试，实际调用了 {len(seen)} 次"
        action = seen[0]
        spent = action["finished_at"] - action["started_at"]
        assert spent >= 0.8, (
            f"在途的写动作被提前掐断了（只跑了 {spent:.2f}s，工具需要 0.9s）—— "
            "掐断在途写操作会造成重复写（跨步重试 = 另一把幂等键）"
        )
        assert action["step_index"] == 0, (
            f"动作的 step_index 漂了（{action['step_index']}）⇒ 幂等键会变"
        )
        expected = idempotency_key_for(
            task_id="task_toolloop",
            step_index=0,
            tool_name="probe_tool",
            args={"x": 1},
        )
        assert action["key"] == expected, (
            f"动作的幂等键不是第 0 步那把: {action['key']} != {expected}"
        )
        assert _degradation_reasons(out), "在途写动作跑完后预算耗尽 ⇒ 必须留降级记录"

    def test_hanging_model_call_is_cut_off(self, tool_env, monkeypatch):
        """效果级③：模型调用挂死 ⇒ 被预算掐断（不是无限等）。

        模型调用**无副作用** ⇒ 允许安全掐断（工作线程 + join(timeout)）。
        """
        emp = tool_env
        # 模型挂死 1.2s；额度 0.4s ⇒ 必须在 0.9s 内收口
        out, _seen, elapsed, _fake, _t0 = _run_loop(
            emp, monkeypatch, hang_model=1.2, round_limit=0.4, total_limit=1.2
        )

        assert elapsed < 0.9, (
            f"模型调用挂死没有被预算掐断（等了 {elapsed:.1f}s）—— "
            "最坏情况是用户对着转圈等几分钟"
        )
        assert _degradation_reasons(out), "掐断必须留降级记录"

    def test_two_degradation_reasons_are_distinguishable(self, tool_env, monkeypatch):
        """效果级② 后半：降级记录能区分「轮数用满」与「墙钟超限」。

        ⚠️ 两种原因是**不同的现象**（一个是"问得太多"，一个是"系统太慢"）⇒
        排查者要靠它判断该改 prompt 还是改机器。不区分 = 排查者只能靠猜。
        """
        emp = tool_env

        # 场景 A：步数用满（额度很大，只有步数能结束循环）
        out_rounds, _s1, _e1, _f1, _t1 = _run_loop(
            emp, monkeypatch, tool_sleep=0.0, round_limit=30.0, total_limit=300.0
        )
        rounds_reasons = _degradation_reasons(out_rounds)

        # 场景 B：墙钟超限（额度很小，工具睡到超预算）
        out_clock, _s2, _e2, _f2, _t2 = _run_loop(
            emp, monkeypatch, tool_sleep=0.9, round_limit=0.3, total_limit=0.8
        )
        clock_reasons = _degradation_reasons(out_clock)

        assert rounds_reasons, "场景 A（步数用满）必须留降级记录"
        assert clock_reasons, "场景 B（墙钟超限）必须留降级记录"
        assert set(rounds_reasons) != set(clock_reasons), (
            f"两种降级原因的 reason 一样（{rounds_reasons}）—— "
            "排查者无法区分「轮数用满」与「墙钟超限」"
        )


# ================================================================
# 结构级：补充，不替代效果级
# ================================================================
def _loop_node():
    tree = ast.parse(_employees_src())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_run_tool_loop":
            return node
    return None


def _config_literals() -> dict[str, float | int]:
    """config.py 里**能求值**的数值字面量。

    ⚠️ 用 ast.literal_eval 求值，不是文本子串 —— 上一批的坑：方法里一句
    注释写着 "recursion_limit" 就能让文本匹配守卫变绿。
    ⚠️ 必须扫**类体**：额度配置项都写在 `class Settings(BaseSettings)` 里面
      （app/config.py:44 起），只扫模块层会一个都找不到。
    """
    import app.config as cfg_mod

    tree = ast.parse(Path(cfg_mod.__file__).read_text(encoding="utf-8"))
    literals: dict[str, float | int] = {}
    bodies: list[list[ast.stmt]] = [tree.body]
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bodies.append(node.body)
    for body in bodies:
        for node in body:
            if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
                continue
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, SyntaxError, TypeError):
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            literals[node.target.id] = value
    return literals


class TestStructural:
    def test_step_limit_no_longer_raises(self):
        """步数用满那条路径不许再 raise。

        ⚠️ 判据是"**抛出的消息里提到步数**"，不是"函数里不许有 raise"——
        实现完全可以在别的分支抛异常，但不能拿步数用尽当异常抛给上层。
        """
        fn = _loop_node()
        assert fn is not None, "employees.py 里找不到 _run_tool_loop"

        offenders = []
        for node in ast.walk(fn):
            if not isinstance(node, ast.Raise) or node.exc is None:
                continue
            text = ast.unparse(node.exc)
            if any(k in text for k in ("步", "MAX_TOOL_STEPS", "step")):
                offenders.append(node.lineno)
        assert not offenders, (
            f"_run_tool_loop 里还在拿步数用尽抛异常（行 {offenders}）—— "
            "步数用满必须改成如实降级（答案 + 降级记录），不能抛异常"
        )

    def test_budget_check_happens_before_the_tool_action(self):
        """预算的**额度查询**必须发生在「模型决定调工具」之后、「工具真的跑」之前。

        ⚠️ 为什么不能只看"有没有预算调用"：
          模型调用本身也会查预算（`budget.call`）⇒ 那种检查发生在**工具跑之前
          很久**的地方 ⇒ 顺序反了它照样绿。而真正咬合"同一轮里的第二个工具
          会不会再启动"的那一下，是**每个工具调用之前**的额度查询。
        ⚠️ 为什么不能只看"模型调用之前"：
          模型一轮里可以并行发多个工具调用 ⇒ 只在模型调用前查预算，
          同一轮里的第二个工具照样会启动 ⇒ 重复写。
        """
        fn = _loop_node()
        assert fn is not None, "employees.py 里找不到 _run_tool_loop"

        tool_lines: list[int] = []
        model_lines: list[int] = []
        balance_lines: list[int] = []
        for node in ast.walk(fn):
            if isinstance(node, ast.Attribute) and node.attr == "invoke":
                tool_lines.append(node.lineno)
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute):
                    name = func.attr
                    receiver = _root_name(func.value) or ""
                elif isinstance(func, ast.Name):
                    name = func.id
                    receiver = ""
                else:
                    name = ""
                    receiver = ""
                if name == "chat_invoke":
                    model_lines.append(node.lineno)
                if _is_balance_query(name, receiver):
                    balance_lines.append(node.lineno)
            elif isinstance(node, ast.Attribute) and node.attr in _BALANCE_NAMES:
                # ⚠️ 属性访问只认白名单里的名字：`self.budget` 这种"取出预算对象"
                #   不是额度查询 ⇒ 混进来会让顺序判定假绿。
                balance_lines.append(node.lineno)

        assert tool_lines, "_run_tool_loop 里找不到工具调用点（.invoke）"
        assert model_lines, "_run_tool_loop 里找不到模型调用点（chat_invoke）"
        assert balance_lines, (
            "_run_tool_loop 里没有任何'额度查询'调用（"
            f"认可的名字: {sorted(_BALANCE_NAMES)}）—— 普通员工路径没有墙钟预算"
        )
        between = [
            line for line in balance_lines if min(model_lines) < line < min(tool_lines)
        ]
        assert between, (
            f"额度查询没有落在「模型调用(行 {min(model_lines)})」与"
            f"「工具调用(行 {min(tool_lines)})」之间（查询在行 {sorted(balance_lines)}）—— "
            "预算检查必须放在每个工具调用之前，否则同一轮里的第二个工具会照跑"
        )

    def test_budget_limits_come_from_config_and_are_evaluated(self):
        """额度必须来自配置，且**取值可求值判定**。

        ⚠️ 为什么不能只查"名字出现过"：把 45.0 改成 9999 名字还在 ⇒ 守卫绿
        ⇒ 额度实际失效（最坏 8×(60s+9999s)）而 CI 一声不吭。
        """
        emp_tree = ast.parse(_employees_src())
        literals = _config_literals()

        referenced: set[str] = set()
        for node in ast.walk(emp_tree):
            if not isinstance(node, ast.Attribute):
                continue
            root = _root_name(node.value)
            if root and root.lower().endswith("settings") and node.attr in literals:
                referenced.add(node.attr)

        budget_refs = sorted(n for n in referenced if _BUDGET_NAME_RE.search(n))
        assert budget_refs, (
            "employees.py 没有引用任何'预算类'配置项 —— "
            "普通员工路径的墙钟额度必须来自配置（名字须同时含 ROUND/TOTAL/LOOP "
            "与 TIMEOUT/LIMIT/BUDGET），不能写死在代码里"
        )
        for name in budget_refs:
            value = literals[name]
            assert 0 < value <= 300, (
                f"配置项 {name} 的取值 {value} 不在 (0, 300] 区间 —— "
                "额度形同虚设（这一条靠 AST 求值判定，不是文本匹配）"
            )

    def test_degraded_notice_comes_from_the_shared_renderer(self):
        """降级说明必须复用**共享**的 render_budget_degraded_notice。

        ⚠️ 自己另写一份 ⇒ 用户在两条路径看到两种说法，排查者要认两套文案；
        且研究员路径已经有的那套（含"下面是单趟作答"与"下一步建议"）会被漂移。
        """
        src = _employees_src()
        assert "render_budget_degraded_notice" in src, (
            "employees.py 没有引用共享的 render_budget_degraded_notice —— "
            "降级说明必须与研究员路径共用同一份渲染函数"
        )
