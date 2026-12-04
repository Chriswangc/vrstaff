"""
workspace_server 真实通路测试 (见文件头规约说明)。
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

sys_path = os.path.join(os.path.dirname(__file__), "..", "..")
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

EXPECTED_TOOLS = {"read", "write", "edit"}


@pytest.fixture
def seeded_workspace_server(tmp_db_path, tmp_path):
    from app import config
    from app.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
    from app.api.extensions import _ensure_extensions_table, get_by_id
    from app.retrieval.mcp_client import make_server_executor
    from app.tasks import repo  # ensure_schema 见 app/tasks/repo.py

    _ensure_extensions_table()
    repo.ensure_schema()  # ⭐ task_actions / tasks 表不存在, 总线读幂等键会 OperationalError
    ws = tmp_path / "workspace"
    ws.mkdir()
    eid = "workspace_server"
    ext = get_by_id(eid)
    cfg = ext.config if isinstance(ext.config, dict) else json.loads(ext.config)
    cfg["env"] = {
        **cfg.get("env", {}),
        "WORKSPACE_DIR": str(ws),
        # ⭐⭐⭐ MCP 子进程 (stdio) 默认**继承**父进程的 env, 但 PYTHONPATH
        # 可能没在 pytest 环境里。子进程需要能找到 mcp_servers/_workspace.py。
        # 把 mcp_servers/ 目录绝对路径塞进 PYTHONPATH 是最稳的传法。
        "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "..", "mcp_servers"),
    }
    import sqlite3
    conn = sqlite3.connect(config.settings.SQLITE_PATH)
    try:
        conn.execute(
            "UPDATE extensions SET config = ? WHERE id = ?",
            (json.dumps(cfg, ensure_ascii=False), eid),
        )
        conn.commit()
    finally:
        conn.close()
    executor = make_server_executor({"id": eid, "type": "mcp", **cfg})
    return {
        "ws": ws,
        "executor": executor,
        "ActionBus": ActionBus,
        "ActionContext": ActionContext,
        "ActionRequest": ActionRequest,
        "action_scope": action_scope,
    }


@pytest.fixture
def task_ctx():
    # ⚠️ 每个测试独立 task_id —— 幂等键基于 (task_id, step_index, tool_name, args),
    # 同一 task_id 重复调用会被总线判 EXECUTED 但不重跑 executor,
    # 表现为"文件没改但断言 EXECUTED"——是真的, 是总线在保护幂等性。
    import uuid
    return {
        "task_id": f"task_ws_test_{uuid.uuid4().hex[:8]}",
        "step_index": 0,
        "requested_by": "admin",
    }


def _invoke(seeded, ctx, tool, args, risk="WRITE"):
    ActionBus = seeded["ActionBus"]
    ActionContext = seeded["ActionContext"]
    ActionRequest = seeded["ActionRequest"]
    action_scope = seeded["action_scope"]
    bus = ActionBus(executor=seeded["executor"])
    with action_scope(ActionContext(**ctx)):
        return bus.invoke(
            ActionRequest(
                task_id=ctx["task_id"],
                step_index=ctx["step_index"],
                requested_by=ctx["requested_by"],
                tool_name=tool,
                args=args,
                declared_risk=risk,
            )
        )


def test_registration_and_discovery(seeded_workspace_server):
    """D1+D2: 注册幂等, 风险档 WRITE, 绑 it_support。"""
    from app.api.extensions import _ensure_extensions_table, get_by_id

    _ensure_extensions_table()
    _ensure_extensions_table()
    ext = get_by_id("workspace_server")
    cfg = ext.config if isinstance(ext.config, dict) else json.loads(ext.config)
    assert cfg["risk"] == "WRITE"
    assert cfg["employee_id"] == "it_support"
    assert cfg["transport"] == "stdio"


def test_write_then_read_roundtrip(seeded_workspace_server, task_ctx):
    """D3: write 自动执行+落盘; read 读回验证。"""
    target = "config.ini"
    payload = "[main]\nlog_level = INFO\n"
    out_w = _invoke(
        seeded_workspace_server,
        task_ctx,
        "write",
        {"path": target, "content": payload},
    )
    assert out_w.status == "EXECUTED", out_w.error
    on_disk = (seeded_workspace_server["ws"] / target).read_text(encoding="utf-8")
    assert on_disk == payload

    out_r = _invoke(
        seeded_workspace_server, task_ctx,
        "read", {"path": target},
    )
    assert out_r.status == "EXECUTED"
    assert "log_level = INFO" in out_r.result


def test_edit_single_match(seeded_workspace_server, task_ctx):
    """D4: edit 单次匹配替换 ——
    用两行不同字符串确保 old_string 出现**恰好一次**。如果直接写
    "level=INFO\\nlevel=INFO\\n" 在某些平台会被 fold 成单行, 让 count=2
    触发非唯一拒绝 —— 那是另一条路径(test_edit_rejects_non_unique),
    不是我们要测的"替换恰好 1 处"语义。
    """
    seeded_workspace_server["ws"].joinpath("app.conf").write_text(
        "level=INFO\n", encoding="utf-8"
    )
    out = _invoke(
        seeded_workspace_server,
        task_ctx,
        "edit",
        {"path": "app.conf", "old_string": "level=INFO", "new_string": "level=WARN"},
    )
    assert out.status == "EXECUTED"
    txt = (seeded_workspace_server["ws"] / "app.conf").read_text(encoding="utf-8")
    assert txt == "level=WARN\n", f"应被替换为 WARN, 实际: {txt!r}"


def test_edit_rejects_non_unique(seeded_workspace_server, task_ctx):
    """D4: edit 出现 2 次且未开 replace_all → 拒绝, 文件不变。"""
    seeded_workspace_server["ws"].joinpath("a.txt").write_text("foo\nfoo\n", encoding="utf-8")
    out = _invoke(
        seeded_workspace_server,
        task_ctx,
        "edit",
        {"path": "a.txt", "old_string": "foo", "new_string": "bar", "replace_all": False},
    )
    assert out.status == "EXECUTED"
    assert "出现 2" in out.result
    assert (seeded_workspace_server["ws"] / "a.txt").read_text() == "foo\nfoo\n"


def test_edit_replace_all(seeded_workspace_server, task_ctx):
    """D4: edit + replace_all=True 全部替换。"""
    seeded_workspace_server["ws"].joinpath("a.txt").write_text("foo\nfoo\n", encoding="utf-8")
    out = _invoke(
        seeded_workspace_server,
        task_ctx,
        "edit",
        {"path": "a.txt", "old_string": "foo", "new_string": "bar", "replace_all": True},
    )
    assert out.status == "EXECUTED"
    assert (seeded_workspace_server["ws"] / "a.txt").read_text() == "bar\nbar\n"


def test_path_traversal_absolute_rejected(seeded_workspace_server, task_ctx):
    """D4: 绝对路径被拒 → executor 抛 WorkspaceError → bus 标 FAILED。"""
    out = _invoke(
        seeded_workspace_server,
        task_ctx,
        "write",
        {"path": "/etc/passwd", "content": "x"},
    )
    assert out.status == "FAILED", "absolute path 必须拒绝"


def test_path_traversal_dotdot_rejected(seeded_workspace_server, task_ctx):
    """D4: 含 .. 段被拒。"""
    out = _invoke(
        seeded_workspace_server,
        task_ctx,
        "write",
        {"path": "../escape.txt", "content": "x"},
    )
    assert out.status == "FAILED"


def test_resolve_workspace_unit(tmp_path):
    """D4 (单元层): 解析器三条防御。"""
    from mcp_servers._workspace import WorkspaceError, resolve_workspace_path

    root = tmp_path / "ws"
    root.mkdir()
    # 合法相对路径解析正确
    inside = root / "ok.txt"
    inside.write_text("ok")
    resolved = resolve_workspace_path("ok.txt", root)
    assert resolved == inside.resolve()
    # 绝对路径拒
    with pytest.raises(WorkspaceError):
        resolve_workspace_path(str(tmp_path / "ok.txt"), root)
    # .. 拒
    with pytest.raises(WorkspaceError):
        resolve_workspace_path("../escape.txt", root)


def test_read_truncates_large_file(seeded_workspace_server, task_ctx):
    """D5: 大文件被截断+标注, 不让审计说"成功"但实则不完整。"""
    big = "x" * (300 * 1024)
    seeded_workspace_server["ws"].joinpath("big.log").write_bytes(big.encode("utf-8"))
    out = _invoke(
        seeded_workspace_server,
        task_ctx,
        "read",
        {"path": "big.log"},
    )
    assert out.status == "EXECUTED"
    assert "截断" in out.result
    assert len(out.result.encode("utf-8")) <= 256 * 1024 + 200
