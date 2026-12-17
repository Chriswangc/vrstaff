"""
================================================================
模块名: test_workspace_server.py
作用: workspace_server 真实通路测试（切片 2 · 2d 改走**包机制**）
================================================================
⭐ server 的配置从哪来
----------------------
  **切片 2 · 2d 之前**: server 定义在 **extensions 表**里
  （`_ensure_extensions_table()` 播种）⇒ 测试要自己建表、自己改配置、
  再从表里读回来 —— 而那份配置与产品真正读的那份**可能不是同一份**。
  **切片 2 · 2d 之后**: server 的归属搬进了**领域包**
  （`packs/<id>/pack.yaml` 的 `tools.builtin[]`）⇒ 测试造一个声明了
  `tools.builtin: [workspace]` 的包，用**产品代码**
  （`app.agent.tools.toolbinding.builtin_server_config`）算出传输配置
  ⇒ 测试与产品走**同一条**代码路径。

⭐ 随 2d 删除的断言（**只服务于旧机制**，不是行为退化）
--------------------------------------------------
  · 「`_ensure_extensions_table()` 调用两次不报错」—— 建表幂等是
    **数据库行**的性质，而 server 定义已不在库里 ⇒ 该断言随表一起删除
    （schema 的真相源现在是 Alembic，见 `tests/test_extension_readonly_pack_guard.py`）。
  · 「`extensions.config["employee_id"] == "it_support"`」—— 绑定写在
    **表的一列**里；新口径下绑定写在**包的 `employees[].tools`** ⇒
    同一性质改由 `bound_roles` / `allowed_server_ids` 断言（见下方
    `test_binding_to_a_role_is_declared_in_the_pack`），**一条都没丢**。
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

sys_path = os.path.join(os.path.dirname(__file__), "..", "..")
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

EXPECTED_TOOLS = {"read", "write", "edit"}


@pytest.fixture
def seeded_workspace_server(tmp_db_path, tmp_path, monkeypatch):
    """把「工作区」server 装成一个**包里声明的内置 server**（切片 2 · 2d）。

    ⭐ 旧形态: server 定义在 **extensions 表**里（`_ensure_extensions_table` 播种）
      ⇒ 本文件得自己去建表、改配置、再从表里读回来。
    ⭐ 新形态: server 归属**领域包** ⇒ 造一个声明了 `tools.builtin: [workspace]`
      的包, 用**产品代码**（`builtin_server_config`）算出传输配置
      ⇒ 测试和产品走**同一条**代码路径, 不再自己拼一份配置。
    """
    from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
    from app.packs.models import AgentSpec, Pack
    from app.agent.tools.toolbinding import builtin_server_config
    from app.agent.tools.mcp_client import make_server_executor
    from app.agent.tasks import repo  # ensure_schema 见 app/agent/tasks/repo.py

    repo.ensure_schema()  # ⭐ task_actions / tasks 表不存在, 总线读幂等键会 OperationalError
    ws = tmp_path / "workspace"
    ws.mkdir()
    # ⭐ 沙箱根与 PYTHONPATH 走**进程环境** ⇒ `builtin_server_config` 复制
    #   os.environ 时自然带上 ⇒ 审批重放链重建执行器时拿到的是**同一份**环境。
    monkeypatch.setenv("WORKSPACE_DIR", str(ws))
    # ⭐⭐⭐ MCP 子进程 (stdio) 的 PYTHONPATH 可能没在 pytest 环境里。
    #   子进程需要能找到 mcp_servers/_workspace.py ⇒ 把 mcp_servers/ 的
    #   绝对路径塞进 PYTHONPATH 是最稳的传法。
    monkeypatch.setenv(
        "PYTHONPATH", os.path.join(os.path.dirname(__file__), "..", "..", "mcp_servers")
    )

    # ⭐ 岗位也要在包里**声明绑定**（`employees[].tools`）—— 旧口径这条
    #   写在 extensions 表的一列里；新口径写在包里 ⇒ 同一个性质换地方断言。
    pack = Pack(
        id="it_support",
        name="IT 运维助手",
        builtin_tools=("workspace",),
        agents=(
            AgentSpec(
                id="it_support", name="IT 服务台", role="supervisor", tools=("workspace",)
            ),
        ),
        root=str(tmp_path),
    )
    cfg = builtin_server_config(pack, "workspace")
    executor = make_server_executor({"id": "workspace", "type": "mcp", **cfg})
    return {
        "ws": ws,
        "pack": pack,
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
    from app.agent.validation.action_gate import GateDecision

    bus = ActionBus(
        executor=seeded["executor"],
        gate=lambda aid, a: GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(aid)
        ),
    )
    with action_scope(ActionContext(**ctx)):
        return bus.invoke(
            ActionRequest(
                task_id=ctx["task_id"],
                step_index=ctx["step_index"],
                requested_by=ctx["requested_by"],
                tool_name=tool,
                args=args,
                declared_risk=risk,
                action_id=tool,
            )
        )


def test_pack_declared_binding_is_write_risk(seeded_workspace_server):
    """D1+D2: 包里声明的内置 server ⇒ 风险档 **WRITE** + stdio 传输。

    ⭐ 切片 2 · 2d 之后 server 的真身是**包**（不是 extensions 表）⇒
      这里断言的是 `server_configs(pack)` 算出来的那份绑定。
    ⭐ 风险档**只从 `config["risk"]` 取**（决策 27）⇒ 两处都要是 WRITE,
      否则 ActionBus 读的那份与界面显示的那份会漂。
    """
    from app.agent.tools.toolbinding import server_configs

    pack = seeded_workspace_server["pack"]
    bindings = {b.server_id: b for b in server_configs(pack)}
    assert "workspace" in bindings, "包里声明的内置 server 没有出现在绑定里"
    binding = bindings["workspace"]
    assert binding.builtin is True
    assert binding.risk == "WRITE"
    assert binding.config["transport"] == "stdio"
    assert binding.config["risk"] == "WRITE"
    assert not binding.error


def test_binding_to_a_role_is_declared_in_the_pack(seeded_workspace_server):
    """⭐ 「server 绑给哪个岗位」必须由**包**声明（旧口径写在表的一列里）。

    ⚠️ 为什么这条不许丢: 旧实现断言 `extensions.config["employee_id"]` ——
      绑定写在**数据库行**里; 2d 之后绑定写在包的 `employees[].tools` ⇒
      断言的**对象**换了，但「这个 server 归这个岗位管」这条性质**没换**
      ⇒ 性质照旧断言，只是读的地方换了。

    ⭐ 口径唯一定义处是 `app/packs.toolbinding`：
      · `bound_roles(pack)` —— server id → 绑了它的岗位 id 列表
      · `allowed_server_ids(pack, employee_id)` —— 某身份能用哪些 server
      两处必须**一致** ⇒ 界面上显示的绑定 = 实际能调用的 server。
    """
    from app.agent.tools.toolbinding import allowed_server_ids, bound_roles

    pack = seeded_workspace_server["pack"]
    roles = bound_roles(pack)
    assert "workspace" in roles, f"包里没有任何岗位绑定 workspace: {roles}"
    assert "it_support" in roles["workspace"], (
        f"it_support 没绑 workspace: {roles['workspace']}"
    )
    # 身份 → 允许的 server：绑了就能用（这是「绑定」真正生效的那一步）
    assert "workspace" in allowed_server_ids(pack, "it_support")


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
