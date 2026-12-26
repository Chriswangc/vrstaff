"""
================================================================
测试: S4 · 中心型多智能体（主管 + 专家）编排
================================================================
覆盖验收项：
  · 委派预算纯函数 `check_dispatch`（深度 → 白名单 → 预算）与 `effective_max_steps`；
  · 主管 = 独立 3 节点内核实例：绑定 `dispatch_to_agent` + 全部声明 server 工具；
    专家 = 同一内核，但**没有** `dispatch_to_agent`、工具子集按包裁剪，
    无人值守（task_id / ask_user_enabled=False）不绑 `ask_user`；
  · `dispatch_to_agent` 端到端：主管调工具 → `tools` 节点跑子智能体 →
    子智能体输出过**自己的 safety**（带常驻条款）→ 结果回灌主管 →
    主管收尾再过自己的 safety；`delegations` 落账、SSE `agent` 事件 start/result；
  · 白名单拒绝（非白名单目标不触发子运行、不记委派）；
  · 专家试图再分派 ⇒ 未知工具（深度上限 1 由工具可见性兜住）；
  · `run_subagent` 给子运行挂 `TraceCallbackHandler`（span_meta 带
    agent_id / parent_agent / delegation_depth + 独立 thread_id）；
  · `GET /api/agents` 名册 + 能力视图（能力来自绑定配置而非静默降级为空）。
================================================================
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]


# ============================================================
# 测试替身：按智能体身份路由的剧本化假模型 + 假工具目录
# ============================================================

#: 系统提示里区分智能体的稳定标识（来自包内 persona 首句）
_AGENT_MARKERS = (
    ("ops_lead", "工业现场设备运维主管"),
    ("diagnostician", "故障诊断工程师"),
    ("maintenance_engineer", "设备检修工程师"),
    ("verifier", "检修验收工程师"),
)


def _agent_key(system_prompt: str) -> str:
    for key, marker in _AGENT_MARKERS:
        if marker in system_prompt:
            return key
    return "unknown"


class _BoundLLM:
    def __init__(self, parent: "_ScriptedLLM", tool_names: list[str]):
        self._parent = parent
        self._tool_names = tool_names

    def invoke(self, messages, **kwargs):
        return self._parent._answer(messages, self._tool_names)


class _ScriptedLLM:
    """按「系统提示里的身份标识」选剧本队列的假模型。"""

    def __init__(self, scripts: dict[str, list]):
        self.scripts = {k: list(v) for k, v in scripts.items()}
        self.calls: list[dict] = []

    def bind_tools(self, tools):
        return _BoundLLM(self, [t.name for t in tools])

    def invoke(self, messages, **kwargs):
        return self._answer(messages, [])

    def _answer(self, messages, tool_names: list[str]):
        system = getattr(messages[0], "content", "") if messages else ""
        key = _agent_key(str(system))
        self.calls.append(
            {"agent": key, "tools": list(tool_names), "messages": list(messages)}
        )
        queue = self.scripts.get(key)
        if not queue:
            raise AssertionError(f"智能体 {key!r} 没有剩余剧本（第 {len(self.calls)} 次调用）")
        return queue.pop(0)

    def tools_for(self, agent: str, nth: int = 0) -> list[str]:
        matched = [c for c in self.calls if c["agent"] == agent]
        return matched[nth]["tools"]


def _patch_get_llm(monkeypatch, fake):
    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: fake)


def _pack():
    from app.packs.loader import assert_valid_pack, load_pack
    from app.packs.runtime import get_active_pack

    try:
        return assert_valid_pack(load_pack(get_active_pack().root))
    except Exception:
        return get_active_pack()


def _install_fake_catalog(pack):
    """把包声明里的 server 装成**假**领域工具目录（不拉 MCP 子进程）。"""
    from app.agent.tools.pack_tools import discover_pack_tools, mcp_tool_name, set_catalog

    def _discover(binding):
        return [{"name": name} for name in (binding.tool_specs or {})]

    def _build(binding):
        out = []
        for name in binding.tool_specs or {}:
            full = mcp_tool_name(binding.server_id, name)
            out.append(
                SimpleNamespace(
                    name=full,
                    description=name,
                    invoke=lambda _args, _full=full: f"[FAKE_TOOL] {_full}",
                )
            )
        return out

    catalog = discover_pack_tools(pack, discover=_discover, build=_build)
    assert catalog.failed == {}, f"假目录构造失败: {catalog.failed}"
    set_catalog(catalog)
    return catalog


def _no_checkpointer(monkeypatch):
    import app.agent.kernel.router as router_mod

    async def _get():
        return None

    monkeypatch.setattr(router_mod, "get_checkpointer", _get)


def _tool_call(name: str, args: dict, call_id: str = "call-1"):
    return {
        "name": name,
        "args": args,
        "id": call_id,
        "type": "tool_call",
    }


# ============================================================
# 1. 纯函数：委派预算 / 工具步上限
# ============================================================


class TestDispatchBudget:
    def test_allows_supervisor_to_whitelisted_target(self):
        from app.agent.orchestration.budget import check_dispatch

        d = check_dispatch(
            "diagnostician",
            depth=0,
            used=0,
            whitelist=("diagnostician", "maintenance_engineer"),
        )
        assert d.allowed is True and d.reason == "ok"

    def test_depth_limit_is_checked_first(self):
        from app.agent.orchestration.budget import MAX_DELEGATION_DEPTH, check_dispatch

        assert MAX_DELEGATION_DEPTH == 1
        d = check_dispatch(
            "diagnostician", depth=1, used=0, whitelist=("diagnostician",)
        )
        assert d.allowed is False and d.reason == "delegation_depth_exceeded"

    def test_missing_and_non_whitelisted_target_rejected(self):
        from app.agent.orchestration.budget import check_dispatch

        assert check_dispatch("", depth=0, used=0, whitelist=("x",)).reason == "missing_target"
        d = check_dispatch("ghost", depth=0, used=0, whitelist=("diagnostician",))
        assert d.allowed is False and d.reason == "target_not_in_whitelist"

    def test_count_and_wall_clock_budget(self):
        from app.agent.orchestration.budget import DelegationBudget, check_dispatch

        b = DelegationBudget(max_delegations=2, max_seconds=30.0)
        assert check_dispatch("x", depth=0, used=1, whitelist=("x",), budget=b).allowed
        d = check_dispatch("x", depth=0, used=2, whitelist=("x",), budget=b)
        assert d.allowed is False and d.reason == "delegation_budget_exhausted"
        d2 = check_dispatch(
            "x", depth=0, used=0, elapsed_seconds=30.0, whitelist=("x",), budget=b
        )
        assert d2.allowed is False and d2.reason == "delegation_budget_exhausted"

    def test_effective_max_steps_precedence(self):
        from app.agent.orchestration.budget import effective_max_steps
        from app.config import settings

        assert effective_max_steps(8, override=3, fallback=12) == (3, "override")
        assert effective_max_steps(8, fallback=12) == (8, "agent")
        assert effective_max_steps(0, override=0, fallback=int(settings.AGENT_MAX_TOOL_STEPS)) == (
            int(settings.AGENT_MAX_TOOL_STEPS),
            "settings",
        )


# ============================================================
# 2. 独立内核实例：身份 / 工具子集 / ask_user
# ============================================================


class TestRunAgentIdentity:
    def test_specialist_tool_subset_excludes_dispatch_and_write_ops(self, monkeypatch):
        from langchain_core.messages import AIMessage

        pack = _pack()
        _install_fake_catalog(pack)
        fake = _ScriptedLLM(
            {
                "diagnostician": [
                    AIMessage(content="诊断结论：EQ-0001 温度超限，依据 EQ-SOP-001 §1.2 建议停机检修。")
                ]
            }
        )
        _patch_get_llm(monkeypatch, fake)

        from app.agent.orchestration.runtime import RunScope, run_agent

        res = asyncio.run(
            run_agent(
                "diagnostician",
                "诊断 EQ-0001 超温",
                pack=pack,
                scope=RunScope(conversation_id="conv-ident-diag"),
            )
        )
        assert res.agent_id == "diagnostician"
        assert list(res.delegations) == []
        tools = set(fake.tools_for("diagnostician"))
        assert "knowledge_search" in tools
        assert "transfer_to_human" in tools
        assert "mcp_equipment_data_get_equipment" in tools
        assert "mcp_ontology_semantic_list_objects" in tools
        assert "mcp_mechanism_rules_list_mechanisms" in tools
        assert "mcp_work_order_ops_set_load" not in tools, "专家未声明 work_order_ops"
        assert "dispatch_to_agent" not in tools, "专家不可再分派（深度上限 1）"
        # 对话上下文（无 task_id）⇒ 绑 ask_user
        assert "ask_user" in tools

    def test_supervisor_binds_dispatch_and_all_declared_servers(self, monkeypatch):
        from langchain_core.messages import AIMessage

        pack = _pack()
        _install_fake_catalog(pack)
        notice = pack.safety.always_notices[0].text.strip()
        fake = _ScriptedLLM(
            {
                "ops_lead": [
                    AIMessage(content="综合结论：EQ-0001 温度超限，依据 EQ-SOP-001 §1.2 建议停机检修。")
                ]
            }
        )
        _patch_get_llm(monkeypatch, fake)

        from app.agent.orchestration.runtime import RunScope, run_agent

        res = asyncio.run(
            run_agent(
                "ops_lead",
                "EQ-0001 超温怎么处置？",
                pack=pack,
                scope=RunScope(conversation_id="conv-ident-lead"),
            )
        )
        assert res.agent_id == "ops_lead"
        tools = set(fake.tools_for("ops_lead"))
        assert "dispatch_to_agent" in tools
        assert "mcp_work_order_ops_set_load" in tools
        assert "mcp_equipment_data_get_equipment" in tools
        assert "ask_user" in tools
        assert notice in res.answer, "主管答案必须过自己的 safety（常驻条款）"

    def test_unattended_run_does_not_bind_ask_user(self, monkeypatch):
        from langchain_core.messages import AIMessage

        pack = _pack()
        _install_fake_catalog(pack)
        fake = _ScriptedLLM(
            {
                "verifier": [
                    AIMessage(content="验收结论：期望状态与实际状态一致，依据 EQ-SOP-001 §1.2 通过。")
                ]
            }
        )
        _patch_get_llm(monkeypatch, fake)

        from app.agent.orchestration.runtime import RunScope, run_agent

        res = asyncio.run(
            run_agent(
                "verifier",
                "复核检修结果",
                pack=pack,
                scope=RunScope(
                    conversation_id="conv-ident-task",
                    task_id="task_ident_1",
                    task_action_scope=True,
                ),
                ask_user_enabled=False,
            )
        )
        assert res.agent_id == "verifier"
        tools = set(fake.tools_for("verifier"))
        assert "ask_user" not in tools, "无人值守（任务）不绑定 ask_user"
        assert "dispatch_to_agent" not in tools


# ============================================================
# 3. 委派端到端（主管 → 专家）
# ============================================================


class TestDispatchEndToEnd:
    def test_supervisor_delegates_and_child_output_passes_own_safety(self, monkeypatch):
        from langchain_core.messages import AIMessage, ToolMessage

        pack = _pack()
        _install_fake_catalog(pack)
        _no_checkpointer(monkeypatch)
        notice = pack.safety.always_notices[0].text.strip()

        parent_first = AIMessage(
            content="",
            tool_calls=[
                _tool_call(
                    "dispatch_to_agent",
                    {"agent_id": "diagnostician", "task": "诊断 EQ-0001 超温"},
                    "call-d1",
                )
            ],
        )
        parent_final = AIMessage(
            content="综合结论：EQ-0001 温度超限，依据 EQ-SOP-001 §1.2 建议停机检修。"
        )
        child_answer = AIMessage(
            content="诊断结论：EQ-0001 温度超限，依据 EQ-SOP-001 §1.2 建议停机检修。"
        )
        fake = _ScriptedLLM(
            {
                "ops_lead": [parent_first, parent_final],
                "diagnostician": [child_answer],
            }
        )
        _patch_get_llm(monkeypatch, fake)

        from app.agent.orchestration.runtime import RunScope, agent_event_sink, run_agent

        events: list[dict] = []

        async def _go():
            with agent_event_sink(events.append):
                return await run_agent(
                    "ops_lead",
                    "EQ-0001 超温怎么处置？",
                    pack=pack,
                    scope=RunScope(conversation_id="conv-dispatch-1", user_id="u1"),
                )

        res = asyncio.run(_go())

        assert [c["agent"] for c in fake.calls] == ["ops_lead", "diagnostician", "ops_lead"]
        assert res.agent_id == "ops_lead"
        assert res.raw_state.get("delegation_count") == 1

        # 委派账本
        assert len(res.delegations) == 1
        d = res.delegations[0]
        assert d["agent_id"] == "diagnostician"
        assert d["parent_agent"] == "ops_lead"
        assert d["task"] == "诊断 EQ-0001 超温"
        assert d["ok"] is True
        assert d["ms"] >= 0

        # 子智能体是独立上下文：只收到 System + Human(task)，没有父对话历史
        child_call = next(c for c in fake.calls if c["agent"] == "diagnostician")
        assert len(child_call["messages"]) == 2
        assert getattr(child_call["messages"][1], "content", "") == "诊断 EQ-0001 超温"
        assert "dispatch_to_agent" not in child_call["tools"]

        # 子智能体的输出过了自己的 safety（带常驻条款）才回到主管的工具消息里
        lead_final_call = [c for c in fake.calls if c["agent"] == "ops_lead"][1]
        tool_msgs = [m for m in lead_final_call["messages"] if isinstance(m, ToolMessage)]
        assert len(tool_msgs) == 1
        assert "诊断结论" in tool_msgs[0].content
        assert notice in tool_msgs[0].content, "子智能体答案未过自己的合规层"

        # 主管最终答案也过自己的 safety
        assert "综合结论" in res.answer
        assert notice in res.answer

        # SSE agent 事件：start + result
        assert [e["phase"] for e in events] == ["start", "result"]
        assert events[0]["agent_id"] == "diagnostician"
        assert events[0]["parent_agent"] == "ops_lead"
        assert events[0]["task"] == "诊断 EQ-0001 超温"
        assert events[1]["ok"] is True
        assert "诊断结论" in events[1]["summary"]

    def test_non_whitelisted_target_is_rejected_without_running_child(self, monkeypatch):
        from langchain_core.messages import AIMessage, ToolMessage

        pack = _pack()
        _install_fake_catalog(pack)
        _no_checkpointer(monkeypatch)

        fake = _ScriptedLLM(
            {
                "ops_lead": [
                    AIMessage(
                        content="",
                        tool_calls=[
                            _tool_call(
                                "dispatch_to_agent",
                                {"agent_id": "ghost_agent", "task": "不存在的专家"},
                                "call-ghost",
                            )
                        ],
                    ),
                    AIMessage(content="未找到可委派专家，基于现有信息作答。"),
                ]
            }
        )
        _patch_get_llm(monkeypatch, fake)

        from app.agent.orchestration.runtime import RunScope, agent_event_sink, run_agent

        events: list[dict] = []
        with agent_event_sink(events.append):
            res = asyncio.run(
                run_agent(
                    "ops_lead",
                    "试试委派给不存在的专家",
                    pack=pack,
                    scope=RunScope(conversation_id="conv-dispatch-ghost"),
                )
            )

        assert [c["agent"] for c in fake.calls] == ["ops_lead", "ops_lead"]
        assert res.delegations == []
        assert events == [], "被拒的委派不应下发 agent 事件"
        tool_msgs = [
            m for m in fake.calls[1]["messages"] if isinstance(m, ToolMessage)
        ]
        assert len(tool_msgs) == 1
        assert "不能分派给" in tool_msgs[0].content

    def test_specialist_cannot_dispatch_even_if_model_asks(self, monkeypatch):
        from langchain_core.messages import AIMessage, ToolMessage

        pack = _pack()
        _install_fake_catalog(pack)
        _no_checkpointer(monkeypatch)

        fake = _ScriptedLLM(
            {
                "diagnostician": [
                    AIMessage(
                        content="",
                        tool_calls=[
                            _tool_call(
                                "dispatch_to_agent",
                                {"agent_id": "verifier", "task": "再分派"},
                                "call-deep",
                            )
                        ],
                    ),
                    AIMessage(content="诊断结论：无法再分派，直接作答。"),
                ]
            }
        )
        _patch_get_llm(monkeypatch, fake)

        from app.agent.orchestration.runtime import RunScope, run_agent

        res = asyncio.run(
            run_agent(
                "diagnostician",
                "试着再分派",
                pack=pack,
                scope=RunScope(conversation_id="conv-dispatch-deep"),
            )
        )
        assert [c["agent"] for c in fake.calls] == ["diagnostician", "diagnostician"]
        assert res.delegations == []
        tool_msgs = [
            m for m in fake.calls[1]["messages"] if isinstance(m, ToolMessage)
        ]
        assert len(tool_msgs) == 1
        assert "未知工具" in tool_msgs[0].content or "[TOOL_ERROR]" in tool_msgs[0].content

    def test_verifier_tool_guard_unit_rules(self):
        from app.agent.tools.builtin import ToolContext, _dispatch_to_agent

        pack = _pack()
        sup = ToolContext(pack=pack, agent_id="ops_lead")
        ok = _dispatch_to_agent(sup, "diagnostician", "诊断 EQ-0001")
        assert ok.startswith("[DISPATCH]")
        payload = json.loads(ok[len("[DISPATCH]"):].strip())
        assert payload["agent_id"] == "diagnostician"
        assert payload["task"] == "诊断 EQ-0001"

        assert "不能分派给" in _dispatch_to_agent(sup, "ghost_agent", "t")
        assert "缺少目标专家" in _dispatch_to_agent(sup, "   ", "t")

        child = ToolContext(pack=pack, agent_id="diagnostician")
        assert "未被允许分派" in _dispatch_to_agent(child, "verifier", "t")

        deep = ToolContext(pack=pack, agent_id="ops_lead", delegation_depth=1)
        assert "深度上限" in _dispatch_to_agent(deep, "diagnostician", "t")

        full = ToolContext(
            pack=pack, agent_id="ops_lead", delegation_count=3, max_delegations=3
        )
        assert "委派次数已用尽" in _dispatch_to_agent(full, "diagnostician", "t")


# ============================================================
# 4. run_subagent 的 trace 标签（span_meta / 独立 thread_id）
# ============================================================


class TestRunSubagentTrace:
    def _patch_runtime(self, monkeypatch, captured, *, with_trace: bool):
        from app.agent.orchestration import runtime

        async def _fake_run_agent(agent_id, input_text, **kwargs):
            captured["agent_id"] = agent_id
            captured["input_text"] = input_text
            captured.update(kwargs)
            return runtime.AgentRunResult(agent_id=agent_id, answer="子结论")

        monkeypatch.setattr(runtime, "run_agent", _fake_run_agent)
        _no_checkpointer(monkeypatch)
        from app.observability import tracer

        monkeypatch.setattr(
            tracer,
            "current_trace_context",
            lambda: {"run_id": "run-trace-1"} if with_trace else None,
        )

    def test_span_meta_carries_agent_hierarchy_and_thread_id(self, monkeypatch):
        from app.agent.orchestration import runtime
        from app.observability.tracer import TraceCallbackHandler

        captured: dict = {}
        self._patch_runtime(monkeypatch, captured, with_trace=True)
        parent_state = {
            "conversation_id": "conv-trace-1",
            "task_id": "",
            "status": "EXECUTING",
            "user_permissions": ["equipment:read"],
        }
        res = asyncio.run(
            runtime.run_subagent(
                parent_state,
                target_agent_id="diagnostician",
                task="诊断 EQ-0001 超温",
                parent_agent_id="ops_lead",
            )
        )
        assert res.answer == "子结论"
        assert captured["agent_id"] == "diagnostician"
        assert captured["input_text"] == "诊断 EQ-0001 超温"
        assert captured["delegation_depth"] == 1
        assert captured["scope"].conversation_id == "conv-trace-1"
        cbs = captured["callbacks"]
        assert len(cbs) == 1
        handler = cbs[0]
        assert isinstance(handler, TraceCallbackHandler)
        assert handler.span_meta == {
            "agent_id": "diagnostician",
            "parent_agent": "ops_lead",
            "delegation_depth": 1,
        }
        assert handler.thread_id == "conv-trace-1:diagnostician"
        assert handler.run_id == "run-trace-1"

    def test_no_trace_context_means_no_trace_callbacks(self, monkeypatch):
        from app.agent.orchestration import runtime

        captured: dict = {}
        self._patch_runtime(monkeypatch, captured, with_trace=False)
        asyncio.run(
            runtime.run_subagent(
                {"conversation_id": "conv-trace-2", "status": "EXECUTING"},
                target_agent_id="verifier",
                task="复核",
                parent_agent_id="ops_lead",
            )
        )
        assert captured["callbacks"] == []


# ============================================================
# 5. GET /api/agents（名册 + 能力视图）
# ============================================================


class TestAgentsRosterApi:
    def test_roster_and_capabilities_are_pack_derived(self):
        from app.modules.tasks import router as tasks_api

        payload = tasks_api.list_agents(user=None)
        assert payload["supervisor"] == "ops_lead"
        agents = {a["agent_id"]: a for a in payload["agents"]}
        assert set(agents) == {"ops_lead", "diagnostician", "maintenance_engineer", "verifier"}

        lead = agents["ops_lead"]
        assert lead["role"] == "supervisor"
        assert lead["can_dispatch"] == ["diagnostician", "maintenance_engineer", "verifier"]
        assert lead["status"] == "idle"
        assert lead["stats"]["active"] == 0
        assert lead["stats"]["done_7d"] == 0
        caps = {c["server_id"]: c for c in lead["capabilities"]}
        assert set(caps) == {
            "equipment_data",
            "ontology_semantic",
            "mechanism_rules",
            "work_order_ops",
        }, "能力视图不能因读取失败而静默为空"
        wo_tools = {t["name"]: t for t in caps["work_order_ops"]["tools"]}
        assert "set_load" in wo_tools
        assert wo_tools["set_load"]["action"] == "set_load"
        assert wo_tools["set_load"]["permission"] == "equipment:operate"
        eq_tools = {t["name"]: t for t in caps["equipment_data"]["tools"]}
        assert "get_equipment" in eq_tools
        assert eq_tools["get_equipment"]["permission"] == "equipment:read"

        diag = agents["diagnostician"]
        assert diag["role"] == "specialist"
        assert diag["can_dispatch"] == []
        diag_servers = {c["server_id"] for c in diag["capabilities"]}
        assert "work_order_ops" not in diag_servers
        assert diag_servers == {"equipment_data", "ontology_semantic", "mechanism_rules"}
        assert set(diag["mcp_servers"]) == diag_servers

        maint = agents["maintenance_engineer"]
        assert "work_order_ops" in {c["server_id"] for c in maint["capabilities"]}
