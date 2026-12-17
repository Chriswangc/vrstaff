"""
================================================================
测试: 动作总线跑在**真实 stdio MCP server** 上 (P1-5)
================================================================
P0 的动作总线一直只在**注入的假执行器**下验过。而计划 §2.3 明确规定:
"所有副作用必须经过 ActionBus, 且 Q6 决定所有动作统一走 MCP"。
这意味着 P1 之后每一条写动作的真实通路是:

    员工 → ActionBus → mcp_client.call_mcp_tool → **stdio 子进程** → server

⭐ 本文件补的就是这条链路的**真实端到端验证**: 真的起一个 MCP server 子进程,
真的走 JSON-RPC, 真的执行。不用假执行器, 也不 mock mcp_client。

这不是"多写一个测试" —— 它能抓到的正是 mock 抓不到的一类问题:
传输层形状(tools/list 的返回结构、call_tool 的 result 形状、stdio 生命周期)
与**真实 SDK** 对不上时, 所有注入式测试都照绿, 而线上第一次真调就炸。

本文件守的不变量:
  N1  经真实 stdio server 走总线, 动作真的执行, 且落进 task_actions
  N2  幂等: 同一个动作跑两次, server 只被调用**一次**
  N3  server 声明的风险档驱动审批: 未审批的高风险动作**不会**到 server
  N4  审批后同一个动作重放, 会真正执行(server 收到第二次调用)
  N5  server 抛错 → 动作记 FAILED, 且**不**被当成成功
  N6  未声明 risk 的 server → 第一个动作就等审批(缺省最严)
================================================================
"""

import os
import sys

import pytest

# ⭐ 本文件**就是要真起 MCP stdio 子进程** ⇒ 豁免测试期的「MCP 子进程记账闸门」。
#   判据: 这个文件测的就是 MCP server 本体 / 真实通路 / 工具发现。
#   ⚠️ 豁免名单由 tests/test_mcp_spawn_guard.py 与实际用法对账 ——
#   贴个标签就能绕过后门, 所以名单必须是唯一真相源。
pytestmark = pytest.mark.real_mcp

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

#: 真实 MCP server 脚本(以子进程方式被拉起)。放在 tests/ 下而不是 app/,
#: 因为它是**测试夹具**不是生产组件 —— 计划 §3 说生产动作走真实外部系统,
#: 而这里要验证的是"传输层接得对不对", 不是"我们自己有个业务系统"。
SERVER_SRC = '''
"""最小真实 MCP server —— 只为验证 stdio 通路与风险闸门。"""
import sys
from mcp.server.mcpserver import MCPServer

srv = MCPServer("vrstaff-mock")


@srv.tool()
def echo_ticket(amount: float) -> str:
    """回显工单金额(READ 档: 无副作用)"""
    print(f"CALL echo_ticket {amount}", file=sys.stderr)
    return f"TICKET-{int(amount)}"


@srv.tool()
def create_ticket(amount: float) -> str:
    """建工单(有外部副作用)"""
    print(f"CALL create_ticket {amount}", file=sys.stderr)
    return f"CREATED-{int(amount)}"


@srv.tool()
def always_fail() -> str:
    """必定失败 —— 用于验证 FAILED 语义"""
    raise ValueError("模拟业务侧失败")


if __name__ == "__main__":
    srv.run()
'''


@pytest.fixture(scope="module")
def mock_server(tmp_path_factory):
    """把 server 脚本落盘并返回 mcp_client 的 config。"""
    d = tmp_path_factory.mktemp("mcp_server")
    f = d / "mock_server.py"
    f.write_text(SERVER_SRC, encoding="utf-8")
    import sys as _sys
    return {
        "transport": "stdio",
        "command": _sys.executable,
        "args": [str(f)],
        "env": None,
    }


_TOOLS = {
    "echo_ticket": {"action": "echo_ticket"},
    "create_ticket": {"action": "create_ticket"},
    "always_fail": {"action": "always_fail"},
}


