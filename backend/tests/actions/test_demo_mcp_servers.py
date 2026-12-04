"""
================================================================
测试: 领域 demo MCP server (mcp_servers/*_server.py) 的真实通路
================================================================
P1 ⑦ "各自 MCP server" 的守卫测试。计划的员工不是只会检索——每个新员工
绑定一个真实的 stdio MCP server; 本文件验证的是**注册 → 发现 → 总线执行 →
状态落盘**这条链在真实子进程上成立(不是注入式假执行器)。

守的不变量:

  D1  内置注册幂等: ensure 重复运行不产生重复行; 绑定(employee_id)/风险档
      与 BUILTIN_MCP_SERVERS 声明一致 —— 绑定真相在 extensions.config
      (计划 §3), 拓展管理里可改
  D2  四个 server 都能被 tools/list 发现, 工具名与预期一致
  D3  WRITE 档(hr_server): 动作自动执行, 状态落盘
  D4  EXTERNAL 档(finance_server): 未审批动作不到 server; 批准后重放
      真正执行(server 状态变化可断言) —— 审批闭环的实弹验证
================================================================
"""

import json
import os
import sys

import pytest

# ⭐ 本文件**就是要真起 MCP stdio 子进程** ⇒ 豁免测试期的「MCP 子进程记账闸门」。
#   判据: 这个文件测的就是 MCP server 本体 / 真实通路 / 工具发现。
#   ⚠️ 豁免名单由 tests/test_mcp_spawn_guard.py 与实际用法对账 ——
#   贴个标签就能绕过后门, 所以名单必须是唯一真相源。
pytestmark = pytest.mark.real_mcp

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

#: 各 server 的预期工具(与 *_server.py 的 @srv.tool 逐字一致)
#: ⭐⭐⭐ 新增 workspace_server / shell_server 后, 这里必须同步扩;
#:   本测试是"注册 → 发现"链路的**结构性断言**, 不是单一 server 的功能测试。
EXPECTED_TOOLS = {
    "hr_server": ["query_employee_profile", "create_onboarding_ticket", "request_system_permission"],
    "finance_server": ["query_reimbursement_policy", "submit_reimbursement", "list_reimbursements"],
    "sales_server": ["register_lead", "query_opportunity", "update_opportunity_stage"],
    "ops_server": ["query_kpi", "generate_report_draft", "list_report_drafts"],
    "workspace_server": ["read", "write", "edit"],
    "shell_server": ["bash"],
}


@pytest.fixture
def seeded_env(tmp_db_path, tmp_path):
    """隔离库 + 注册内置 demo server。state_dir 交由各测试经 config.env 注入 ——
    ⭐ mcp SDK 的 stdio 启动用净化环境, os.environ 塞变量传不到 server
    子进程, 必须走 extensions.config 的 env 字段(SDK 会合并到净化环境上)。"""
    from app.api.extensions import ensure_builtin_mcp_servers

    state_dir = str(tmp_path / "mcp_state")
    ids = ensure_builtin_mcp_servers()
    assert sorted(ids) == sorted(EXPECTED_TOOLS), ids
    return {"ids": ids, "state_dir": state_dir}


def _config_for(ext_id: str, state_dir: str | None = None) -> dict:
    """取扩展源 config。state_dir 给定时注入 MCP_STATE_DIR —— ⭐ mcp SDK
    的 stdio 启动会用**净化环境**(只继承白名单变量), 普通环境变量传不进
    server 子进程; config.env 会**合并**到净化环境之上, 这是唯一的传法。
    """
    from app.api.extensions import get_by_id

    ext = get_by_id(ext_id)
    assert ext is not None, f"扩展源 {ext_id} 未种子化"
    assert ext.enabled, f"扩展源 {ext_id} 未启用"
    # get_by_id 经 _row_to_ext 已把 config 反序列化成 dict; 兼容字符串形态
    cfg = ext.config
    if isinstance(cfg, str):
        cfg = json.loads(cfg)
    if state_dir is not None:
        cfg = {**cfg, "env": {"MCP_STATE_DIR": state_dir}}
    return cfg


def test_seed_is_idempotent_upsert(seeded_env):
    """D1: 重复注册不产生重复行; 绑定(employee_id)/风险档与注册表一致。

    ⚠️ 库里还有 builtin 行(_ensure_extensions_table 会 INSERT OR IGNORE
      'WeKnora (内置)'), 所以断言的是 **demo 名单各自恰好一行**,
      不是全表行数。
    """
    from app.api.extensions import (
        BUILTIN_MCP_SERVERS,
        _conn,
        _ensure_extensions_table,
        ensure_builtin_mcp_servers,
    )

    ensure_builtin_mcp_servers()  # 第二次
    _ensure_extensions_table()
    conn = _conn()
    try:
        rows = conn.execute("SELECT name FROM extensions").fetchall()
    finally:
        conn.close()
    names = [r[0] for r in rows]
    for s in BUILTIN_MCP_SERVERS:
        assert names.count(s["name"]) == 1, (
            f"重复注册产生了重复行: {names}"
        )
    for s in BUILTIN_MCP_SERVERS:
        cfg = _config_for(s["id"])
        assert cfg["risk"] == s["risk"], f"{s['id']} 风险档与注册表不符"
        assert cfg["employee_id"] == s["employee_id"], (
            f"{s['id']} 的员工绑定与注册表不符 —— 绑定真相在 extensions.config"
        )


