"""
================================================================
模块名: tests/test_sse_employee_events.py
作用: SSE 事件**生产者**的测试(此前只测了翻译层)
级别: L0 集成测试
================================================================

⭐ 这个文件存在的理由是一次真实的翻车, 而且它至今没被完全堵上。

   上一轮审查发现: 前端把 `employee` / `task` 两个事件在 reducer 里测得
   滴水不漏、全绿; 而**后端一个生产者都没有** —— 那两个事件从来不发。
   再加上 ChatWindow 根本不渲染, 整条管道是断头路, 而测试一片绿。

   修完之后又发现第二层问题: `test_approval_seam_e2e.py` 自称 e2e, 但它
   调的是 `_action_sse_events` 这个**纯翻译函数**, 从没碰过
   `_stream_response` 里真正发事件的地方。删掉 chat.py 的排空循环,
   那个"e2e"照样全绿, 而用户永远看不到 approval_required。

   所以这里专门覆盖**生产者**:
     - `_stream_response` 真正 yield 出 `task` / `employee` 事件
     - 全部事件都带 `task_id`
     - `approval_required` 带 `approval_id` / `expires_at`(不是只查库行)

⚠️ 2026-12-06 (切片 1 台账 F): 原 `_build_step_payload` 的两组用例
  (`TestEmployeeStepPayload` / `TestEmployeeDispatchHandoffPayload`, 共 10 条)
  整条删除(R1) —— 它们守的是**员工 step 载荷**与**派单/转交节点**,
  而派单 / 转交 / 意图与角色节点已随旧编排整体删除, 生产路径上
  `app/modules/chat/router.py` 已无 `_build_step_payload` / `STEP_INFO` ⇒
  「步事件带员工身份」「派单载荷带 kind」这两条不变量随功能同生共死。
  界面上取而代之的是**工具时间线**(step 事件带决策 11 的四个字段),
  它由下面的 `test_employee_event_is_no_longer_emitted` 继续守着。
  ⭐ 「task 事件真的被发出来」这条**没有**随删除失去守:
  `TestProducersActuallyRun::test_task_event_is_emitted` 原样保留。
"""

from __future__ import annotations

import json

# =================================================================
# 一、真正的事件生产者(_stream_response)
# =================================================================


# =================================================================
# 二、真正的事件生产者(_stream_response)
# =================================================================


def _events_of(text: str) -> list[dict]:
    """从 SSE 原始文本里解出事件字典(验的是线上格式, 不是内部结构)。"""
    out = []
    for line in text.splitlines():
        if line.startswith("data: "):
            try:
                out.append(json.loads(line[6:]))
            except json.JSONDecodeError:
                pass
    return out


def _run_stream(monkeypatch, tmp_db_path, *, task_id, graph_updates=(), yield_tokens=False):
    """驱动 _stream_response, 返回原始 SSE 文本。

    用**假的图**而不是真 LangGraph: 这里要验的是"chat.py 有没有 yield 出
    某个事件", 不是图怎么跑。让真图进来反而把测试变成集成测试的集成测试。

    ⚠️ 图来自函数内 import 的 kernel_router.get_kernel_graph_async, 所以要打在
       **源模块**上; 打 chat 模块上的同名属性会 AttributeError。
    """
    from app.modules.chat import router as chat
    from app.agent.kernel import router as kernel_router

    async def _fake_iter(graph, state, config=None):
        for kind, name, out in graph_updates:
            yield (kind, name, out)
        if yield_tokens:
            yield ("token", "agent", "你好")
        # 结束: 让调用方看到"流结束了"

    monkeypatch.setattr(chat, "_iter_graph_events", _fake_iter)

    class _G:
        async def aget_state(self, config):
            return None

    async def _fake_get_graph():
        return _G()

    monkeypatch.setattr(
        kernel_router, "get_kernel_graph_async", _fake_get_graph, raising=False
    )
    monkeypatch.setattr(chat, "CompiledStateGraph", _G, raising=False)

    chunks: list[str] = []

    async def _drive():
        async for c in chat._stream_response(
            "帮我提交报销", "conv-1", [], task_id=task_id, action_queue=[]
        ):
            chunks.append(c if isinstance(c, str) else str(c))

    import asyncio

    asyncio.run(_drive())
    return "".join(chunks)


