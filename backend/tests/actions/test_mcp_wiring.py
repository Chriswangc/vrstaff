"""
================================================================
测试: MCP 工具确实走 ActionBus (Slice 5b)
================================================================
Slice 2 立的 AST 守卫在 Slice 5b 之后豁免表已清空, 那证明的是
"不再有直连 MCP 的 StructuredTool"。本文件补上另一半 —— 证明**它确实
经过了总线**: 走完之后该有的副作用一个不少(审计行/审批/幂等/风险档)。

只验"没有绕过"是不够的: 万一有人把工具改成什么都不做, 守卫照样绿。

本文件守的不变量:

  W1  工具被调用后, task_actions 必须有一行, 且 server_id / tool_name /
      risk_level 都落对。**这是"所有副作用都有归属"的最后一米。**
  W2  没有任务上下文时**抛错**, 且不留下任何动作行。
      宁可失败也不许留下无归属的副作用 —— 那样事后查不出是谁干的。
  W3  风险档位取自 MCP server 配置 config["risk"]。
  W4  配置里没写 risk → 按 DESTRUCTIVE 处理(等审批), **MCP 不会被调用**。
  W5  已审批的高风险动作才会真正打到 MCP。
  W6  MCP 抛错 → 动作记 FAILED(**不是** EXECUTED)。
      曾经 _call 里 except 掉并返回错误字符串, 总线会把失败记成成功。
================================================================
"""

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

_TOOL_SPECS = {"create_ticket": {"action": "create_ticket"}}

_DESCRIPTOR = {
    "name": "create_ticket",
    "description": "创建工单",
    "input_schema": {
        "type": "object",
        "properties": {"amount": {"type": "number"}},
        "required": ["amount"],
    },
}


@pytest.fixture
def mcp(monkeypatch, tmp_db_path):
    """假 MCP 服务器 + 已建表的 repo。返回 (工具列表, 调用记录)。"""
    from app.agent.tools import mcp_client
    from app.agent.tasks import repo

    repo.ensure_schema()
    calls: list[tuple] = []

    async def _fake_list(_config):
        return [dict(_DESCRIPTOR)]

    async def _fake_call(_config, tool_name, tool_args):
        calls.append((tool_name, dict(tool_args)))
        return [{"title": "工单", "content": "TKT-1 已创建"}]

    monkeypatch.setattr(mcp_client, "list_mcp_tools", _fake_list)
    monkeypatch.setattr(mcp_client, "call_mcp_tool", _fake_call)

    # 领域校验闸替身：本文件只验 MCP 工具经 ActionBus 的接线，不验工业契约。
    from app.agent.validation import action_gate

    def _allow(action_id, params=None, **kwargs):
        return action_gate.GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(action_id)
        )

    monkeypatch.setattr(action_gate, "evaluate_action_gate", _allow)
    return mcp_client, calls


def _task(tmp_db_path):
    from app.agent.tasks import repo

    return repo.create_task(
        title="报销差旅", employee_id="hr_assistant", source="manual", created_by="u1"
    )


def _ctx(task_id, **over):
    from app.agent.actions.bus import ActionContext

    kw = {"task_id": task_id, "requested_by": "u1", "task_status": "EXECUTING"}
    kw.update(over)
    return ActionContext(**kw)


# ============================================================
# W1 / W3 —— 走总线并留痕
# ============================================================


class TestToolGoesThroughBus:
    def test_action_row_is_written(self, mcp, tmp_db_path):
        """W1: 调用工具后审计表有一行, 且各字段落对。"""
        from app.agent.actions.bus import action_scope
        from app.agent.tasks import repo

        mcp_client, calls = mcp
        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"risk": "WRITE", "tools": _TOOL_SPECS}, server_label="hr")
        assert len(tools) == 1

        with action_scope(_ctx(tid)):
            out = tools[0].invoke({"amount": 100})

        assert "TKT-1" in out
        rows = repo.list_actions(tid)
        assert len(rows) == 1, "工具走了总线却没有留下审计行"
        assert rows[0]["server_id"] == "hr"
        assert rows[0]["tool_name"] == "create_ticket"
        assert rows[0]["risk_level"] == "WRITE"
        assert rows[0]["status"] == "EXECUTED"
        assert calls == [("create_ticket", {"amount": 100})]

    def test_second_identical_call_replays(self, mcp, tmp_db_path):
        """幂等穿过工具层依然成立。"""
        from app.agent.actions.bus import action_scope
        from app.agent.tasks import repo

        mcp_client, calls = mcp
        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"risk": "WRITE", "tools": _TOOL_SPECS}, server_label="hr")

        with action_scope(_ctx(tid)):
            tools[0].invoke({"amount": 100})
            out2 = tools[0].invoke({"amount": 100})

        assert len(calls) == 1, "重放又把 MCP 打了一次"
        assert len(repo.list_actions(tid)) == 1
        assert "TKT-1" in out2