def test_discovery_finds_all_four_servers(seeded_env):
    """D2: 真实 stdio 子进程上 tools/list 全部命中。"""
    import asyncio

    from app.retrieval.mcp_client import list_mcp_tools

    for ext_id, expected in EXPECTED_TOOLS.items():
        tools = asyncio.run(list_mcp_tools(_config_for(ext_id)))
        got = {t["name"] for t in tools}
        for tool_name in expected:
            assert tool_name in got, f"{ext_id} 缺工具 {tool_name}: {got}"


def test_write_tool_auto_executes_and_persists(seeded_env):
    """D3: WRITE 档动作不经审批直接执行, server 状态(JSON)可断言。"""
    import json
    import os

    from app.actions.bus import ActionBus, ActionRequest
    from app.retrieval.mcp_client import make_server_executor
    from app.tasks import repo

    state_dir = seeded_env["state_dir"]
    repo.ensure_schema()
    tid = repo.create_task(
        title="新员工入职", employee_id="hr_assistant", source="manual", created_by="u1"
    )
    repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
    repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
    repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")

    bus = ActionBus(executor=make_server_executor(_config_for("hr_server", state_dir)))
    out = bus.invoke(
        ActionRequest(
            task_id=tid,
            tool_name="create_onboarding_ticket",
            args={"name": "王小明", "department": "研发部", "effective_date": "2026-10-15"},
            server_id="hr_server",
            declared_risk="WRITE",
            requested_by="u1",
            task_status="EXECUTING",
        )
    )
    assert out.executed and out.status == "EXECUTED", out

    state_file = os.path.join(state_dir, "hr.json")
    state = json.loads(open(state_file, encoding="utf-8").read())
    tickets = state["onboarding"]
    assert len(tickets) == 1, "工单没有真正写入 server 状态 —— '执行了'是假的"
    assert next(iter(tickets.values()))["department"] == "研发部"


def test_external_flow_parks_then_executes_after_approval(seeded_env):
    """D4: EXTERNAL 档实弹审批闭环 —— 未批不到 server; 批准重放真执行。"""
    import json
    import os
    from pathlib import Path

    from app.actions.bus import ActionBus, ActionRequest
    from app.retrieval.mcp_client import make_server_executor
    from app.tasks import repo

    state_dir = seeded_env["state_dir"]
    repo.ensure_schema()
    tid = repo.create_task(
        title="差旅报销", employee_id="finance", source="manual", created_by="u1"
    )
    repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
    repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
    repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")

    args = {"employee_name": "王小明", "amount": 860.0, "category": "差旅"}
    bus = ActionBus(executor=make_server_executor(_config_for("finance_server", state_dir)))
    req = ActionRequest(
        task_id=tid,
        tool_name="submit_reimbursement",
        args=args,
        server_id="finance_server",
        declared_risk="EXTERNAL",
        requested_by="u1",
        task_status="EXECUTING",
    )
    out = bus.invoke(req)
    assert out.needs_approval, out

    state_file = os.path.join(state_dir, "finance.json")
    assert not Path(state_file).exists(), "未审批的动作竟然到达了 server —— 风险闸失效"

    approval_id = repo.find_pending_approval_by_action(out.action_id)["id"]
    repo.decide_approval(approval_id, decided_by="boss", approve=True)
    # 同幂等键重放 → 审批恢复路径 → 真正执行
    out2 = bus.invoke(req)
    assert out2.executed and "REIMB-" in out2.result, out2

    state = json.loads(open(state_file, encoding="utf-8").read())
    reimbs = state["reimbursements"]
    assert len(reimbs) == 1 and next(iter(reimbs.values()))["amount"] == 860.0


def test_server_tool_invocation_is_idempotent_over_real_stdio(seeded_env):
    """同幂等键重复调用 → server 只执行一次(真实通路上验总线幂等)。"""
    from app.actions.bus import ActionBus, ActionRequest
    from app.retrieval.mcp_client import make_server_executor
    from app.tasks import repo

    state_dir = seeded_env["state_dir"]
    repo.ensure_schema()
    tid = repo.create_task(
        title="t", employee_id="ops", source="manual", created_by="u1"
    )
    repo.compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
    repo.compare_and_set_status(tid, from_status="PLANNING", to_status="PLANNED")
    repo.compare_and_set_status(tid, from_status="PLANNED", to_status="EXECUTING")

    req = ActionRequest(
        task_id=tid,
        tool_name="generate_report_draft",
        args={"title": "9 月运营月报", "metrics": "工单量=1103"},
        server_id="ops_server",
        declared_risk="READ",
        requested_by="u1",
        task_status="EXECUTING",
    )
    bus = ActionBus(executor=make_server_executor(_config_for("ops_server", state_dir)))
    a = bus.invoke(req)
    b = bus.invoke(req)
    assert a.executed and not b.executed and b.replayed
    assert a.result == b.result
