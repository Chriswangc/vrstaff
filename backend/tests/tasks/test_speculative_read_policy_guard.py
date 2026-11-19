"""
============================================================
守卫: 投机只读预跑的**可用性事实表**(批次 B3)
============================================================

问题(AI 应用工程师 探针实测):
  `it_support` 名下 risk=READ 的 MCP server 数 = 0
  (只有 workspace_server=WRITE、shell_server=DESTRUCTIVE)
  ⇒ 投机任务执行时拿到的每个 MCP 工具都会被投机 READ 闸 DENY
  ⇒ "投机在跑"其实什么都做不了。

⚠️ 本守卫**不改 profile 的意图-工具声明**(那是产品裁定), 只把**现状**
  钉成可执行的断言: 哪天有人改了绑定, 这条守卫会红, 提示"事实表变了,
  要更新面板文案/演示口径"。

守的不变量:
  R1  投机判据覆盖的意图与受理员工映射(troubleshoot/claim ⇒ it_support)
  R2  ⭐ 事实表: it_support 名下 READ 档 server 数 = 0 ⇒ 只读预跑不可用
      (usable=False, allowed_tools=[])
  R3  ⭐ 正向对照: 绑一个 READ 档 server 后 ⇒ usable=True
      (证明这条诊断不是恒假的 —— 否则它就没有信息量)
  R4  ⭐ 缺 risk 声明的 server 按**最严档**算(不得静默当 READ)
  R5  ⭐ 不可用 ⇒ 该员工名下每个 server 的档位都会被投机 READ 闸 DENY
      (事实表与闸门行为对得上, 不是两张皮)
  R6  ⭐ 观测端点的 speculative.read_policy 说真话(字段在、值一致)
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app.api.extensions import _ensure_extensions_table

    _ensure_extensions_table()
    yield


def _add_server(server_id: str, *, risk: str | None, employee_id: str) -> None:
    """插一个 MCP server 绑定(直接写 extensions 表, 与拓展管理页写的是同一处)。"""
    import sqlite3

    from app.config import settings as cfg

    cfg_blob: dict = {"transport": "stdio", "employee_id": employee_id}
    if risk is not None:
        cfg_blob["risk"] = risk
    conn = sqlite3.connect(cfg.SQLITE_PATH)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO extensions "
            "(id, name, description, type, config, enabled, status, created_at, updated_at) "
            "VALUES (?, ?, '', 'mcp', ?, 1, 'unknown', '2026-01-01T00:00:00+00:00', "
            "'2026-01-01T00:00:00+00:00')",
            (server_id, server_id, json.dumps(cfg_blob)),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- R1
def test_speculative_intents_map_to_known_employees():
    """R1: 投机判据覆盖的意图 → 受理员工(troubleshoot/claim ⇒ it_support)。"""
    from app.agents import speculative

    assert speculative.SPECULATIVE_INTENTS == frozenset({"troubleshoot", "claim"})
    assert speculative.employee_for_intent("troubleshoot") == "it_support"
    assert speculative.employee_for_intent("claim") == "it_support"
    assert speculative.speculative_employee_ids() == ("it_support",)


# ---------------------------------------------------------------- R2
def test_fact_table_it_support_has_no_read_server():
    """R2: 事实表 —— it_support 名下 READ 档 server 数 = 0 ⇒ 只读预跑不可用。"""
    from app.agents import speculative

    policy = speculative.read_policy("it_support")
    assert policy["degraded"] is False, policy
    assert policy["read_servers"] == 0, (
        f"it_support 名下竟有 READ 档 server: {policy} —— "
        "事实表变了, 请同步更新面板文案与演示口径"
    )
    assert policy["write_servers"] >= 1, f"内置 workspace_server(WRITE) 不见了: {policy}"
    assert policy["destructive_servers"] >= 1, f"内置 shell_server(DESTRUCTIVE) 不见了: {policy}"
    assert policy["usable"] is False, "没有 READ 档 server 却说可用 —— 面板会给出假承诺"
    assert policy["allowed_tools"] == [], "没有 READ server ⇒ 可用工具确定为空"
    assert policy["blocked_reason"], "不可用时必须给出人话原因(前端原文展示)"


# ---------------------------------------------------------------- R3
def test_fact_table_turns_usable_when_read_server_bound():
    """R3: 正向对照 —— 绑一个 READ 档 server 后 ⇒ usable=True。"""
    from app.agents import speculative

    _add_server("probe_read_server", risk="READ", employee_id="it_support")
    policy = speculative.read_policy("it_support")
    assert policy["read_servers"] == 1, policy
    assert policy["usable"] is True, "有 READ 档 server 却说不可用 —— 诊断恒假就没信息量"
    # 本端点不做 MCP 工具发现 ⇒ 工具名是**未知**(None), 不猜
    assert policy["allowed_tools"] is None, (
        "有 READ server 时工具名应是未知(None), 而不是假装知道"
    )


# ---------------------------------------------------------------- R4
def test_missing_risk_is_treated_as_most_strict():
    """R4: 缺 risk 声明的 server 按最严档算(不得静默当 READ)。"""
    from app.agents import speculative

    _add_server("probe_norisk_server", risk=None, employee_id="probe_employee")
    policy = speculative.read_policy("probe_employee")
    assert policy["read_servers"] == 0, policy
    assert policy["destructive_servers"] == 1, (
        f"缺 risk 的 server 必须按最严档算: {policy} —— "
        "缺省宽松 = 静默越权"
    )
    assert policy["usable"] is False


# ---------------------------------------------------------------- R5
def test_unusable_employee_servers_are_all_denied_by_the_gate():
    """R5: 不可用 ⇒ 名下每个 server 的档位都会被投机 READ 闸 DENY。"""
    from app.agents import speculative

    policy = speculative.read_policy("it_support")
    assert policy["usable"] is False, "前置条件变了(有 READ server 了), 本守卫要重写"
    assert policy["servers"], "事实表里必须列得出名下 server"
    for server in policy["servers"]:
        reason = speculative.speculative_read_only_guard(
            task_source="speculative", risk_level=server["risk"]
        )
        assert reason is not None, (
            f"{server['id']}({server['risk']}) 竟然能过投机 READ 闸 —— "
            "事实表与闸门对不上"
        )


# ---------------------------------------------------------------- R6
def test_autonomy_endpoint_carries_read_policy():
    """R6: 观测端点的 speculative.read_policy 说真话。"""
    from app.agents import speculative
    from app.api import admin as admin_api
    from app.api import auth as auth_api
    from app.api import autonomy as autonomy_api
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(autonomy_api.router)
    with TestClient(app) as client:
        pwd = admin_api.seed_initial_admin()
        assert pwd is not None
        r = client.post("/api/auth/login", json={"username": "admin", "password": pwd})
        assert r.status_code == 200, r.text
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        resp = client.get("/api/observability/autonomy", headers=headers)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    policy = body["speculative"]["read_policy"]
    assert policy, "投机段必须带 read_policy —— 否则面板说不清'它在跑但跑不出东西'"
    assert policy["employee_ids"] == ["it_support"], policy
    assert policy["usable"] is False, policy
    assert policy["allowed_tools"] == [], policy
    assert policy["blocked_reason"], policy
    assert policy["risk_counts"]["it_support"]["READ"] == 0, policy
    # 与直接调用诊断函数的结果一致(端点不许另算一套口径)
    assert policy["risk_counts"] == speculative.speculative_read_policy()["risk_counts"]
