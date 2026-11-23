"""
============================================================
模块名: tests/agents/test_diagnostic_budget_guard.py
作用: 诊断取证循环必须有「轮数上限 N + 单轮耗时上限 T」兜底，
      超限要返回**说真话**的终态（前端零改动可见）
===============================================================

⭐⭐ 守的是什么（实测, 非推理）:

  上一批修掉了「弱证据冒充命中」⇒ 图挂不起来 ⇒ 前端空等 180 秒。
  本批修的是**另一根因**：检索判定对了，诊断取证循环本身也可能**永远不返回**
  ⇒ 前端同样只能空等到 180 秒超时。

  · 轮数上限 N（recursion_limit）**只管轮数，不管时间**;
  · LangGraph 的节点超时策略**只支持 async 节点**
    (langgraph/_internal/_timeout.py 明写「sync Python 无法安全取消」),
    而诊断走的是**同步** `agent.invoke` ⇒ 框架层给不了时间闸;
  · 单次 LLM 调用最坏 = LLM_TIMEOUT(60s) × (1 + LLM_MAX_RETRIES=2) = **180 秒**
    —— 正好是前端的等待窗口;
  · 生产 agent_traces 里 llm span 的 max = **61538ms**（单次调用 61 秒实测发生过）。

断言纪律:
  1. 断言落在**效果**（用户能不能拿到终态 / 终态说的是不是真话），
     不是"调用了某个函数"。
  2. ⚠️ **反向断言同样重要**: 正常路径不许被兜底改坏
     （取证成功时必须还是成功，不能一律返回"未完成"）。
  3. 终态文案不许含 safety 的转人工关键词 —— 那是"如实告知取证进度"，
     不是"回答不上来"，不该把对话推向转人工。
  4. 判据与文案只有一份：终态文案住在 app/agents/diagnostic_budget.py，
     弱证据判据住在 app/agents/retrieval_truth.py —— 各抄一份就会漂。
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from app.agents.diagnostic_budget import (
    KIND_ROUND,
    KIND_ROUNDS,
    KIND_TOTAL,
    DiagnosticBudget,
    DiagnosticBudgetExceeded,
    budget_terminal_notice,
)
from app.config import settings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import tool

#: 仓库根（backend/tests/agents/x.py → 上三层）
REPO_ROOT = Path(__file__).resolve().parents[3]
FRONTEND_E2E = REPO_ROOT / "frontend" / "e2e"


@pytest.fixture(autouse=True)
def _no_extension_sources():
    """⭐ 本文件**不需要**真扩展源（MCP）——
    导入 app.graph.supervisor 会拉起 6 个 MCP stdio 子进程（每个 ~1.7s），
    而本组用例只关心诊断预算 ⇒ 按 tests/_hermetic.py 的约定在**模块级**关掉扩展源。
    ⚠️ 不加这道闸门，tests/conftest.py 的 mcp_guard 会直接判本文件红。
    """
    from tests._hermetic import no_extensions

    with no_extensions():
        yield


# ============================================================
# 夹具: 可控的假模型 / 假工具（**必须能睡**，否则验不了超时闸）
# ============================================================


@tool("probe_tool")
def probe_tool(query: str) -> str:
    """取证探针工具（假）。"""
    return f"probe:{query}"


class _BoundScripted(Runnable):
    """bind_tools 之后的替身: 按剧本吐消息。"""

    def __init__(self, model: _ScriptedModel) -> None:
        self.model = model

    def invoke(self, input, config=None, **kwargs):  # noqa: ANN001, ANN003
        return self.model.next_message()


class _ScriptedModel(BaseChatModel):
    """按剧本返回消息的假模型。

    ⚠️ `tool_rounds`: 前 N 次返回"要调工具"，之后返回收尾消息 ——
    用它把"轮数上限"和"正常收尾"两种局面都造出来。
    ⚠️ `delay`: 模拟**挂死的 LLM**（单轮超时的唯一可靠造法 ——
    真 LLM 跑满 8 轮只要 78ms，假 LLM 根本不会触发超时闸）。
    """

    tool_rounds: int = 99
    delay: float = 0.0
    cursor: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def next_message(self) -> AIMessage:
        self.cursor += 1
        if self.delay:
            time.sleep(self.delay)
        if self.cursor <= self.tool_rounds:
            return AIMessage(
                content="",
                tool_calls=[
                    {"name": "probe_tool", "args": {"query": "q"}, "id": f"call_{self.cursor}"}
                ],
            )
        return AIMessage(content="## 故障定位报告\n结论: 已定位")

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003
        return ChatResult(generations=[ChatGeneration(message=self.next_message())])

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003
        return _BoundScripted(self)


def _agent(
    monkeypatch,
    *,
    max_rounds: int = 8,
    round_limit: float = 5.0,
    total_limit: float = 30.0,
    tool_rounds: int = 99,
    delay: float = 0.0,
    tools=None,
):
    """造一个**走真 create_react_agent 图**的诊断 agent（只把 LLM 与工具换掉）。

    ⚠️ 为什么不 mock 掉 `agent.invoke`：那会把预算闸整个绕过去 ——
    守卫必须钉在**真实链路**上，否则"接线掉了"也照样绿。

    ⚠️⚠️ 为什么在这里（而不是文件头）import `app.agents.diagnostic`：
      tests/conftest.py::_reset_app_modules **每个用例前后把 sys.modules 里的
      app.* 整个清掉** ⇒ 文件头 import 的类是**旧模块实例**，
      而 `monkeypatch.setattr(diag_mod, ...)` 打在新实例上 ⇒ 补丁**打空了**。
      症状极具误导性: 补丁"看着生效了"，可产品代码走的是**另一个**模块实例
      ⇒ 真的去连 Milvus/WeKnora（慢到把单轮预算耗光），
      失败原因看起来像"预算闸坏了"，其实是"补丁没打到".
      ⇒ 一律在用例内 import + patch 同一份模块。
    """
    import app.agents.diagnostic as diag_mod

    tool_list = list(tools) if tools is not None else [probe_tool]
    monkeypatch.setattr(
        diag_mod, "get_llm", lambda **kw: _ScriptedModel(tool_rounds=tool_rounds, delay=delay)
    )
    monkeypatch.setattr(diag_mod, "build_diagnostic_tools", lambda *a, **k: tool_list)
    # 记忆入库会真连向量库 ⇒ 本组用例不关心它，掐掉。
    monkeypatch.setattr(
        diag_mod.DiagnosticAgent, "_store_to_memory", lambda self: None, raising=True
    )
    return diag_mod.DiagnosticAgent(
        max_rounds=max_rounds,
        round_limit=round_limit,
        total_limit=total_limit,
    )


def _max_rounds() -> int:
    """轮数上限 N（从**当前**模块实例读，避免被 conftest 清模块后的旧实例骗了）。"""
    import app.agents.diagnostic as diag_mod

    return int(diag_mod.DiagnosticAgent.MAX_ROUNDS_DEFAULT)


# ============================================================
# 一、额度取值：N / T 必须明显小于前端等待窗口
# ============================================================


class TestBudgetSizing:
    def test_frontend_wait_window_is_still_180s(self):
        """⚠️ 前端等待窗口是**后端预算的依据** —— 它变了，后端预算必须重新评估。

        口径: frontend/e2e/chat.spec.ts 的 `timeoutMs = 180_000`
        （hitl.spec.ts / chatDegraded.spec.ts 同一档）。
        """
        text = (FRONTEND_E2E / "chat.spec.ts").read_text(encoding="utf-8")
        match = re.search(r"timeoutMs\s*=\s*([0-9_]+)", text)
        assert match, "前端等待窗口常量没找到 —— 改名/挪走了就该重新评估后端预算"
        window = int(match.group(1).replace("_", "")) / 1000
        assert window == 180, f"前端等待窗口变成 {window}s 了 —— 后端预算口径要重算"

    def test_total_budget_is_clearly_below_the_frontend_window(self):
        """⭐⭐ 整场诊断的墙钟上限必须**明显小于**前端的 180 秒等待窗口。

        依据（实测, 见 app/config.py 的注释）:
          · 真实 LLM 单轮 2.84~3.14s（中位 2.86s, n=5）
          · 生产 llm span: p50 1.8s / p90 4.7s / p99 13.5s / max 61.5s
          · 合法最坏路径 ≈ 冷启 15s + 8 轮 × p90 4.7s ≈ 53s
        ⇒ 75s 留了约 40% 余量，距前端窗口还有 2.4 倍。
        """
        total = float(settings.DIAGNOSTIC_TOTAL_TIMEOUT)
        assert total < 180, f"总预算 {total}s 已经顶到前端等待窗口了"
        assert total <= 90, f"总预算 {total}s 离前端 180s 窗口余量不足 2 倍"

    def test_round_budget_is_below_total_budget(self):
        """单轮上限必须小于总预算（否则总预算永远轮不到它生效）。"""
        assert float(settings.DIAGNOSTIC_ROUND_TIMEOUT) < float(
            settings.DIAGNOSTIC_TOTAL_TIMEOUT
        )

    def test_total_budget_is_load_bearing(self):
        """⭐ N × T 必须**大于**总预算 —— 否则总预算形同虚设。

        反例: N=8, T=10s ⇒ 最坏 80s，本来就小于总预算 ⇒ 总预算白设。
        """
        n = _max_rounds()
        t = float(settings.DIAGNOSTIC_ROUND_TIMEOUT)
        total = float(settings.DIAGNOSTIC_TOTAL_TIMEOUT)
        assert n * t > total, (
            f"N({n}) × T({t}) = {n * t}s 已经小于总预算 {total}s ⇒ "
            "总预算这一道闸永远不会响"
        )

    def test_round_budget_covers_the_legitimate_slow_round(self):
        """⚠️ 单轮上限不能砍到**合法慢轮**以下。

        合法最坏的一轮 = search_kb 冷启（首调加载嵌入模型，实测 15.16s）
        + 一次真实 LLM 调用（p99 13.5s）—— 但这两者不在同一轮发生
        （冷启只发生在第一次检索），所以按 "冷启 + 中位单轮" 估 ≈ 18s。
        """
        assert float(settings.DIAGNOSTIC_ROUND_TIMEOUT) >= 20.0, (
            "单轮上限低于 20s 会砍掉合法的慢轮（冷启检索 + 一次 LLM 往返）"
        )


# ============================================================
# 二、终态文案纪律：必须说真话
# ============================================================


_ALL_KINDS = (KIND_ROUNDS, KIND_ROUND, KIND_TOTAL)


def _notice(kind: str) -> str:
    return budget_terminal_notice(
        kind,
        rounds_started=3,
        max_rounds=8,
        round_limit=float(settings.DIAGNOSTIC_ROUND_TIMEOUT),
        total_limit=float(settings.DIAGNOSTIC_TOTAL_TIMEOUT),
    )


class TestTerminalNotice:
    @pytest.mark.parametrize("kind", _ALL_KINDS)
    def test_says_the_root_cause_was_not_located(self, kind):
        """⭐⭐ 必须**如实说没定位到** —— 这是本批最核心的一条。

        ⚠️ 标题与正文**分别**断言：两处都写着"没定位到"，
        只改其中一处（比如把标题改成"诊断完成"）同样是撒谎 ——
        用户先看到的是标题。
        """
        text = _notice(kind)
        assert "## 诊断未完成（本轮没有定位到根因）" in text, (
            f"终态标题没说没定位到根因: {text!r}"
        )
        assert "**本轮没有定位到根因**" in text, (
            f"终态正文没说没定位到根因: {text!r}"
        )

    @pytest.mark.parametrize("kind", _ALL_KINDS)
    def test_does_not_claim_success(self, kind):
        """⚠️ 不许把"没定位到"糊成"已完成/成功"（那是撒谎）。"""
        text = _notice(kind)
        for bad in ("诊断完成", "定位成功", "成功定位", "已解决", "排查完成", "已完成诊断"):
            assert bad not in text, f"终态含误导措辞 {bad!r}: {text!r}"

    @pytest.mark.parametrize("kind", _ALL_KINDS)
    def test_does_not_trigger_safety_transfer_keywords(self, kind):
        """⭐⭐ 终态是"如实告知取证进度"，**不是**"回答不上来" —— 不该推向转人工。

        ⚠️ "未找到" 也在关键词表里 —— 文案里一旦出现它，
        safety 层会判成转人工，用户刚补完信息又被踢走。
        """
        from app.agents.safety import TRANSFER_KEYWORDS

        text = _notice(kind)
        hits = [kw for kw in TRANSFER_KEYWORDS if kw in text]
        assert not hits, f"终态含转人工关键词 {hits} ⇒ 会误触发转人工: {text!r}"

    @pytest.mark.parametrize("kind", _ALL_KINDS)
    def test_gives_the_next_step(self, kind):
        """⭐ 必须给"下一步" —— 否则用户只能干瞪眼。"""
        text = _notice(kind)
        assert "请补充" in text, f"终态没告诉用户要补什么: {text!r}"
        assert "日志" in text, f"终态没点名要补日志: {text!r}"

    def test_states_the_budget_that_was_hit(self):
        """终态要能自证"为什么停"（哪个额度到点了）。"""
        assert "取证轮数用满" in _notice(KIND_ROUNDS)
        assert "单轮取证耗时超过" in _notice(KIND_ROUND)
        assert "整场取证耗时超过" in _notice(KIND_TOTAL)


# ============================================================
# 三、三道闸在**真实图链路**里必须真的响
# ============================================================


class TestBudgetGates:
    def test_round_cap_returns_the_terminal_state(self, monkeypatch):
        """⭐⭐ 轮数上限（N）：模型一直要工具 ⇒ 必须停下来并说真话。"""
        agent = _agent(monkeypatch, max_rounds=2, round_limit=5.0, total_limit=30.0)
        out = agent.run("服务启动报错 500")
        assert "没有定位到根因" in out, f"轮数用满后没有返回明确终态: {out!r}"
        assert "取证轮数用满" in out, f"终态没说是因为轮数用满: {out!r}"
        # ⚠️ 反向证据: 轮数必须由**预算**记账（不是靠 recursion_limit 撞出来的）——
        #   recursion_limit 撞出来的终态, 账本上是 0 轮 ⇒ 接线掉了他也绿。
        assert agent._budget.rounds_started == 2, (
            f"预算账本没记轮数（记了 {agent._budget.rounds_started}）⇒ "
            "轮数上限没真正生效"
        )

    def test_single_round_timeout_does_not_hang(self, monkeypatch):
        """⭐⭐ 单轮耗时上限（T）：模型挂死 ⇒ 必须**及时**收口，不能吊着。"""
        agent = _agent(
            monkeypatch, max_rounds=8, round_limit=0.3, total_limit=30.0, delay=5.0
        )
        t0 = time.monotonic()
        out = agent.run("服务启动报错 500")
        elapsed = time.monotonic() - t0
        assert "没有定位到根因" in out, f"单轮超时没有返回明确终态: {out!r}"
        assert "单轮取证耗时超过" in out, f"终态没说是因为单轮超时: {out!r}"
        assert elapsed < 5.0, f"单轮超时没有及时收口（等了 {elapsed:.1f}s）"

    def test_tool_timeout_does_not_hang(self, monkeypatch):
        """⭐⭐ 工具挂死也必须被单轮上限收口。

        ⚠️ 这条守的是"**工具**也要有闸"：
        只给模型加闸的话, 工具（Milvus/Neo4j 不可达）那一轮照样吊死。
        """
        @tool("probe_tool")
        def slow_probe(query: str) -> str:
            """慢探针（模拟挂死的工具）。"""
            time.sleep(5.0)
            return "done"

        agent = _agent(
            monkeypatch, max_rounds=8, round_limit=0.3, total_limit=30.0, tools=[slow_probe]
        )
        t0 = time.monotonic()
        out = agent.run("服务启动报错 500")
        elapsed = time.monotonic() - t0
        assert "没有定位到根因" in out, f"工具超时没有返回明确终态: {out!r}"
        assert "单轮取证耗时超过" in out, f"终态没说是因为单轮超时: {out!r}"
        assert elapsed < 5.0, f"工具超时没有及时收口（等了 {elapsed:.1f}s）"

    def test_total_budget_returns_the_terminal_state(self, monkeypatch):
        """⭐⭐ 总预算：每轮都不致命但一直慢 ⇒ 必须有整场兜底。"""
        agent = _agent(
            monkeypatch,
            max_rounds=50,
            round_limit=5.0,
            total_limit=0.4,
            delay=0.05,
        )
        out = agent.run("服务启动报错 500")
        assert "没有定位到根因" in out, f"总预算用尽没有返回明确终态: {out!r}"
        assert "整场取证耗时超过" in out, f"终态没说是因为总预算用尽: {out!r}"

    def test_normal_path_is_untouched(self, monkeypatch):
        """⚠️⭐ 反向断言: 取证成功时必须**还是成功** —— 不能一律返回"未完成"。

        否则这条守卫会把产品改成一个"永远说没定位到"的机器人。
        """
        agent = _agent(monkeypatch, tool_rounds=1)
        out = agent.run("服务启动报错 500")
        assert "故障定位报告" in out, f"正常路径被兜底改坏了: {out!r}"
        assert "没有定位到根因" not in out, f"正常路径误报成没定位到: {out!r}"


# ============================================================
# 四、预算原语（纯逻辑，便于逐项断言）
# ============================================================


class TestBudgetPrimitives:
    def test_call_raises_when_the_round_budget_is_exhausted(self):
        budget = DiagnosticBudget(max_rounds=8, round_limit=0.05, total_limit=10.0)
        budget.start()
        budget.begin_round()
        with pytest.raises(DiagnosticBudgetExceeded) as exc:
            budget.call(lambda: time.sleep(5.0), label="probe")
        assert exc.value.kind == KIND_ROUND

    def test_call_raises_when_the_total_budget_is_exhausted(self):
        budget = DiagnosticBudget(max_rounds=8, round_limit=5.0, total_limit=0.05)
        budget.start()
        time.sleep(0.1)
        with pytest.raises(DiagnosticBudgetExceeded) as exc:
            budget.call(lambda: None, label="probe")
        assert exc.value.kind == KIND_TOTAL

    def test_round_cap_counts_rounds_not_tool_calls(self):
        """⭐ 一轮里并行调多个工具**只算一轮**（按调用数记会把轮数算虚）。"""
        budget = DiagnosticBudget(max_rounds=2, round_limit=5.0, total_limit=30.0)
        budget.start()
        budget.begin_round()
        budget.note_tool_round()
        budget.note_tool_round()  # 同一轮的第二个工具
        assert budget.rounds_started == 1
        budget.begin_round()
        budget.note_tool_round()
        assert budget.rounds_started == 2
        budget.begin_round()
        with pytest.raises(DiagnosticBudgetExceeded) as exc:
            budget.note_tool_round()
        assert exc.value.kind == KIND_ROUNDS
        assert budget.rounds_started == 2, "越界时轮数必须停在上限（终态要显示 8/8 而不是 9/8）"

    def test_breach_is_raised_by_the_next_round(self):
        """⭐ 工具侧登记的违约，必须由**下一次模型调用**抛出（ToolNode 会吞工具异常）。"""
        budget = DiagnosticBudget(max_rounds=8, round_limit=5.0, total_limit=30.0)
        budget.start()
        breach = DiagnosticBudgetExceeded(KIND_ROUND, limit=1.0, detail="probe")
        budget.record_breach(breach)
        with pytest.raises(DiagnosticBudgetExceeded):
            budget.begin_round()


# ============================================================
# 五、接线：预算必须真的挂在图上
# ============================================================


class TestWiring:
    def test_budget_shell_inherits_the_metered_shell(self):
        """⭐⭐ 预算壳必须**继承**计量壳（而不是平行再写一份）。

        ⚠️ 平行实现 = 两份计量逻辑（chat_invoke 出口 / llm span / 熔断 / 限流 /
        回调抑制）⇒ 迟早漂移，而且极易出现"同一行 span 写两次"
        ⇒ 大盘上的调用次数与耗时**翻倍**（数字看着正常，含义全错）。
        """
        from app.agents.diagnostic_budget import BudgetedChatModel, BudgetedRunnable
        from app.utils.llm import MeteredChatModel, MeteredRunnable

        assert issubclass(BudgetedChatModel, MeteredChatModel), (
            "预算壳没有继承计量壳 ⇒ 计量/span/熔断可能丢"
        )
        assert issubclass(BudgetedRunnable, MeteredRunnable), (
            "预算 Runnable 没有继承计量 Runnable ⇒ 同上"
        )

    def test_budget_shell_calls_chat_invoke_exactly_once_per_model_call(self, monkeypatch):
        """⭐⭐ 一次模型调用 = **一次** chat_invoke（预算壳不许再加一层）。"""
        from app.agents.diagnostic_budget import DiagnosticBudget, build_budgeted_model
        from app.utils import llm as llm_mod

        calls: list[str] = []
        original = llm_mod.chat_invoke

        def _spy(llm, messages, **kwargs):  # noqa: ANN001, ANN003
            calls.append(str(kwargs.get("node")))
            return original(llm, messages, **kwargs)

        monkeypatch.setattr(llm_mod, "chat_invoke", _spy)
        budget = DiagnosticBudget(max_rounds=8, round_limit=5.0, total_limit=30.0)
        budget.start()
        model = build_budgeted_model(
            _ScriptedModel(tool_rounds=0), budget, node="guard_node"
        )
        model.invoke([HumanMessage(content="hi")])
        assert len(calls) == 1, f"一次模型调用调了 {len(calls)} 次 chat_invoke ⇒ span 会双计"

    def test_graph_runs_the_budgeted_tools(self):
        """⭐ 图里跑的必须是**带闸**的工具，不是原始工具。

        ⚠️ 用正则而不是 `in`：`self._budgeted_tools` 这个名字在构造期
        （`self._budgeted_tools = [...]`）也出现 ⇒ 单纯扫字符串会漏掉
        "图里跑的是原始工具"这种最关键的退化。
        """
        text = _read_app("app/agents/diagnostic.py")
        assert re.search(r"tools\s*=\s*self\._budgeted_tools", text), (
            "create_react_agent 跑的不是带闸的工具"
        )
        assert "build_budgeted_tool" in text, "诊断 agent 没有包预算工具"

    def test_graph_runs_the_budgeted_model(self):
        """⭐ 图里跑的必须是**带闸**的模型。

        ⚠️ 特别提醒: 轮数记账必须落在 `bind_tools` 之后的 Runnable 上
        （create_react_agent 走的是那条路，`_generate` 不会被调用）。
        只在 `_generate` 记账 ⇒ 单测绿、生产不生效。
        """
        text = _read_app("app/agents/diagnostic.py")
        assert re.search(r"model\s*=\s*budgeted", text), (
            "create_react_agent 跑的不是带闸的模型"
        )
        assert "build_budgeted_model" in text, "诊断 agent 没有包预算模型"

    def test_budget_is_reported_to_the_user_not_swallowed(self):
        """终态必须走**既有 answer 通道**（前端零改动就能看见）。"""
        from app.agents.troubleshoot import TroubleshootingAgent

        # 检索**无证据** ⇒ 走诊断路径（而不是直答分支）。
        # ⚠️ 必须替身掉 grounded_retrieve: 真检索会连 Milvus/WeKnora，
        #   而且本机向量路是半残的 ⇒ 会给答案挂上"语义检索不可用"的降级说明，
        #   断言"逐字等于终态正文"就会被那条说明顶掉（测的就不是终态通道了）。
        empty = {
            "merged": [],
            "has_results": False,
            "is_high_risk": True,
            "context_text": "",
            "failed_paths": ["vector"],
        }
        state = {
            "messages": [HumanMessage(content="服务启动报错 500，帮我排查")],
            "intent": "troubleshoot",
        }
        agent = TroubleshootingAgent()
        with patch("app.agents.troubleshoot.grounded_retrieve", return_value=empty):
            with patch.object(agent, "_diagnose_with_agent", return_value=("终态正文", False)):
                out = agent(state)
        assert out["agent_outputs"]["troubleshoot"] == "终态正文"
        assert "diagnostic_pending" not in out, "终态不该挂起（挂起 = 图在等用户）"


# ============================================================
# 六、员工路径：弱证据必须带说明（反向断言也在）
# ============================================================


def _healthy() -> dict:
    return {
        "merged": [{"source": "vector", "content": "报销流程说明"}],
        "has_results": True,
        "is_high_risk": False,
        "context_text": "[1] (vector) 报销流程说明",
        "failed_paths": [],
    }


def _unreliable() -> dict:
    """⭐ 检索**半残**: 语义路故障, 只剩 BM25 词面命中。"""
    return {
        "merged": [{"source": "bm25", "content": "工单分类: 费用类"}],
        "has_results": True,
        "is_high_risk": False,
        "context_text": "[1] (bm25) 工单分类: 费用类",
        "failed_paths": ["vector"],
    }


class TestEmployeePathCarriesTheNotice:
    """⭐ 员工路径此前**没接**弱证据说明 ——
    知识/业务/工单三个 agent 都接了, 唯独员工（产品门面）没有。"""

    def _run(self, monkeypatch, retrieval: dict) -> dict:
        from app.agents import employees as emp_mod

        monkeypatch.setattr(emp_mod, "grounded_retrieve", lambda **kw: retrieval)
        agent = emp_mod.ItSupportEmployee()
        monkeypatch.setattr(agent, "_answer", lambda q, c: "员工答复正文")
        state = {
            "messages": [HumanMessage(content="报销流程怎么走")],
            "intent": "general",
        }
        return agent(state)

    def test_unreliable_evidence_carries_the_notice(self, monkeypatch):
        out = self._run(monkeypatch, _unreliable())
        text = out["agent_outputs"]["knowledge"]
        assert "员工答复正文" in text, "降级档下仍然必须给得出回答"
        assert "语义检索不可用" in text, (
            f"员工路径没标注弱证据 ⇒ 用户把词面命中当成语义检索的结论: {text!r}"
        )

    def test_healthy_evidence_has_no_notice(self, monkeypatch):
        """⚠️ 反向断言: 证据健康时**不许**加说明（不许把怀疑撒在所有答案上）。"""
        out = self._run(monkeypatch, _healthy())
        assert out["agent_outputs"]["knowledge"] == "员工答复正文"

    def test_employee_path_uses_the_shared_retrieval_helper(self):
        """⭐ 判据与文案只有一份（app/agents/retrieval_truth.py）。"""
        text = _read_app("app/agents/employees.py")
        assert "append_unreliable_notice" in text, (
            "employees.py 没走共享出口 append_unreliable_notice"
        )


# ============================================================
# 七、单一真相源
# ============================================================


class TestSingleSource:
    def test_terminal_notice_lives_only_in_the_budget_module(self):
        """⚠️ 终态文案只有一份 —— 抄第二份就会漂，且漂了没有任何报错。

        扫描的是**完整标题字面量**（不是片段）—— 注释里提到"没定位到根因"
        是允许的（那是解释），但把整段文案**再写一份**不行。
        """
        literal = "## 诊断未完成（本轮没有定位到根因）"
        for target in (
            "app/agents/diagnostic.py",
            "app/agents/troubleshoot.py",
            "app/agents/employees.py",
            "app/agents/answer_prompt.py",
        ):
            text = _read_app(target)
            assert literal not in text, (
                f"终态文案在 {target} 里被抄了第二份"
            )

    def test_budget_limits_are_configured_in_one_place(self):
        """⚠️ T 与总预算只在 app/config.py 里定义 —— 别处不许再抄一份数值。"""
        for target in (
            "app/agents/diagnostic.py",
            "app/agents/diagnostic_budget.py",
            "app/agents/troubleshoot.py",
        ):
            text = _read_app(target)
            assert "DIAGNOSTIC_ROUND_TIMEOUT = " not in text, (
                f"{target} 里抄了第二份单轮上限"
            )
            assert "DIAGNOSTIC_TOTAL_TIMEOUT = " not in text, (
                f"{target} 里抄了第二份总预算"
            )


def _read_app(rel: str) -> str:
    import app as app_pkg

    root = Path(app_pkg.__file__).resolve().parents[1]
    return (root / rel).read_text(encoding="utf-8")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