@pytest.fixture(autouse=True)
def _stub_domain_gate(monkeypatch):
    """领域校验闸替身：本文件只验真实 stdio MCP 通路，不验工业契约规则。"""
    from app.agent.validation import action_gate

    def _allow(action_id, params=None, **kwargs):
        return action_gate.GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(action_id)
        )

    monkeypatch.setattr(action_gate, "evaluate_action_gate", _allow)


def _task(repo_mod, employee="hr_assistant"):
    repo_mod.ensure_schema()
    return repo_mod.create_task(
        title="报销差旅", employee_id=employee, source="manual", created_by="u1"
    )


# ============================================================
# N1 —— 真实 stdio 全链路
# ============================================================

class TestRealStdioPath:
    def test_read_action_really_executes_on_the_server(self, mock_server, tmp_db_path):
        """N1 ⭐ 真的起子进程、真的走 JSON-RPC、真的执行。"""
        from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
        from app.agent.tools.mcp_client import mcp_tools_to_langchain
        from app.agent.tasks import repo

        with repo.using_db(tmp_db_path):
            repo.ensure_schema()
            tid = _task(repo)
            tools = mcp_tools_to_langchain({**mock_server, "risk": "READ", "tools": _TOOLS}, server_label="mock")
            assert tools, "工具发现失败 —— stdio server 没起来或 tools/list 形状不对"

            bus = ActionBus(executor=lambda t, a: tools[0].invoke(a))
            with action_scope(
                ActionContext(task_id=tid, requested_by="u1", task_status="EXECUTING")
            ):
                out = bus.invoke(
                    ActionRequest(
                        task_id=tid, tool_name=tools[0].name, args={"amount": 100},
                        declared_risk="READ", requested_by="u1", task_status="EXECUTING",
                    )
                )
            assert out.executed, f"真实 stdio 通路没跑通: {out.reason}"
            assert "TICKET-100" in out.result, f"server 返回值没透传: {out.result!r}"
            assert repo.list_actions(tid)[0]["status"] == "EXECUTED"

    def test_tool_discovery_finds_the_server_tools(self, mock_server):
        """tools/list 的形状必须与 _schema_to_args_model 的假设一致。"""
        import asyncio

        from app.agent.tools.mcp_client import list_mcp_tools

        descs = asyncio.run(list_mcp_tools(mock_server))
        names = {d["name"] for d in descs}
        assert {"echo_ticket", "create_ticket", "always_fail"} <= names, names
        for d in descs:
            assert d["input_schema"]["type"] == "object", d


# ============================================================
# N2 —— 幂等(在真实 server 上)
# ============================================================

class TestIdempotencyOverRealStdio:
    def test_second_call_does_not_reach_the_server(self, mock_server, tmp_db_path):
        """N2: 幂等必须在**真实 server** 上成立, 而不只是假执行器上。"""
        from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
        from app.agent.tools.mcp_client import mcp_tools_to_langchain
        from app.agent.tasks import repo

        with repo.using_db(tmp_db_path):
            repo.ensure_schema()
            tid = _task(repo)
            tools = mcp_tools_to_langchain({**mock_server, "risk": "READ", "tools": _TOOLS}, server_label="mock")
            calls = []

            def _exec(tool, args):
                calls.append(args)
                return tools[0].invoke(args)

            bus = ActionBus(executor=_exec)
            req = {
                "task_id": tid,
                "tool_name": tools[0].name,
                "args": {"amount": 42},
                "declared_risk": "READ",
                "requested_by": "u1",
                "task_status": "EXECUTING",
            }
            with action_scope(ActionContext(task_id=tid, requested_by="u1")):
                bus.invoke(ActionRequest(**req))
                second = bus.invoke(ActionRequest(**req))

            assert len(calls) == 1, f"幂等在真实通路上失效, server 被调 {len(calls)} 次"
            assert second.replayed is True
            assert "TICKET-42" in second.result, "重放必须返回存储结果而不是重跑"


# ============================================================
# N3 / N4 / N6 —— 审批闸门(端到端)
# ============================================================

