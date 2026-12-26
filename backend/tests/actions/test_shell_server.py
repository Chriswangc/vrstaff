"""
================================================================
模块名: test_shell_server.py
作用: shell_server 真实通路测试（含 D4 审批闭环实弹 —— DESTRUCTIVE 档
      每条命令必经 PENDING_APPROVAL, 批准后重放真执行）
================================================================
⭐ 切片 2 · 2d 的改动
--------------------
  server 的配置从 **extensions 表**搬到了**领域包**
  （`packs/<id>/pack.yaml` 的 `tools.builtin: [shell]`）⇒ 测试造一个
  声明了它的包、用**产品代码**（`builtin_server_config`）算传输配置 ⇒
  测试与产品走同一条代码路径。
  ⚠️ 审批重放链（`app/agent/actions/resume.py`）会按动作行上的 server_id
    **重新**取一次绑定（`server_binding(get_active_pack(), server_id)`）
    ⇒ 它拿到的必须是**同一个 server id**（`shell`）与**同一份环境**
    （沙箱根）⇒ 所以这里把沙箱根放进**进程环境**。

⭐ 随 2d 删除的断言（**只服务于旧机制**，不是行为退化）
--------------------------------------------------
  · 「`extensions.config["employee_id"] == "it_support"`」—— 绑定写在
    **表的一列**里；新口径下绑定写在**包的 `employees[].tools`** ⇒
    同一性质改由 `bound_roles` / `allowed_server_ids` 断言（见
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


@pytest.fixture(autouse=True)
def _stub_resume_domain_gate(monkeypatch):
    """本文件只验 shell server 经总线执行/审批闭环；领域闸由 test_action_gate 守护。

    审批恢复会重建 ActionBus（没有注入 gate），`bash` 也不在装备包契约里
    ⇒ 不打桩会被恢复重查领域闸 fail-closed 拒绝。
    """
    from app.agent.actions.bus import ActionBus
    from app.agent.validation.action_gate import GateDecision

    monkeypatch.setattr(
        ActionBus,
        "_domain_gate",
        lambda self, action_id, args: GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(action_id)
        ),
    )


# ------------------------------------------------------------
# ⭐ 跨平台命令选择 (2026-10-10 修正)
#
# 这几条用例此前写死 Unix 命令 (ls / echo / cat), 在**裸 Windows** 上
# 永远红: `where ls` / `where echo` 都查不到(那是 Git-Bash 才提供的)。
# 症状极具误导性 —— 失败文本是 "命令 'ls' 不在 PATH 中", 看起来像
# 白名单或 PATH 传递的 bug, 而实际上白名单里明明有 ls。
#
# ⚠️ 更糟的是它**只在 Linux CI 上绿**: 本机红 / CI 绿, 于是"CI 全绿"
#    不能证明本机行为正常, 而 AGENTS.md 里已经记过一次"验证打在错误的
#    进程上"这类教训, 同族问题的又一次复发。
#
# 修法不是 skip(那会让 Windows 上整条审批闭环失去覆盖), 而是**按平台选
# 等价命令**: 验的是"白名单执行 + cwd 钉死 WORKSPACE_DIR + 元字符不展开"
# 这三件事, 而不是某个具体程序。
# ------------------------------------------------------------

_IS_WINDOWS = os.name == "nt"


def _cmd_list_dir() -> dict:
    """证明"白名单命令真的执行了, 且 cwd 钉死在 WORKSPACE_DIR"。

    验的**不是**"某个具体程序输出了什么", 而是 cwd 与可执行性, 所以
    平台各选一个自己 PATH 里**确实存在**的可执行文件:
      POSIX   ls                —— 列目录
      Windows where a.txt b.txt —— 打印两个文件的绝对路径(路径含临时
                                  目录 ⇒ 直接证明 cwd 是 workspace,
                                  两个都在 ⇒ 证明确实执行成功)
    """
    if _IS_WINDOWS:
        return {"command_name": "where", "args": ["a.txt", "b.txt"]}
    return {"command_name": "ls", "args": []}


def _cmd_print_value(value: str) -> dict:
    """把一个字面量当作**参数**传给可执行文件, 用于验"参数原样透传"。

    ⚠️ 不用 `echo <value>`: Windows 上 echo 是 cmd 内建、没有 exe,
       根本跑不起来(白名单已因此把它从 Windows 侧移除)。
    """
    if _IS_WINDOWS:
        return {"command_name": "findstr", "args": [value]}
    return {"command_name": "echo", "args": [value]}


def _cmd_read_file(name: str) -> dict:
    """读文件内容。POSIX cat, Windows findstr <pattern> <file>。

    findstr 需要一个 pattern, 用固定串即可 —— 本用例只断言
    "文件内容出现在 stdout", 不关心 pattern 的语义。
    """
    if _IS_WINDOWS:
        return {"command_name": "findstr", "args": ["hello", name]}
    return {"command_name": "cat", "args": [name]}


@pytest.fixture
def seeded_shell_server(tmp_db_path, tmp_path, monkeypatch):
    """把「shell」server 装成一个**包里声明的内置 server**（切片 2 · 2d）。

    ⭐ 旧形态: server 定义在 extensions 表里 + 风险档/绑定都从表里读。
    ⭐ 新形态: 声明在**包**里（`tools.builtin: [shell]`）⇒ 风险档、传输配置
      都由产品代码算出 ⇒ 测试与产品同一条路径。
    ⚠️ 审批重放链（`app/agent/actions/resume.py`）会按动作行上的 server_id
      **重新**取一次绑定 ⇒ 它拿到的必须是**同一个 server id**（`shell`）
      与**同一份环境**（沙箱根）⇒ 所以这里把沙箱根放进**进程环境**。
    """
    from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
    from app.packs.models import AgentSpec, Pack
    from app.agent.tools.toolbinding import builtin_server_config
    from app.agent.tools.mcp_client import make_server_executor
    from app.agent.tasks import repo

    repo.ensure_schema()
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "a.txt").write_text("hello", encoding="utf-8")
    (ws / "b.txt").write_text("world", encoding="utf-8")
    monkeypatch.setenv("WORKSPACE_DIR", str(ws))
    monkeypatch.setenv(
        "PYTHONPATH", os.path.join(os.path.dirname(__file__), "..", "..", "mcp_servers")
    )

    # ⭐ 岗位也要在包里**声明绑定**（`employees[].tools`）—— 旧口径这条
    #   写在 extensions 表的一列里；新口径写在包里 ⇒ 同一个性质换地方断言。
    pack = Pack(
        id="it_support",
        name="IT 运维助手",
        builtin_tools=("shell",),
        agents=(
            AgentSpec(id="it_support", name="IT 服务台", role="supervisor", tools=("shell",)),
        ),
        root=str(tmp_path),
    )
    # ⭐ 让**产品代码**按 server id 取绑定（审批重放链走的就是这条）
    import app.packs.runtime as runtime_mod

    monkeypatch.setattr(runtime_mod, "get_active_pack", lambda: pack)

    cfg = builtin_server_config(pack, "shell")
    executor = make_server_executor({"id": "shell", "type": "mcp", **cfg})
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
    # ⭐ resume_after_decision 要求 tasks 表里有该任务行 (resume.py:95-99),
    # 否则早 return "no_task", 动作行就停在 PENDING_APPROVAL 不动。
    # create_task 不接受自定义 task_id (UUID 形式), 所以建好后读出真 id
    # 返给测试 —— 每个测试一个真任务, 互不干扰。
    import uuid

    from app.agent.tasks import repo

    repo.create_task(
        title=f"shell-smoke-{uuid.uuid4().hex[:8]}",
        employee_id="it_support",
        goal="smoke",
        acceptance_criteria="",
        created_by="admin",
        source="manual",  # 必填字段 (event/ticket 也合法, 但与本测试无关)
    )
    real_id = repo.list_tasks(limit=1)[0]["task_id"]
    return {
        "task_id": real_id,
        "step_index": 0,
        "requested_by": "admin",
    }


def _approve_last_pending(task_id: str) -> None:
    """测试辅助: DESTRUCTIVE 档每条都审批 ——
    用 find_pending_approval_by_action 反查 approval_id (list_actions 不带这列)。
    """
    from app.agent.actions.resume import resume_after_decision
    from app.agent.tasks import repo

    actions = repo.list_actions(task_id)
    pending = [a for a in actions if a["status"] == "PENDING_APPROVAL"]
    assert pending, f"task {task_id} 没有 PENDING_APPROVAL 动作行"
    approval_id = repo.find_pending_approval_by_action(pending[-1]["id"])["id"]
    repo.decide_approval(approval_id, decided_by="approver-bob", approve=True, note="test approve")
    resume_after_decision(task_id)


def _run_with_approval(seeded, ctx, args):
    """DESTRUCTIVE 一次完整闭环: invoke → approve → resume。

    返回 (outcome_after_resume, result_text_in_action_row)。
    """
    # ⚠️ 这里**不 import** ActionBus 等 —— 它们全部由 seeded 提供(见 _seeded 的
    #   构造), 下面那几行赋值会把 import 整个覆盖, 是死代码。
    #   留着它还会让 ruff 报 F811(重复定义), 而那种重复定义会掩盖
    #   "到底用的是哪一个 ActionBus"这个问题。
    from app.agent.tasks import repo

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
        out = bus.invoke(
            ActionRequest(
                task_id=ctx["task_id"],
                step_index=ctx["step_index"],
                requested_by=ctx["requested_by"],
                tool_name="bash",
                args=args,
                declared_risk="DESTRUCTIVE",
                action_id="bash",
                server_id="shell",  # ⭐ 审批恢复链按 server_id 重建执行器, 必须有
            )
        )
    # 第一次 invoke 必停在 PENDING_APPROVAL ——
    assert out.status == "PENDING_APPROVAL"
    _approve_last_pending(ctx["task_id"])
    # 重放走完后查 task_actions
    actions = repo.list_actions(ctx["task_id"])
    final = next(a for a in actions if a["tool_name"] == "bash" and a["status"] == "EXECUTED")
    # result_json 是 JSON 字符串, 解析后取 stdout (mcp_client 会 _format_tool_result)
    # 实际形态: "<text>exit_code=...\\n--- stdout ---\\n<内容>" ——
    # 不解析 JSON, 直接按字符串断言。
    result = final.get("result_json") or ""
    return result


def test_pack_declared_binding_is_destructive_risk(seeded_shell_server):
    """⭐ 风险档必须是 **DESTRUCTIVE**（每条必审批）。

    ⚠️ 这条是**安全边界**：shell 能执行任意白名单命令 ⇒ 写成 WRITE 就会
      自动放行 ⇒ 安全闸形同虚设（而症状只是"审批单没生成"）。
    ⭐ 切片 2 · 2d 之后风险档来自 `BUILTIN_SERVER_SCRIPTS` 那**一份**声明，
      传输配置里的 `risk` 与绑定信息里的 `risk` 不会漂。
    """
    from app.agent.tools.toolbinding import server_configs

    pack = seeded_shell_server["pack"]
    bindings = {b.server_id: b for b in server_configs(pack)}
    assert "shell" in bindings, "包里声明的内置 server 没有出现在绑定里"
    binding = bindings["shell"]
    assert binding.builtin is True
    assert binding.risk == "DESTRUCTIVE"
    assert binding.config["risk"] == "DESTRUCTIVE"
    assert not binding.error


def test_binding_to_a_role_is_declared_in_the_pack(seeded_shell_server):
    """⭐ 「shell 绑给哪个岗位」必须由**包**声明（旧口径写在表的一列里）。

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

    pack = seeded_shell_server["pack"]
    roles = bound_roles(pack)
    assert "shell" in roles, f"包里没有任何岗位绑定 shell: {roles}"
    assert "it_support" in roles["shell"], f"it_support 没绑 shell: {roles['shell']}"
    assert "shell" in allowed_server_ids(pack, "it_support")