# ============================================================
# W2 —— 无上下文必须失败
# ============================================================


class TestNoContextMeansNoAction:
    def test_missing_context_raises(self, mcp, tmp_db_path):
        from app.agent.tasks import repo

        mcp_client, calls = mcp
        tools = mcp_client.mcp_tools_to_langchain({"risk": "WRITE", "tools": _TOOL_SPECS}, server_label="hr")

        with pytest.raises(RuntimeError, match="动作上下文未绑定"):
            tools[0].invoke({"amount": 100})

        assert calls == [], "无上下文竟然真的打到了 MCP"
        assert repo.list_tasks() == [], "无上下文竟然留下了任务相关的副作用"

    def test_context_is_restored_after_scope(self, mcp, tmp_db_path):
        """作用域退出后上下文必须复原, 不能泄漏给下一个请求。"""
        from app.agent.actions.bus import action_scope, current_action_context

        mcp_client, _ = mcp
        tid = _task(tmp_db_path)
        assert current_action_context() is None
        with action_scope(_ctx(tid)):
            assert current_action_context() is not None
        assert current_action_context() is None


# ============================================================
# W3 / W4 / W5 —— 风险档位来自 MCP server 配置
# ============================================================


class TestRiskComesFromServerConfig:
    def test_undeclared_risk_waits_and_never_calls_mcp(self, mcp, tmp_db_path):
        """W4: 没写 risk 的新 server, 第一个动作就得等审批, 且 MCP 不会被触达。"""
        from app.agent.actions.bus import action_scope
        from app.agent.tasks import repo

        mcp_client, calls = mcp
        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"tools": _TOOL_SPECS}, server_label="hr")

        with action_scope(_ctx(tid)):
            out = tools[0].invoke({"amount": 100})

        assert "待审批" in out, f"没写 risk 竟然直接执行了: {out!r}"
        assert calls == [], "未审批的不可逆动作打到了 MCP"
        assert repo.list_actions(tid)[0]["status"] == "PENDING_APPROVAL"
        assert repo.list_actions(tid)[0]["risk_level"] == "DESTRUCTIVE"

    def test_external_declared_risk_waits(self, mcp, tmp_db_path):
        from app.agent.actions.bus import action_scope

        mcp_client, calls = mcp
        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"risk": "EXTERNAL", "tools": _TOOL_SPECS}, server_label="hr")

        with action_scope(_ctx(tid)):
            out = tools[0].invoke({"amount": 100})

        assert "待审批" in out
        assert calls == []

    def test_approved_high_risk_reaches_mcp(self, mcp, tmp_db_path):
        """W5"""
        from app.agent.actions.bus import action_scope

        mcp_client, calls = mcp
        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"risk": "DESTRUCTIVE", "tools": _TOOL_SPECS}, server_label="hr")

        with action_scope(_ctx(tid, approved_by="boss")):
            out = tools[0].invoke({"amount": 100})

        assert "TKT-1" in out
        assert calls == [("create_ticket", {"amount": 100})]

    def test_self_approval_is_blocked_at_the_tool_layer(self, mcp, tmp_db_path):
        from app.agent.actions.bus import action_scope
        from app.agent.tasks import repo

        mcp_client, calls = mcp
        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"risk": "DESTRUCTIVE", "tools": _TOOL_SPECS}, server_label="hr")

        with action_scope(_ctx(tid, approved_by="u1")):
            out = tools[0].invoke({"amount": 100})

        assert "被拒" in out, f"自审批竟然过了: {out!r}"
        assert calls == []
        assert repo.list_actions(tid)[0]["status"] == "REJECTED"