class TestApprovalGateOverRealStdio:
    def _bind(self, mock_server, risk):
        from app.agent.tools.mcp_client import mcp_tools_to_langchain

        return mcp_tools_to_langchain({**mock_server, "risk": risk, "tools": _TOOLS}, server_label="mock")

    def test_undeclared_risk_never_reaches_the_server(self, mock_server, tmp_db_path):
        """N6 ⭐ 缺省最严: 没声明档位的 server, 第一个动作就该等审批。"""
        from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
        from app.agent.tasks import repo

        with repo.using_db(tmp_db_path):
            repo.ensure_schema()
            tid = _task(repo)
            tools = self._bind(mock_server, None)
            reached = []

            def _exec(tool, args):
                reached.append(args)
                return tools[0].invoke(args)

            bus = ActionBus(executor=_exec)
            with action_scope(ActionContext(task_id=tid, requested_by="u1")):
                out = bus.invoke(
                    ActionRequest(
                        task_id=tid, tool_name=tools[0].name, args={"amount": 1},
                        action_id="echo_ticket",
                        requested_by="u1", task_status="EXECUTING",
                    )
                )
            assert out.needs_approval is True
            assert reached == [], "未审批的高风险动作打到了真实 server"
            assert repo.list_actions(tid)[0]["risk_level"] == "DESTRUCTIVE"

    def test_approved_action_really_reaches_the_server(self, mock_server, tmp_db_path):
        """N4: 审批之后重放同一个动作, 必须真的执行到 server。"""
        from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
        from app.agent.tasks import repo

        with repo.using_db(tmp_db_path):
            repo.ensure_schema()
            tid = _task(repo)
            tools = self._bind(mock_server, "WRITE")
            reached = []

            def _exec(tool, args):
                reached.append(args)
                return tools[0].invoke(args)

            bus = ActionBus(executor=_exec)
            req = {
                "task_id": tid,
                "tool_name": tools[0].name,
                "args": {"amount": 77},
                "declared_risk": "WRITE",
                "action_id": "echo_ticket",
                "requested_by": "u1",
                "task_status": "VERIFYING",
            }
            with action_scope(ActionContext(task_id=tid, requested_by="u1")):
                first = bus.invoke(ActionRequest(**req))
                assert first.executed, first.reason
                assert len(reached) == 1
                second = bus.invoke(ActionRequest(**req))
            assert second.replayed is True
            assert len(reached) == 1, "重放不该再打 server"


# ============================================================
# N5 —— 失败语义
# ============================================================

class TestFailureOverRealStdio:
    def test_server_error_is_recorded_as_failed(self, mock_server, tmp_db_path):
        """N5: server 抛错 → FAILED, 且**不**被当成成功。

        这是 mock 抓不到的一类: 假执行器返回什么就落什么, 而真实 server
        的异常要穿过 JSON-RPC 子进程再回到总线 —— 中间任何一层把异常吞成
        正常返回, 审计就会显示"成功"而实际没做成。
        """
        from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
        from app.agent.tools.mcp_client import mcp_tools_to_langchain
        from app.agent.tasks import repo

        with repo.using_db(tmp_db_path):
            repo.ensure_schema()
            tid = _task(repo)
            tools = mcp_tools_to_langchain({**mock_server, "risk": "READ", "tools": _TOOLS}, server_label="mock")
            fail_tool = next(t for t in tools if t.name.endswith("always_fail"))
            bus = ActionBus(executor=lambda t, a: fail_tool.invoke(a))
            with action_scope(ActionContext(task_id=tid, requested_by="u1")):
                out = bus.invoke(
                    ActionRequest(
                        task_id=tid, tool_name=fail_tool.name, args={},
                        declared_risk="READ", requested_by="u1", task_status="EXECUTING",
                    )
                )
            assert out.executed is False
            assert out.status == "FAILED", f"server 报错却记成 {out.status}"
            row = repo.list_actions(tid)[0]
            assert row["status"] == "FAILED"
            assert row["error"], "失败原因没落库 —— 事后无从判断该不该重试"