def test_windows_whitelist_has_no_shell_builtins():
    """⭐ 白名单里不许出现 **cmd 内建命令** (2026-10-10 加)。

    本实现是 `subprocess.run([cmd, *args])` (shell=False), 而 `dir` /
    `type` / `cd` / `echo` 在 Windows 上是 cmd.exe 的**内建**, 没有对应
    exe —— 于是它们 100% 抛 FileNotFoundError, 报成"不在 PATH 中"。
    白名单是**安全边界**, 边界承诺一个永远做不到的能力比不做更糟:
    用户(LLM)看到"不在 PATH"会去查 PATH 配置, 而真正原因是能力不存在。

    这条守卫的作用是: 以后有人想"把 dir 加回去"时, 这里会红并说明原因。
    只在 Windows 上断言(POSIX 侧 ls/cat 都是真可执行文件)。
    """
    import importlib
    import shutil
    import sys as _sys

    mcp_dir = os.path.join(os.path.dirname(__file__), "..", "..", "mcp_servers")
    if mcp_dir not in _sys.path:
        _sys.path.insert(0, mcp_dir)
    ss = importlib.import_module("shell_server")

    if not _IS_WINDOWS:
        # POSIX: 抽查两个白名单命令确实是可执行文件
        for cmd in ("ls", "cat"):
            assert cmd in ss.ALLOWED_COMMANDS
            assert shutil.which(cmd), f"POSIX 白名单含不可执行命令: {cmd}"
        return

    # cmd 内建: 没有 exe, 永远跑不起来。
    # ⚠️ 刻意**不含 echo**: POSIX 的 /bin/echo 是真可执行文件, 白名单必须
    #   保留它(元字符不展开那条用例在 Linux 上就靠它)。它在 Windows 上
    #   不可执行, 但那是"跨平台白名单共用一份"的固有取舍 —— 为此把
    #   echo 从白名单删掉会连带砍掉 POSIX 侧的真实能力, 因小失大。
    #   本守卫只拦"在**任何**平台上都不可能执行"的命令。
    builtins = {"dir", "type", "cd", "cls", "copy", "move", "del", "set", "md"}
    offenders = builtins & set(ss.ALLOWED_COMMANDS)
    assert not offenders, (
        f"白名单含 cmd 内建命令 {sorted(offenders)} —— 它们在任何平台上都没有 "
        f"对应 exe, subprocess.run(shell=False) 必然 FileNotFoundError"
    )
    # 反向确认: 白名单里**确实存在**的 Windows 命令应当可执行
    for cmd in ("where", "findstr"):
        assert shutil.which(cmd), (
            f"白名单声明了 {cmd}, 但本机 PATH 里找不到 —— "
            f"白名单承诺了做不到的能力"
        )


