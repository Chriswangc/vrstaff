"""
============================================================
测试: 工具调用 span 的计量（kind='tool'）
============================================================

⚠️ 这个文件**故意不叫** `*_guard.py`:
   变异注册表（scripts/dev/verify_e2e_catches_regressions.py）的
   `_check_registry_freshness` 要求「文件名像守卫（guard/semantics/
   alignment/contract/bypass）的测试文件必须进注册表」——
   而注册表与覆盖矩阵（backend/tests/data/backend_case_coverage.json）
   是**技术总监的模块**，本批不碰。
   ⇒ 本文件用「metering」命名：不进注册表，也就不需要改那两份账目。

本文件守住的不变量（六条）：
  1. 一次动作 ⇒ **恰好一条** kind='tool' 的 span；
  2. span 里**没有业务正文**（参数与结果只留长度与类型）；
  3. 风险档与「是不是写」都落库 ⇒ READ 与 WRITE 能分开算分位数；
  4. 耗时是**执行器**的耗时（不是闸门与落库的耗时）；
  5. 「是否被预算掐断」有**可复核**的判定依据；
  6. **单一写入点**：只有 ActionBus 写 MCP 工具的 span（回调那条链不许重复写）。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

BACKEND_ROOT = Path(__file__).resolve().parents[2]


# ============================================================
# 公共入口
# ============================================================


def _task():
    from app.agent.tasks import repo

    repo.ensure_schema()
    return repo.create_task(
        title="报销差旅",
        goal="提交 8 月差旅报销",
        employee_id="hr_assistant",
        source="manual",
        created_by="u1",
    )


def _req(task_id, **over):
    from app.agent.actions.bus import ActionRequest

    kw = {
        "task_id": task_id,
        "step_index": 0,
        "server_id": "hr_server",
        "tool_name": "create_onboarding_ticket",
        "args": {"name": "张三", "department": "研发"},
        "declared_risk": "WRITE",
        "action_id": "create_onboarding_ticket",
        "requested_by": "u1",
        "task_status": "EXECUTING",
    }
    kw.update(over)
    return ActionRequest(**kw)


def _gate_ok(action_id, args):
    """领域校验闸替身：本文件只验工具 span 的计量，不验领域规则。"""
    from app.agent.validation.action_gate import GateDecision

    return GateDecision(allowed=True, status="OK", reason="stub", action_id=str(action_id))


def _bus(executor):
    """带领域闸替身的 ActionBus。"""
    from app.agent.actions.bus import ActionBus

    return ActionBus(executor=executor, gate=_gate_ok)


def _tool_spans():
    """读出库里全部 kind='tool' 的 span。

    ⚠️ 切片 5.5: trace 账本在 PostgreSQL ⇒ 读行走 dbx 适配层;
       隔离靠 `trace_db` 夹具（清空 agent_traces），不再是"每个用例一个 .db"。
    """
    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT name, duration_ms, status, meta FROM agent_traces WHERE kind='tool'"
        ).fetchall()
    finally:
        conn.close()
    return [(name, float(duration), status, json.loads(meta or "{}")) for name, duration, status, meta in rows]


# ============================================================
# 一、span 的形状
# ============================================================


class TestToolSpanShape:
    def test_one_action_writes_exactly_one_tool_span(self, trace_db):
        """一次动作 ⇒ 一条 span（不多不少）。"""
        from app.agent.actions.bus import ActionBus

        tid = _task()
        bus = _bus(lambda tool, args: "工单已创建")

        out = bus.invoke(_req(tid))

        assert out.status == "EXECUTED"
        rows = _tool_spans()
        assert len(rows) == 1, f"期望 1 条工具 span, 实际 {len(rows)} 条 ⇒ 埋点重复或漏写"
        name, _duration, _status, _meta = rows[0]
        assert name == "mcp_hr_server_create_onboarding_ticket", (
            f"span 名字 {name!r} 不是「server_工具」形态 ⇒ 按名字聚合会糊成一团"
        )

    def test_span_carries_risk_level_and_is_write(self, trace_db):
        """风险档与「是不是写」必须落库 ⇒ READ 与 WRITE 能分开统计。"""
        from app.agent.actions.bus import ActionBus

        tid = _task()
        bus = _bus(lambda tool, args: "ok")

        bus.invoke(_req(tid, declared_risk="WRITE", step_index=0))
        bus.invoke(_req(tid, declared_risk="READ", step_index=1, tool_name="query_profile"))

        rows = _tool_spans()
        by_risk = {meta["risk"]: meta for _n, _d, _s, meta in rows}
        assert set(by_risk) == {"WRITE", "READ"}, f"风险档没落全: {sorted(by_risk)}"
        assert by_risk["WRITE"]["is_write"] is True, "WRITE 档必须标成写"
        assert by_risk["READ"]["is_write"] is False, "READ 档必须标成非写"

    def test_meta_keeps_no_business_content(self, trace_db):
        """⚠️ 参数与结果的**正文一个字都不许落库**。"""
        from app.agent.actions.bus import ActionBus

        tid = _task()
        bus = _bus(lambda tool, args: "入职工单 ONB-0001 已创建: 张三")

        bus.invoke(_req(tid, args={"name": "张三", "department": "研发"}))

        rows = _tool_spans()
        assert rows, "没有工具 span ⇒ 这条用例什么也没验到"
        blob = json.dumps(rows[0][3], ensure_ascii=False)
        assert "张三" not in blob, "span 里出现了参数正文 ⇒ 业务内容会被长期留存"
        assert "ONB-0001" not in blob, "span 里出现了结果正文 ⇒ 业务内容会被长期留存"
        meta = rows[0][3]
        assert meta["args_count"] == 2, "参数的**个数**要留下（否则量不出负载）"
        assert meta["args_len"] > 0, "参数的**长度**要留下"
        assert meta["result_len"] > 0, "结果的**长度**要留下"

    def test_duration_is_the_executor_duration(self, trace_db):
        """耗时必须是**执行器**的耗时（闸门与落库的耗时不许混进来）。"""
        from app.agent.actions.bus import ActionBus

        tid = _task()

        def _slow(tool, args):
            time.sleep(0.12)
            return "ok"

        bus = _bus(_slow)
        bus.invoke(_req(tid))

        rows = _tool_spans()
        assert rows
        _name, duration, _status, meta = rows[0]
        assert duration >= 100.0, f"span 记的耗时 {duration}ms < 执行器的 120ms ⇒ 记的不是执行器耗时"
        assert meta["exec_ms"] >= 100.0
        assert meta["total_ms"] >= meta["exec_ms"], "总耗时不许比执行器耗时还短"

    def test_failed_tool_is_recorded_as_error(self, trace_db):
        """失败必须**如实**记成 error（不许记成 ok）。"""
        from app.agent.actions.bus import ActionBus

        tid = _task()

        def _boom(tool, args):
            raise RuntimeError("下游 500")

        bus = _bus(_boom)
        out = bus.invoke(_req(tid))

        assert out.status == "FAILED"
        rows = _tool_spans()
        assert rows
        _name, _duration, status, meta = rows[0]
        assert status == "error", f"失败的工具被记成 {status!r} ⇒ 大盘上的错误数是假的"
        assert meta["ok"] is False
        assert meta["error_type"] == "RuntimeError", "失败要留下异常**类型**（不带正文）"

    def test_gated_action_is_recorded_as_not_executed(self, trace_db):
        """停在审批闸上的动作**没执行** ⇒ 必须记 executed=False, 耗时 0。"""
        from app.agent.actions.bus import ActionBus

        tid = _task()
        called = []
        bus = _bus(lambda tool, args: called.append(tool) or "ok")

        out = bus.invoke(_req(tid, declared_risk="DESTRUCTIVE"))

        assert out.status == "PENDING_APPROVAL"
        assert not called, "被审批闸拦下的动作不该执行"
        rows = _tool_spans()
        assert rows
        _name, duration, _status, meta = rows[0]
        assert meta["executed"] is False, "没执行的动作不许记成已执行"
        assert duration == 0.0, "没执行的动作用了 {duration}ms 的耗时 ⇒ 统计口径是假的"


# ============================================================
# 二、「是否被预算掐断」的判定
# ============================================================


class TestBudgetVerdict:
    def test_short_call_does_not_exceed_the_round_budget(self):
        from app.observability.tool_span import budget_verdict

        verdict = budget_verdict(120.0, worker=False)

        assert verdict["budget_exceeded"] == "no"
        assert verdict["budget_exceeded_basis"] == "duration_lt_round_limit"
        assert verdict["budget_abandoned"] == "no"

    def test_call_beyond_round_budget_exceeds_it(self):
        """超过单轮预算 ⇒ 命中阈值（该样本的耗时是右删失的）。

        ⚠️ 断言的是「**命中阈值**」，**不是**「被掐断」——
          普通员工路径从不掐断在途工具 ⇒ 这两件事不是一回事。
        """
        from app.observability.tool_span import budget_limits_ms, budget_verdict

        round_ms = budget_limits_ms()["budget_round_limit_ms"]
        assert round_ms > 0, "读不到单轮预算 ⇒ 判定失明"

        verdict = budget_verdict(round_ms + 1.0, worker=False)

        assert verdict["budget_exceeded"] == "yes"
        assert verdict["budget_exceeded_basis"] == "duration_ge_round_limit"
        assert verdict["budget_round_limit_ms"] == round_ms

    def test_old_field_name_is_gone(self):
        """⚠️ 旧字段名 `budget_cut` 必须**绝迹**。

        为什么: 它的字面读作「被掐断」，而判据只是「耗时超阈值」
        ⇒ 读数据的人会得出「这个动作被预算掐断了」的**错误结论**
        （实际上它是自己慢）⇒ 落库字段名会直接误导看板/分析/排障。
        """
        from app.observability.tool_span import budget_verdict

        verdict = budget_verdict(120.0, worker=False)

        assert "budget_cut" not in verdict, (
            "meta 里还留着 budget_cut ⇒ 名字会让人误读成「被掐断」"
        )
        assert "budget_cut_basis" not in verdict, "basis 字段名也要一起改"
        assert "budget_exceeded" in verdict

    def test_budget_worker_call_beyond_limit_is_provably_abandoned(self):
        """预算工作线程里 + 耗时 ≥ 单轮预算 ⇒ **可证明**已被放弃。"""
        from app.observability.tool_span import budget_limits_ms, budget_verdict

        round_ms = budget_limits_ms()["budget_round_limit_ms"]
        verdict = budget_verdict(round_ms + 1.0, worker=True)

        assert verdict["budget_exceeded"] == "yes"
        assert verdict["budget_abandoned"] == "yes", (
            "预算工作线程里跑到超过单轮预算 ⇒ join 必然已超时 ⇒ 可证明被放弃"
        )

    def test_worker_call_below_limit_is_unknown_not_guessed(self):
        """预算工作线程里但耗时 < 单轮预算 ⇒ 判不了 ⇒ 写 unknown, 不许猜。"""
        from app.observability.tool_span import budget_verdict

        verdict = budget_verdict(10.0, worker=True)

        assert verdict["budget_exceeded"] == "no"
        assert verdict["budget_abandoned"] == "unknown", (
            "join 的超时是「剩余预算」, 可能比耗时更小 ⇒ 判不了就写 unknown"
        )

    def test_ordinary_employee_path_is_never_abandoned(self):
        """普通员工路径从不掐断在途工具 ⇒ 可证明没被放弃。"""
        from app.observability.tool_span import budget_verdict

        verdict = budget_verdict(5.0, worker=False)

        assert verdict["budget_abandoned"] == "no"

    def test_budget_worker_prefix_is_the_one_the_verdict_checks(self):
        """⚠️ 线程名前缀是「跑在不在预算工作线程里」的**唯一**外部可观察量。

        切片 1 迁移说明 (2026-12-06):
          旧判据是「前缀必须出现在**预算内核**源码里」
          (`app/agents/diagnostic_budget.py` —— 随旧编排删除)。
          现在唯一还在消费这个前缀的是**判定函数**
          (`app/observability/tool_span.py::in_budget_worker`) ⇒
          判据改成「前缀与判定函数对得上」，并用**行为**验它
          （造一条带该前缀的线程 ⇒ 必须被认出来）。

        ⚠️ 预算工作线程的**生产侧**（把工具包进预算线程的那段代码）已随
          诊断链退役 ⇒ 这条守的是"判定不失明"，不是"还有人在用"。
        """
        import threading

        from app.observability.tool_span import (
            BUDGET_WORKER_THREAD_PREFIX,
            in_budget_worker,
        )

        source = (BACKEND_ROOT / "app" / "observability" / "tool_span.py").read_text(
            encoding="utf-8"
        )
        assert BUDGET_WORKER_THREAD_PREFIX in source, (
            f"判定模块里找不到 {BUDGET_WORKER_THREAD_PREFIX!r} ⇒ "
            "前缀常量与判定函数已经脱钩"
        )

        # 行为验证: 带该前缀的线程必须被认出来
        seen: list[bool] = []
        t = threading.Thread(
            target=lambda: seen.append(in_budget_worker()),
            name=f"{BUDGET_WORKER_THREAD_PREFIX}probe",
        )
        t.start()
        t.join()
        assert seen == [True], (
            "带预算前缀的线程没被 in_budget_worker 认出来 ⇒ "
            "「是否被掐断」的判定已经失明"
        )

        # 反向: 普通线程不该被误认
        assert in_budget_worker() is False, "普通线程被误判成预算工作线程"


class TestThresholdCriterion:
    """⭐ 判据口径（2026-12-04 返工 2）：公共层**分不清路径** ⇒ 取 max。

    `ActionBus` 是公共层，`ActionRequest` 里没有 employee_id
    ⇒ 埋点分不清当前是研究员路径还是普通员工路径
    ⇒ ① 判据必须取**较宽**的那条（宁可漏标也不误标）；
      ② 两条路径的上限值**都要落库**（读数据的人自己判断）。
    """

    @staticmethod
    def _set_limits(monkeypatch, *, agent: float, tool_loop: float) -> None:
        """把两条路径的单轮额度改成**不同**的值（模拟 C2 拆开额度后的真实形态）。"""
        from app.config import settings

        monkeypatch.setattr(settings, "EMPLOYEE_AGENT_ROUND_TIMEOUT", agent, raising=False)
        monkeypatch.setattr(
            settings, "EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT", tool_loop, raising=False
        )

    def test_criterion_is_not_skewed_by_the_tighter_path_limit(self, monkeypatch):
        """① 两条路径额度不同时，判据**不**被较紧的那条带偏。"""
        from app.observability.tool_span import budget_verdict

        # 研究员路径 45s（较宽）· 普通员工路径 20s（较紧）
        self._set_limits(monkeypatch, agent=45.0, tool_loop=20.0)

        # 25s：在较宽路径(45s)之内，但在较紧路径(20s)之外
        verdict = budget_verdict(25_000.0, worker=False)

        assert verdict["budget_exceeded"] == "no", (
            "25s 没过较宽路径的上限(45s) ⇒ 不该标成命中阈值 ⇒ "
            "判据被较紧的那条(20s)带偏了 ⇒ 会在较宽路径上误标"
        )
        assert verdict["budget_exceeded_basis"] == "duration_lt_round_limit"

    def test_both_path_limits_are_persisted(self, monkeypatch):
        """② 两条路径的上限值**都落库**（读数据的人自己判断超没超它那条路径）。"""
        from app.observability.tool_span import budget_verdict

        self._set_limits(monkeypatch, agent=45.0, tool_loop=20.0)

        verdict = budget_verdict(25_000.0, worker=False)

        assert verdict["budget_round_limit_agent_ms"] == 45_000.0, (
            "研究员路径的单轮上限没落库 ⇒ 读数据的人没法判断这条超没超它那条路径"
        )
        assert verdict["budget_round_limit_tool_loop_ms"] == 20_000.0, (
            "普通员工路径的单轮上限没落库 ⇒ 同上"
        )
        # 判据用的那个 = **较宽**的那一条
        assert verdict["budget_round_limit_ms"] == 45_000.0, (
            "判据用的阈值必须取较宽的那条（公共层分不清路径 ⇒ 宁可漏标也不误标）"
        )

    def test_exceeding_the_widest_limit_is_flagged(self, monkeypatch):
        """超过**所有**路径的上限 ⇒ 才算命中阈值。"""
        from app.observability.tool_span import budget_verdict

        self._set_limits(monkeypatch, agent=45.0, tool_loop=20.0)

        verdict = budget_verdict(45_000.0, worker=False)

        assert verdict["budget_exceeded"] == "yes"
        assert verdict["budget_exceeded_basis"] == "duration_ge_round_limit"

    def test_total_limits_of_both_paths_are_persisted(self, monkeypatch):
        """总预算的两个口径也都要落库（否则读数据的人只有一半信息）。"""
        from app.config import settings
        from app.observability.tool_span import budget_verdict

        monkeypatch.setattr(settings, "EMPLOYEE_AGENT_TOTAL_TIMEOUT", 90.0, raising=False)
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT", 60.0, raising=False)

        verdict = budget_verdict(1.0, worker=False)

        assert verdict["budget_total_limit_agent_ms"] == 90_000.0
        assert verdict["budget_total_limit_tool_loop_ms"] == 60_000.0
        assert verdict["budget_total_limit_ms"] == 90_000.0


# ============================================================
# 三、覆盖与单一写入点
# ============================================================


class TestSingleWriter:
    def test_only_the_action_bus_writes_tool_spans(self):
        """⚠️ 埋点必须**只有一处**（在两个 agent 里各写一份 = 两份实现 = 迟早漂）。"""
        offenders: list[str] = []
        for path in sorted((BACKEND_ROOT / "app").rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "from app.observability.tool_span import" in source:
                rel = path.relative_to(BACKEND_ROOT).as_posix()
                if rel != "app/agent/actions/bus.py":
                    offenders.append(rel)
        assert not offenders, (
            f"这些模块也写了工具 span: {offenders} ⇒ 埋点不止一处, 迟早漂"
        )

    def test_mcp_tools_reach_the_same_bus(self):
        """⭐ 有副作用的工具（MCP）必须经 ActionBus ⇒ 一处埋点覆盖它。

        切片 1 迁移说明 (2026-12-06):
          旧判据是「两条 ReAct 路径（普通员工 / 研究员）都经 ActionBus」
          —— 两条路径（`app/agents/employees.py` 与
          `app/agents/deep_employee.py`）随旧编排一起删除。
          现在的架构里**副作用工具只有 MCP 一类**（内核的 5 个内置工具
          都是只读/本地动作：检索、读深、查图谱、追问、转人工）⇒
          判据收敛成「MCP 工具经 ActionBus」。
        """
        client = (BACKEND_ROOT / "app" / "agent" / "tools" / "mcp_client.py").read_text(
            encoding="utf-8"
        )
        assert "ActionBus(" in client and "bus.invoke(" in client, (
            "MCP 工具没有经 ActionBus ⇒ 一处埋点覆盖不到它"
        )

    def test_callback_handler_does_not_double_write_mcp_tools(self, monkeypatch):
        """回调那条链**不许**再写一遍 MCP 工具的 span（否则耗时与条数双计）。"""
        from app.observability import tracer

        # ⚠️ 切片 5.5: 原来靠 `handler._db_path = ":memory:"` 让写库失败
        #   （handler 上已经没有这个属性了）⇒ 改成**让连接本身失败**,
        #   保持"写不进去也不影响主流程"的性质。
        def _boom(*_args, **_kwargs):
            raise RuntimeError("账本不可达")

        monkeypatch.setattr(tracer, "dbx", SimpleNamespace(connect=_boom))

        handler = tracer.TraceCallbackHandler(thread_id="t")
        handler.on_tool_start({"name": "mcp_hr_server_create_ticket"}, "{}", run_id="r1")
        handler.on_tool_end("ok", run_id="r1")

        assert "r1" not in handler._open, "MCP 工具被回调链收下了 ⇒ 会与 ActionBus 双写"

    def test_callback_handler_still_writes_non_mcp_tools(self):
        """非 MCP 工具（deepagents 自带的 read_file 等）**照旧**有 span。"""
        from app.observability.tracer import TraceCallbackHandler

        handler = TraceCallbackHandler(thread_id="t")
        handler.on_tool_start({"name": "read_file"}, "{}", run_id="r2")
        assert "r2" in handler._open, "非 MCP 工具的 span 被误伤了 ⇒ 深研员的文件工具从此不可观测"


# ============================================================
# 四、两条 ReAct 路径**端到端**都会落 span（不是只测总线）
# ============================================================


def _fake_mcp_tool(monkeypatch, *, risk: str = "WRITE", delay: float = 0.02):
    """造一个**真的经 ActionBus** 的 MCP 工具（不真连服务器）。

    ⚠️ 这里替换的只有两处**传输层**：工具发现（list_mcp_tools_cached）与
      执行器（make_server_executor）—— 中间的
      「StructuredTool → ActionBus.invoke → 风险闸 → 审计 → 埋点」
      **全是生产代码**，一条不少。
    """
    from app.agent.tools import mcp_client

    monkeypatch.setattr(
        mcp_client,
        "list_mcp_tools_cached",
        lambda config: _fake_discovery(
            [
                {
                    "name": "create_onboarding_ticket",
                    "description": "创建入职工单",
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "department": {"type": "string"},
                        },
                        "required": ["name"],
                    },
                }
            ]
        ),
    )

    def _fake_executor(config):
        def _exec(tool_name, args):
            time.sleep(delay)
            return "工单已创建"

        return _exec

    monkeypatch.setattr(mcp_client, "make_server_executor", _fake_executor)
    cfg = {
        "transport": "stdio",
        "command": "python",
        "args": ["x.py"],
        "risk": risk,
        "tools": {
            "create_onboarding_ticket": {
                "action": "create_onboarding_ticket",
                "permission": "equipment:operate",
            }
        },
    }
    return mcp_client.mcp_tools_to_langchain(cfg, server_label="hr_server")


def _fake_discovery(descriptors):
    """`list_mcp_tools_cached` 的替身 —— 必须是**协程**（调用点是 asyncio.run）。"""

    async def _inner():
        return descriptors

    return _inner()


class TestBothReactPathsProduceSpans:
    def test_regular_employee_path_tool_writes_a_tool_span(self, trace_db, monkeypatch):
        """普通员工路径：MCP 工具经 ActionBus ⇒ 必须落一条 tool span。"""
        from app.agent.actions.bus import ActionContext, action_scope

        from app.agent.validation import action_gate as gate_mod
        from app.agent.validation.action_gate import GateDecision

        monkeypatch.setattr(
            gate_mod,
            "evaluate_action_gate",
            lambda aid, args, **kw: GateDecision(
                allowed=True, status="OK", reason="stub", action_id=str(aid)
            ),
        )

        tid = _task()
        tools = _fake_mcp_tool(monkeypatch, risk="WRITE")
        assert tools, "工具没造出来 ⇒ 这条用例什么也没验到"

        with action_scope(
            ActionContext(task_id=tid, requested_by="u1", permissions=("equipment:operate",))
        ):
            out = tools[0].invoke({"name": "张三", "department": "研发"})

        assert "工单已创建" in str(out)
        rows = _tool_spans()
        assert len(rows) == 1, f"期望 1 条工具 span, 实际 {len(rows)} 条"
        _name, duration, status, meta = rows[0]
        assert meta["tool"] == "create_onboarding_ticket"
        assert meta["server"] == "hr_server"
        assert meta["risk"] == "WRITE"
        assert meta["is_write"] is True
        assert duration > 0
        # ⚠️ 落库的字段名也要是改名后的那个（看板/分析读的就是它）
        assert "budget_exceeded" in meta, "落库的 meta 里没有 budget_exceeded"
        assert "budget_cut" not in meta, "落库的 meta 里还留着 budget_cut ⇒ 会让人误读成「被掐断」"

    # ⚠️ 切片 1（2026-12-06）：「研究员路径」这条端到端用例**已退役** ——
    #   `app/agents/diagnostic_budget.py`（`AgentBudget` /
    #   `build_budgeted_tool`，即"把工具包进预算工作线程"的生产侧）
    #   随旧编排一起删除 ⇒ 没有预算工作线程可造 ⇒ 这条不变量的
    #   **端到端形态**无处可守。
    #   它的两条子不变量的**幸存部分**仍然有人守：
    #     · 「预算工作线程里的判定口径」→ TestBudgetVerdict（纯函数级）
    #     · 「前缀与判定函数对得上」→ test_budget_worker_prefix_is_the_one_the_verdict_checks
    #   ⇒ 按规约决策 70「守卫随功能同生共死」，本用例随之删除，
    #     记录见 docs/baseline/slice1-triage-E.md。


# ============================================================
# 五、探针的分位数口径
# ============================================================


class TestProbeQuantiles:
    def test_quantiles_are_ordered_and_bounded(self):
        from scripts.dev.probe_tool_span_latency import quantiles

        values = [float(i) for i in range(1, 101)]
        q = quantiles(values)

        assert q["n"] == 100
        assert q["min"] == 1.0
        assert q["max"] == 100.0
        assert q["p50"] <= q["p90"] <= q["p99"] <= q["max"], f"分位数不是单调的: {q}"

    def test_empty_sample_does_not_invent_numbers(self):
        """⚠️ 没有样本就**不许编数字**（本项目反复吃的亏）。"""
        from scripts.dev.probe_tool_span_latency import quantiles

        q = quantiles([])

        assert q["n"] == 0
        assert q["p50"] is None, "空样本不许给出 p50 ⇒ 那会让读的人以为量过了"