# ============================================================
# W6 —— MCP 失败要记 FAILED
# ============================================================


class TestMcpFailureIsRecordedAsFailed:
    def test_mcp_exception_marks_the_action_failed(self, mcp, tmp_db_path, monkeypatch):
        """W6: MCP 抛错时动作记 FAILED, 而不是 EXECUTED。

        曾经 _call 里 except 掉并返回 "[MCP 工具错误] ..." 文本, 总线于是把
        这条记成 EXECUTED —— 审计里看起来一切正常, 实际压根没跑成。
        """
        from app.agent.actions.bus import action_scope
        from app.agent.tasks import repo

        mcp_client, _ = mcp

        async def _boom(_config, _tool_name, _tool_args):
            raise RuntimeError("mcp server 不可达")

        monkeypatch.setattr(mcp_client, "call_mcp_tool", _boom)

        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"risk": "WRITE", "tools": _TOOL_SPECS}, server_label="hr")

        # ⭐ 失败以**异常**穿透, 不是渲染成文本返回。
        #   LangChain 的 Tool.invoke 契约就是"失败抛异常", ToolNode/Agent 靠
        #   捕获它做错误恢复; 返回"成功文本"会让 Agent 拿着失败当结果继续决策。
        #   这一条是被 tests/actions/test_real_mcp_path.py 逼出来的: 真实 MCP
        #   server 把失败包成 is_error 的**正常返回**, 于是总线记了 FAILED,
        #   但 _call 把它渲染成"[动作失败]..."正常交回 —— 账本说失败、Agent
        #   以为成功。判断必须在渲染**之前**。
        with action_scope(_ctx(tid)), pytest.raises(RuntimeError, match="mcp server 不可达"):
            tools[0].invoke({"amount": 100})

        row = repo.list_actions(tid)[0]
        assert row["status"] == "FAILED", f"失败被记成了 {row['status']!r}"
        assert "mcp server 不可达" in (row["error"] or ""), "失败原因没落库"


class TestAsyncToolPath:
    """异步工具路径 (StructuredTool.coroutine, LangGraph ainvoke 下走这条)。

    ⭐ 真 bug (2026-11-06, mypy [return-value] 揪出): `_acall` 曾把**未 await**
       的 `_aexecutor` 协程对象直接当 executor 返回值交给同步总线 ⇒
       outcome.result 是 coroutine, 渲染层把它字符串化 ⇒ 异步调用拿到
       "<coroutine ...>" 一类的垃圾, 而账本记 EXECUTED —— 审计与实际分叉。
       既有用例全是同步路径 (func=_call), 这个洞从未被跑到。
    """

    def test_coroutine_path_runs_the_real_result(self, mcp, tmp_db_path):
        """coroutine 路径必须真执行并返回真结果, 不是协程对象的字符串化。

        能红证明: 把 `_acall` 的 executor 还原成
        `lambda t, a: _aexecutor(t, a)` (协程未跑完) ⇒ 本测试红
        (登记于 scripts/dev/verify_e2e_catches_regressions.py)。
        """
        from app.agent.actions.bus import action_scope
        from app.agent.tasks import repo

        mcp_client, calls = mcp
        tid = _task(tmp_db_path)
        tools = mcp_client.mcp_tools_to_langchain({"risk": "WRITE", "tools": _TOOL_SPECS}, server_label="hr")
        assert tools[0].coroutine is not None, "工具没有 coroutine 分支可测"

        with action_scope(_ctx(tid)):
            # ⚠️ StructuredTool.coroutine 是裸 _acall(**kwargs) —— 参数走关键字
            out = asyncio.run(tools[0].coroutine(amount=100))

        assert isinstance(out, str) and "TKT-1" in out, (
            f"异步路径必须返回真结果, 实际: {out!r}"
        )
        assert "coroutine" not in out.lower(), "结果里混进了协程对象的字符串化"
        rows = repo.list_actions(tid)
        assert rows[0]["status"] == "EXECUTED"
        assert calls == [("create_ticket", {"amount": 100})], "协程必须真跑完 (calls 才有记录)"