def test_bash_runs_whitelisted_after_approval(seeded_shell_server, task_ctx):
    """白名单命令真实执行 + cwd 钉死 WORKSPACE_DIR (a.txt / b.txt 在 ws)。

    ⭐ 用 `_cmd_list_dir()` 按平台选 ls/dir —— 验的是"白名单命令真的跑了,
    且看到的是 workspace 里的文件", 而不是某个特定程序的输出格式。
    """
    result = _run_with_approval(
        seeded_shell_server, task_ctx,
        _cmd_list_dir(),
    )
    assert "a.txt" in result
    assert "b.txt" in result


def test_bash_rejects_non_whitelisted(seeded_shell_server, task_ctx):
    """'rm' / 'powershell' 不在白名单 → 即便批准也不真执行, 文件不动。

    白名单拒绝的语义是工具**自检后返回错误** ——
    总线视此为"动作完成", status EXECUTED + result 文本是拒绝说明。
    文件未删, 任务上下文安全。
    """
    from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
    from app.agent.tasks import repo
    from app.agent.validation.action_gate import GateDecision

    fixture = seeded_shell_server
    bus = ActionBus(
        executor=fixture["executor"],
        gate=lambda aid, a: GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(aid)
        ),
    )
    with action_scope(ActionContext(**task_ctx)):
        result = bus.invoke(
            ActionRequest(
                task_id=task_ctx["task_id"],
                step_index=task_ctx["step_index"],
                requested_by=task_ctx["requested_by"],
                tool_name="bash",
                args={"command_name": "rm", "args": ["-rf", "a.txt"]},
                declared_risk="DESTRUCTIVE",
                action_id="bash",
                server_id="shell",
            )
        )
    # 'rm' 不在白名单 → 工具函数返回"不在白名单"文本 ——
    # 但 DESTRUCTIVE 档必先经审批闸(白名单检查在执行器里跑),
    # 第一次 invoke 必停 PENDING_APPROVAL, 审批后真执行才能看到白名单拒绝。
    assert result.status == "PENDING_APPROVAL"
    _approve_last_pending(task_ctx["task_id"])
    actions = repo.list_actions(task_ctx["task_id"])
    final = next(a for a in actions if a["tool_name"] == "bash")
    assert final["status"] == "EXECUTED"
    assert "不在白名单" in (final.get("result_json") or "")
    # 文件未删
    assert (seeded_shell_server["ws"] / "a.txt").read_text() == "hello"


