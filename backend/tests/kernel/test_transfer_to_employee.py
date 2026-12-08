"""
================================================================
守卫: 内核的**身份档与转接工具**（切片 2 · 规约决策 6 / 7 / 24）
================================================================
为什么要有这条守卫
------------------
「员工是谁」这件事在旧编排里是**节点**（员工节点 / 派单节点 / handoff 节点），
切片 1 把它们全删了 ⇒ 身份档改由**状态键 + 一个工具**承担：

  · `current_employee`：当前身份（空串 = 主管）—— 规约决策 6
  · `transfer_to_employee`：转接岗位，**同一轮**内切换身份 —— 规约决策 7

⚠️ 这两件事**很容易「看起来能用、其实不成立」**：
  · 转接成功但 `current_employee` 没写回 ⇒ 用户看到的是「转了但还是原来的人在答」
    （而界面毫不知情 ⇒ 一次**静默的身份漂移**）；
  · 转接上限没生效 ⇒ 模型可以在同一轮里把用户来回甩 N 次
    （每次都多花一次 LLM 调用 ⇒ 预算被转接吃掉）；
  · 转接目标不受限（任何岗位都能转）⇒ 包里声明的 `handoff_to`
    职责边界形同虚设。

⇒ 这条守卫守的是**性质**，不是某几个分数。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.kernel.tools import (  # noqa: E402
    ToolContext,
    _allowed_transfer_targets,
    build_builtin_tools,
    tool_names,
)
from app.packs.models import Employee, Pack  # noqa: E402


def _pack(*employees: Employee) -> Pack:
    """构造一个只含岗位的最小包（其余字段用默认值）。"""
    return Pack(id="t_probe", name="探针包", employees=employees)


_ALICE = Employee(
    id="alice",
    name="Alice",
    title="专员",
    handoff_to=("bob", "chief"),
)
_BOB = Employee(id="bob", name="Bob", title="专员")
_NO_HANDOFF = Employee(id="carol", name="Carol", title="专员")


def _ctx(pack: Pack, **kwargs) -> ToolContext:
    defaults = {"pack": pack, "permitted_doc_ids": (), "ask_user_enabled": True}
    defaults.update(kwargs)
    return ToolContext(**defaults)  # type: ignore[arg-type]


class TestToolBinding:
    """⭐ 绑定时机：包里**有岗位**才绑 `transfer_to_employee`。"""

    def test_bound_when_pack_has_employees(self) -> None:
        tools = build_builtin_tools(_ctx(_pack(_ALICE)))
        assert "transfer_to_employee" in tool_names(tools)

    def test_not_bound_when_pack_has_no_employees(self) -> None:
        """没有岗位时绑一个**必然失败**的工具比不绑更糟
        （模型会去调，然后拿到 TOOL_ERROR，白白烧一次工具步）。"""
        tools = build_builtin_tools(_ctx(_pack()))
        assert "transfer_to_employee" not in tool_names(tools)

    def test_transfer_to_human_is_always_bound(self) -> None:
        for pack in (_pack(), _pack(_ALICE)):
            assert "transfer_to_human" in tool_names(build_builtin_tools(_ctx(pack)))


class TestAllowedTargets:
    """⭐ 转接目标集合（决策 7：主管能派给任何人；员工只按 `handoff_to`）。"""

    def test_chief_can_transfer_to_any_employee(self) -> None:
        pack = _pack(_ALICE, _BOB)
        assert _allowed_transfer_targets(_ctx(pack)) == {"alice", "bob"}

    def test_employee_can_only_transfer_to_declared_targets(self) -> None:
        pack = _pack(_ALICE, _BOB, _NO_HANDOFF)
        ctx = _ctx(pack, current_employee="alice")
        assert _allowed_transfer_targets(ctx) == {"bob", "chief"}

    def test_employee_without_handoff_can_transfer_to_nobody(self) -> None:
        pack = _pack(_ALICE, _NO_HANDOFF)
        ctx = _ctx(pack, current_employee="carol")
        assert _allowed_transfer_targets(ctx) == set()

    def test_unknown_identity_can_transfer_to_nobody(self) -> None:
        """身份指向一个**已下线的岗位** ⇒ 谁也转不了（比"随便转一个"安全）。"""
        pack = _pack(_ALICE)
        ctx = _ctx(pack, current_employee="ghost")
        assert _allowed_transfer_targets(ctx) == set()

    def test_handoff_to_unknown_employee_is_dropped(self) -> None:
        """`handoff_to` 里写了一个包内不存在的 id ⇒ 不许转（否则是幻觉目标）。"""
        emp = Employee(id="alice", name="Alice", handoff_to=("ghost",))
        pack = _pack(emp)
        ctx = _ctx(pack, current_employee="alice")
        assert _allowed_transfer_targets(ctx) == set()


class TestTransferToolBehavior:
    """工具本身的返回值口径。"""

    def _call(self, ctx: ToolContext, employee_id: str, reason: str = "") -> str:
        tools = {t.name: t for t in build_builtin_tools(ctx)}
        return tools["transfer_to_employee"].invoke(
            {"employee_id": employee_id, "reason": reason}
        )

    def test_success_returns_transfer_marker(self) -> None:
        ctx = _ctx(_pack(_ALICE, _BOB))
        out = self._call(ctx, "alice", "这事归 alice")
        assert out.startswith("[TRANSFER_EMPLOYEE]"), out
        assert "to=alice" in out, out

    def test_target_not_allowed_is_tool_error(self) -> None:
        """⭐ 不在允许集合里 ⇒ `[TOOL_ERROR]`，**不**转接。"""
        ctx = _ctx(_pack(_ALICE, _BOB), current_employee="bob")
        out = self._call(ctx, "alice")
        assert out.startswith("[TOOL_ERROR]"), out
        assert "[TRANSFER_EMPLOYEE]" not in out, out

    def test_transfer_limit_is_enforced(self) -> None:
        """⭐ 转接次数用尽 ⇒ `[TOOL_ERROR]`（决策 7：每轮最多 2 次）。"""
        ctx = _ctx(_pack(_ALICE, _BOB), transfer_count=2, max_transfers=2)
        out = self._call(ctx, "alice")
        assert out.startswith("[TOOL_ERROR]"), out
        assert "转接次数已用尽" in out, out

    def test_empty_target_is_tool_error(self) -> None:
        ctx = _ctx(_pack(_ALICE))
        out = self._call(ctx, "")
        assert out.startswith("[TOOL_ERROR]"), out

    def test_chief_is_a_valid_target_when_declared(self) -> None:
        """`chief` 是保留 id ⇒ 转回主管。"""
        ctx = _ctx(_pack(_ALICE), current_employee="alice")
        out = self._call(ctx, "chief")
        assert out.startswith("[TRANSFER_EMPLOYEE]"), out
        assert "to=chief" in out, out


class TestToolsNodeWritesIdentity:
    """⭐⭐ 转接成功后，`tools` 节点必须把身份**写回 state**（决策 7）。

    ⚠️ 这一层是**最容易被漏掉**的：工具返回对了、解析对了，
    但节点忘了写 state ⇒ 界面毫不知情 ⇒ 一次**静默的身份漂移**
    （用户看到「转了」，其实还是原来的人在答）。
    """

    def _run_tools_node(self, monkeypatch, target: str = "alice", current: str = "") -> dict:
        from app.kernel import graph as graph_mod
        from app.kernel.state import create_kernel_state
        from langchain_core.messages import AIMessage

        pack = _pack(_ALICE, _BOB)
        monkeypatch.setattr("app.packs.runtime.get_active_pack", lambda: pack)
        state = create_kernel_state("帮我转给 alice", conversation_id="c-1")
        state["current_employee"] = current
        state["messages"] = [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "transfer_to_employee",
                        "args": {"employee_id": target},
                        "id": "call-1",
                    }
                ],
            )
        ]
        return graph_mod.tools_node(state)

    def test_state_gets_new_identity(self, monkeypatch) -> None:
        out = self._run_tools_node(monkeypatch, "alice")
        assert out.get("current_employee") == "alice", out
        assert out.get("transfer_count") == 1, out

    def test_state_identity_is_empty_for_chief(self, monkeypatch) -> None:
        """⭐ 转回主管（`chief` 保留 id）⇒ 身份清空（空串 = 主管）。

        ⚠️ `chief` 只在**员工**的 `handoff_to` 里出现（决策 7）
        ⇒ 转接的前提是**当前身份是个员工**。
        """
        out = self._run_tools_node(monkeypatch, "chief", current="alice")
        assert out.get("current_employee") == "", out
        assert out.get("transfer_count") == 1, out

    def test_chief_cannot_transfer_to_chief(self, monkeypatch) -> None:
        """⚠️ 主管转给「主管」没有意义 ⇒ `[TOOL_ERROR]`，身份不变。"""
        out = self._run_tools_node(monkeypatch, "chief", current="")
        assert "current_employee" not in out, out

    def test_failed_transfer_does_not_change_identity(self, monkeypatch) -> None:
        """⭐ 工具失败（目标不可转）⇒ **身份不变**（不许悄悄切成主管）。"""
        from app.kernel import graph as graph_mod
        from app.kernel.state import create_kernel_state
        from langchain_core.messages import AIMessage

        pack = _pack(_ALICE, _BOB)
        monkeypatch.setattr("app.packs.runtime.get_active_pack", lambda: pack)
        state = create_kernel_state("转给不存在的人", conversation_id="c-2")
        state["current_employee"] = "bob"
        state["messages"] = [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "transfer_to_employee",
                        "args": {"employee_id": "nobody"},
                        "id": "call-1",
                    }
                ],
            )
        ]
        out = graph_mod.tools_node(state)
        assert "current_employee" not in out, out
        assert out.get("transfer_count") is None, out


class TestIdentitySwitchWritesState:
    """⭐ 转接成功后，`current_employee` 必须**写回 state**（决策 7）。"""

    def _state_after_transfer(self, tool_output: str) -> dict:
        from app.kernel.graph import _parse_transfer_employee

        target = _parse_transfer_employee(tool_output)
        assert target is not None
        return {"current_employee": "" if target == "chief" else target}

    def test_parse_reads_target(self) -> None:
        state = self._state_after_transfer("[TRANSFER_EMPLOYEE] to=alice reason=x\n已转接")
        assert state["current_employee"] == "alice"

    def test_parse_chief_means_supervisor(self) -> None:
        state = self._state_after_transfer("[TRANSFER_EMPLOYEE] to=chief reason=x\n已转接")
        assert state["current_employee"] == ""

    def test_parse_returns_none_for_broken_output(self) -> None:
        """⚠️ 解析不出目标 ⇒ **不改身份**（宁可不切换，也不要切成主管）。"""
        from app.kernel.graph import _parse_transfer_employee

        assert _parse_transfer_employee("[TRANSFER_EMPLOYEE] 没有目标") is None
        assert _parse_transfer_employee("[TOOL_ERROR] 不能转接") is None