class TestProducersActuallyRun:
    def test_task_event_is_emitted(self, monkeypatch, tmp_db_path):
        """⭐ `task` 事件的生产者。此前的 bug 就是它**根本不存在**。"""
        text = _run_stream(monkeypatch, tmp_db_path, task_id="task_xyz", graph_updates=[])
        types = [e["type"] for e in _events_of(text)]
        assert "task" in types, f"没有 task 事件, 实际: {sorted(set(types))}"
        ev = next(e for e in _events_of(text) if e["type"] == "task")
        assert ev["task_id"] == "task_xyz"

    def test_no_task_event_without_task_id(self, monkeypatch, tmp_db_path):
        """普通问答不该被推进任务上下文。"""
        text = _run_stream(monkeypatch, tmp_db_path, task_id="", graph_updates=[])
        types = [e["type"] for e in _events_of(text)]
        assert "task" not in types

    def test_employee_event_is_no_longer_emitted(self, monkeypatch, tmp_db_path):
        """⭐ 切片 1：内核路径**不再发** `employee` 事件。

        ⭐ 为什么把原来那条「必须发 employee 事件」反过来写：
          · 规约决策 9/10：派单节点、转交节点、意图与角色**全部删除**，
            界面上只剩**工具时间线**；
          · 员工对话/名册/办公室/审批在**切片 1 显式停用**（1.8）。
          ⇒ 「employee 事件必须发」这条守卫守的是一个**被有意删掉**的行为 ——
            留着它就是让守卫逼着人把删掉的功能加回来。
        """
        text = _run_stream(
            monkeypatch,
            tmp_db_path,
            task_id="task_xyz",
            graph_updates=[
                (
                    "step",
                    "tools",
                    {
                        "stage": "tool_call",
                        "name": "knowledge_search",
                        "detail": "q=报销",
                        "ms": 5,
                    },
                )
            ],
        )
        evs = _events_of(text)
        types = [e["type"] for e in evs]
        assert "employee" not in types, (
            f"内核路径不该再发 employee 事件（决策 9/10）, 实际: {sorted(set(types))}"
        )
        # ⭐ 取代它的位置是**工具时间线**：step 事件带决策 11 的四个字段
        step = next(e for e in evs if e["type"] == "step")
        assert step["stage"] == "tool_call"
        assert step["name"] == "knowledge_search"
        assert step["detail"] == "q=报销"
        assert step["ms"] == 5


# =================================================================
# 三、全部事件都带 task_id
# =================================================================


class TestAllEventsCarryTaskId:
    def test_emitted_events_have_task_id_key(self, monkeypatch, tmp_db_path):
        """规格 §4.4: 所有事件统一补 task_id(无任务时为 null)。

        ⚠️ 断言的是"**键存在**"而不是"值非空": 普通问答本来就该是 null,
        键缺失与 null 是两回事 —— 前端按 `data.task_id` 取值, 键没了会静默 undefined。
        """
        text = _run_stream(
            monkeypatch,
            tmp_db_path,
            task_id="task_k",
            graph_updates=[("supervisor", {}), ("general_conversation", {})],
            yield_tokens=True,
        )
        evs = _events_of(text)
        assert evs, "一条事件都没产出, 这次运行没意义"
        missing = sorted({e["type"] for e in evs if "task_id" not in e})
        assert not missing, f"这些事件缺 task_id 键: {missing}"

    def test_null_task_id_for_plain_chat(self, monkeypatch, tmp_db_path):
        text = _run_stream(monkeypatch, tmp_db_path, task_id="", graph_updates=[], yield_tokens=True)
        evs = _events_of(text)
        non_null = [e["type"] for e in evs if e.get("task_id") is not None]
        assert not non_null, f"无任务时不该有非 null 的 task_id: {non_null}"


# =================================================================
# 四、approval_required 的完整载荷
# =================================================================


class TestApprovalRequiredPayload:
    def test_payload_contains_approval_id_and_expiry(self, tmp_db_path, monkeypatch):
        """规格 §4.4: approval_required 要带 approval_id 与 expires_at。

        ⚠️ 之前只断言了**库里的审批行**有 expires_at, 没断言**发出去的事件**
        里有 —— 翻译层少一个键照样全绿。而 expires_at 是用户判断
        "我还有多久不批就作废了"的唯一依据。
        """
        # ⭐ 切片 2 · 2d：server 配置来自**领域包**（不再是 extensions 表）
        #   ⇒ 打桩点搬到 `app.agent.tools.toolbinding.server_binding`。
        import app.agent.tools.toolbinding as binding_mod
        from app.agent.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
        from app.modules.chat.router import _action_sse_events
        from app.agent.tasks import repo

        repo.ensure_schema()
        task_id = repo.create_task(title="t", employee_id="finance", source="manual")
        for a, b in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"), ("PLANNED", "EXECUTING")):
            repo.compare_and_set_status(task_id, from_status=a, to_status=b, actor="t", reason="t")

        monkeypatch.setattr(
            binding_mod,
            "server_binding",
            lambda pack, sid: type(
                "Binding", (), {"server_id": sid, "config": {}, "error": ""}
            )(),
        )
        import app.agent.tools.mcp_client as mcp_mod

        monkeypatch.setattr(mcp_mod, "make_server_executor", lambda cfg: (lambda t, a: "ok"))

        seen: list[dict] = []
        ctx = ActionContext(task_id=task_id, requested_by="demo")
        from app.agent.actions.bus import action_sink

        with action_sink(seen.append):
            with action_scope(ctx):
                ActionBus(executor=lambda t, a: "ok").invoke(
                    ActionRequest(
                        task_id=task_id,
                        tool_name="mcp_work_order_ops_create_work_order",
                        action_id="create_work_order",
                        args={"asset_no": "EQ-0001", "type": "故障检修", "priority": "P2"},
                        server_id="work_order_ops",
                        declared_risk="EXTERNAL",
                        requested_by="demo",
                    )
                )

        assert seen, "总线没有发出事件"
        sse = _action_sse_events(seen[0], "conv-1", task_id)
        appr = next(e for e in sse if e["type"] == "approval_required")
        assert appr["approval_id"] is not None, "approval_required 缺 approval_id"
        assert appr["expires_at"], "approval_required 缺 expires_at(用户无从判断有效期)"