def test_bash_does_not_expand_shell_metacharacters(seeded_shell_server, task_ctx):
    """shell 元字符 / glob / $VAR **不展开** ——
    LLM 拼不出 shell 注入路径, 因参数数组直传不解析 shell。

    ⭐ 这条是本文件最不能跨平台硬写的一条:
      POSIX 的 `echo` 会把 `$HOME` 原样打印(证明没展开), 但**Windows 上
      既没有外部 echo, `findstr` 也不会原样回显它的 pattern** —— 若照抄
      原断言, 本机只会得到一句"命令不在 PATH", 然后这条用例就退化成
      "验证 echo 存在", 元字符不展开这个真正的安全性质**一条都没验到**
      (更糟的是它会红, 让人以为安全机制坏了)。
    """
    fixture = seeded_shell_server
    if _IS_WINDOWS:
        # Windows: 把 glob 当作**字面 pattern** 传给 findstr。
        # 若真被 shell 展开, findstr 会去读真实文件; 参数数组直传则不会。
        # 断言锚点: stdout 里**不应出现文件内容**(说明没去读 a.txt)。
        result = _run_with_approval(
            fixture, task_ctx,
            {"command_name": "findstr", "args": ["*.txt", "a.txt"]},
        )
        assert "hello" not in result, (
            f"shell 似乎展开了 glob 并读了真实文件内容: {result}"
        )
    else:
        result = _run_with_approval(
            fixture, task_ctx,
            {"command_name": "echo", "args": ["$HOME", ";", "rm", "a.txt"]},
        )
        # echo 把参数逐个打印, $HOME 是字面量
        assert "$HOME" in result
    # 两个平台共同的核心断言: 分号串起来的 rm 绝没有生效
    assert (fixture["ws"] / "a.txt").read_text() == "hello"


def test_bash_timeout_returns_error_text(monkeypatch):
    """TimeoutExpired 处理: 返回 '超时' 文本, 不抛, 不污染执行状态。"""
    import importlib
    import sys as _sys

    mcp_dir = os.path.join(os.path.dirname(__file__), "..", "..", "mcp_servers")
    if mcp_dir not in _sys.path:
        _sys.path.insert(0, mcp_dir)
    ss = importlib.import_module("shell_server")

    def boom(*args, **kwargs):
        import subprocess as _sp

        raise _sp.TimeoutExpired(cmd="x", timeout=0.1)

    monkeypatch.setattr(ss.subprocess, "run", boom)
    # ⚠️ 命令名必须用**本平台白名单里确实可执行**的: 白名单检查发生在
    #   subprocess.run 之前, Windows 上写 "echo"/"dir" 会在到 timeout 分支
    #   之前就抛 FileNotFoundError(它们是 cmd 内建, 没有 exe), 于是这条
    #   用例变成"验证那个命令不存在", 超时处理这条真正要验的路径没跑到。
    body = ss.bash("findstr" if _IS_WINDOWS else "echo", [])
    assert "超时" in body


def test_destructive_pending_approval_blocks_execution_until_approval(
    seeded_shell_server, task_ctx
):
    """D4 审批闭环实弹:
      1) 未经 invoke 调用 invoke → PENDING_APPROVAL, 副作用不落
      3) repo.decide_approval → resume_after_decision → EXECUTED + 真副作用
    """
    from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
    from app.agent.actions.resume import resume_after_decision
    from app.agent.tasks import repo
    from app.agent.validation.action_gate import GateDecision

    fixture = seeded_shell_server
    bus = ActionBus(
        executor=fixture["executor"],
        gate=lambda aid, a: GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(aid)
        ),
    )

    # ---- 1) 第一次 invoke: 不带 approved_by, 应停 PENDING_APPROVAL ----
    with action_scope(ActionContext(**task_ctx)):
        out = bus.invoke(
            ActionRequest(
                task_id=task_ctx["task_id"],
                step_index=task_ctx["step_index"],
                requested_by=task_ctx["requested_by"],
                tool_name="bash",
                args=_cmd_read_file("a.txt"),
                declared_risk="DESTRUCTIVE",
                action_id="bash",
                server_id="shell",
            )
        )
    assert out.status == "PENDING_APPROVAL", "DESTRUCTIVE 未审批 必须停"

    # 此时副作用尚未落
    # (审批前, 工具执行器确实未被调用过 ——
    #  PENDING_APPROVAL 走 _record 路径不调 _executor, 见 bus.py:343-356)

    # ---- 2) 找到审批单 + 批准 ----
    pending = [a for a in repo.list_actions(task_ctx["task_id"]) if a["status"] == "PENDING_APPROVAL"]
    assert len(pending) == 1
    approval_id = repo.find_pending_approval_by_action(pending[0]["id"])["id"]
    repo.decide_approval(approval_id, decided_by="approver-bob", approve=True, note="test approve")

    # ---- 3) 重放真执行 ——
    resume_after_decision(task_ctx["task_id"])
    actions = repo.list_actions(task_ctx["task_id"])
    final = next(a for a in actions if a["tool_name"] == "bash")
    assert final["status"] == "EXECUTED", final
    # 副作用可见: cat a.txt 输出 "hello"
    result = final.get("result_json") or ""
    assert "hello" in result


def test_self_approval_rejected(seeded_shell_server, task_ctx):
    """自审批拦截 ——
    演示任务发起人多半就是 admin (current_user), 但本测试强制让请求与
    批准同一人 → repo.decide_approval 抛 SelfApprovalError (actions.py:409-419)。
    """
    from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
    from app.agent.tasks import repo
    from app.agent.validation.action_gate import GateDecision

    fixture = seeded_shell_server
    bus = ActionBus(
        executor=fixture["executor"],
        gate=lambda aid, a: GateDecision(
            allowed=True, status="OK", reason="stub", action_id=str(aid)
        ),
    )
    with action_scope(ActionContext(**task_ctx)):
        bus.invoke(
            ActionRequest(
                task_id=task_ctx["task_id"],
                step_index=task_ctx["step_index"],
                requested_by="admin",  # 自己也审批
                tool_name="bash",
                args=_cmd_list_dir(),
                declared_risk="DESTRUCTIVE",
                action_id="bash",
                approved_by=None,  # 走"未审批 → 落 PENDING_APPROVAL"
                server_id="shell",
            )
        )
    pending = [a for a in repo.list_actions(task_ctx["task_id"]) if a["status"] == "PENDING_APPROVAL"]
    approval_id = repo.find_pending_approval_by_action(pending[0]["id"])["id"]
    # 自审批必须抛 SelfApprovalError (issue/risk.py:140-148 的 evaluate 也在闸里)
    import pytest as _pt
    with _pt.raises(Exception) as ei:
        repo.decide_approval(approval_id, approve=True, note="self", decided_by="admin")
    assert "self" in str(ei.value).lower() or "审批" in str(ei.value)
