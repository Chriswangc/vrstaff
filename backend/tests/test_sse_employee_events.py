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
     - `_build_step_payload` 的员工分支(老 bug: 界面直接显示节点名)
     - `_stream_response` 真正 yield 出 `task` / `employee` 事件
     - 全部事件都带 `task_id`
     - `approval_required` 带 `approval_id` / `expires_at`(不是只查库行)
"""

from __future__ import annotations

import json

# =================================================================
# 一、_build_step_payload 的员工分支
# =================================================================


class TestEmployeeStepPayload:
    def test_employee_node_gets_real_identity_not_node_name(self):
        """老 bug: 员工节点的 step 事件是 data={} + label=节点名,
        前端把 `hr_assistant_employee` 直接当人名显示给用户。"""
        from app.api.chat import _build_step_payload

        data = _build_step_payload("hr_assistant_employee", {})
        assert data["employee_id"] == "hr_assistant"
        assert data["display_name"] == "HR 助理"
        assert data["avatar"] == "hr_assistant"
        assert data["title"] == "人事行政专员"

    def test_employee_payload_carries_status(self):
        """规格 §4.5 明列 status。缺了它, 对话流就显示不出忙碌态。"""
        from app.api.chat import _build_step_payload

        data = _build_step_payload("it_support_employee", {})
        assert data["status"] in ("busy", "idle")

    def test_non_employee_node_untouched(self):
        from app.api.chat import _build_step_payload

        data = _build_step_payload("supervisor", {})
        assert "employee_id" not in data

    def test_unregistered_employee_node_degrades_without_raising(self):
        """节点名形如 *_employee 但没注册时, 不应把整条流带崩。"""
        from app.api.chat import _build_step_payload

        data = _build_step_payload("ghost_employee", {})
        assert "employee_id" not in data


class TestEmployeeDispatchHandoffPayload:
    """派单/转交节点此前在真图路径上**零 step**(STEP_INFO 闸门不含员工
    节点), 思考面板永远看不到名册员工。修通后 payload 必须带名册身份
    + kind 字段, 前端的转交动画才有数据可渲染。"""

    def test_dispatch_payload_carries_assigned_employee(self):
        from app.api.chat import _build_step_payload

        data = _build_step_payload(
            "employee_dispatch",
            {"current_employee": "finance", "requested_employee": "", "handoff_hops": 0},
        )
        assert data["kind"] == "dispatch"
        assert data["employee_id"] == "finance"
        assert data["display_name"] == "财务专员"
        assert data["avatar"] == "finance"
        assert data["status"] in ("busy", "idle")

    def test_handoff_payload_carries_new_employee(self):
        from app.api.chat import _build_step_payload

        data = _build_step_payload(
            "handoff",
            {"current_employee": "hr_assistant", "requested_employee": "", "handoff_hops": 1},
        )
        assert data["kind"] == "handoff"
        assert data["employee_id"] == "hr_assistant"
        assert data["display_name"] == "HR 助理"

    def test_handoff_rejected_keeps_original_employee_with_reason(self):
        """HandoffAgent 被拒时**原样回写** current_employee —— payload 必须
        如实反映"仍由原员工处理", 前端才能显示转交未成而不是凭空消失。"""
        from app.api.chat import _build_step_payload

        data = _build_step_payload(
            "handoff",
            {
                "current_employee": "finance",
                "requested_employee": "",
                "handoff_hops": 3,
                "handoff_rejected_reason": "超出跳数上限",
            },
        )
        assert data["kind"] == "handoff"
        assert data["employee_id"] == "finance"
        assert data["handoff_rejected_reason"] == "超出跳数上限"

    def test_handoff_success_has_no_rejected_reason_key(self):
        from app.api.chat import _build_step_payload

        data = _build_step_payload(
            "handoff", {"current_employee": "ops", "handoff_rejected_reason": ""}
        )
        assert "handoff_rejected_reason" not in data

    def test_employee_payload_carries_kind(self):
        from app.api.chat import _build_step_payload

        data = _build_step_payload("finance_employee", {})
        assert data["kind"] == "employee"
        assert data["employee_id"] == "finance"

    def test_step_info_gate_admits_employee_nodes(self):
        """⭐ 真图路径的 reasoning/step 闸门就是 `node in STEP_INFO`
        (chat.py _iter_graph_events)。员工节点不在表里 = 整条员工分支
        零 step 事件 = 思考面板看不到名册员工 —— 这正是本次修的根因。"""
        from app.api.chat import STEP_INFO

        for node in (
            "employee_dispatch",
            "handoff",
            "finance_employee",
            "it_support_employee",
        ):
            assert node in STEP_INFO, f"{node} 不在 STEP_INFO, 真图路径不会发 step"
        assert STEP_INFO["finance_employee"]["label"] == "财务专员"
        assert STEP_INFO["employee_dispatch"]["label"] == "员工派单"
        # 内核节点的既有条目不受追加影响
        assert STEP_INFO["intent_recognition"]["label"] == "意图识别"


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


def _run_stream(monkeypatch, tmp_db_path, *, task_id, graph_updates, yield_tokens=False):
    """驱动 _stream_response, 返回原始 SSE 文本。

    用**假的图**而不是真 LangGraph: 这里要验的是"chat.py 有没有 yield 出
    某个事件", 不是图怎么跑。让真图进来反而把测试变成集成测试的集成测试。

    ⚠️ 图来自函数内 import 的 router_mod.get_graph_async, 所以要打在
       **源模块**上; 打 chat 模块上的同名属性会 AttributeError。
    """
    from app.api import chat
    from app.graph import router as router_mod

    async def _fake_iter(graph, state, config=None):
        for name, out in graph_updates:
            yield ("step", name, out)
        if yield_tokens:
            yield ("token", "general_conversation", "你好")
        # 结束: 让调用方看到"流结束了"

    monkeypatch.setattr(chat, "_iter_graph_events", _fake_iter)

    class _G:
        async def aget_state(self, config):
            return None

    async def _fake_get_graph():
        return _G()

    monkeypatch.setattr(router_mod, "get_graph_async", _fake_get_graph, raising=False)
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

    def test_employee_event_is_emitted(self, monkeypatch, tmp_db_path):
        """⭐ `employee` 事件的生产者。此前同样**根本不存在**。"""
        text = _run_stream(
            monkeypatch,
            tmp_db_path,
            task_id="task_xyz",
            graph_updates=[("hr_assistant_employee", {"current_employee": "hr_assistant"})],
        )
        evs = _events_of(text)
        types = [e["type"] for e in evs]
        assert "employee" in types, f"没有 employee 事件, 实际: {sorted(set(types))}"

        ev = next(e for e in evs if e["type"] == "employee")
        assert ev["employee_id"] == "hr_assistant"
        assert ev["display_name"] == "HR 助理"
        assert ev["avatar"] == "hr_assistant"
        assert ev["status"] in ("busy", "idle")

    def test_employee_event_deduped(self, monkeypatch, tmp_db_path):
        """同一员工连续多步只推一次 —— 否则链路带会被刷屏。"""
        text = _run_stream(
            monkeypatch,
            tmp_db_path,
            task_id="t1",
            graph_updates=[
                ("hr_assistant_employee", {}),
                ("hr_assistant_employee", {}),
                ("hr_assistant_employee", {}),
            ],
        )
        n = sum(1 for e in _events_of(text) if e["type"] == "employee")
        assert n == 1, f"同一员工推了 {n} 次, 应去重为 1 次"

    def test_handoff_switches_announced_employee(self, monkeypatch, tmp_db_path):
        """转交到另一位员工后, 要为**新**员工再推一次。"""
        text = _run_stream(
            monkeypatch,
            tmp_db_path,
            task_id="t1",
            graph_updates=[
                ("hr_assistant_employee", {}),
                ("finance_employee", {}),
            ],
        )
        evs = [e for e in _events_of(text) if e["type"] == "employee"]
        assert [e["employee_id"] for e in evs] == ["hr_assistant", "finance"]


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
        import app.api.extensions as ext_mod
        from app.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
        from app.api.chat import _action_sse_events
        from app.tasks import repo

        repo.ensure_schema()
        task_id = repo.create_task(title="t", employee_id="finance", source="manual")
        for a, b in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"), ("PLANNED", "EXECUTING")):
            repo.compare_and_set_status(task_id, from_status=a, to_status=b, actor="t", reason="t")

        monkeypatch.setattr(
            ext_mod,
            "get_by_id",
            lambda sid: type("E", (), {"id": sid, "enabled": True, "config": {}})(),
        )
        import app.retrieval.mcp_client as mcp_mod

        monkeypatch.setattr(mcp_mod, "make_server_executor", lambda cfg: (lambda t, a: "ok"))

        seen: list[dict] = []
        ctx = ActionContext(task_id=task_id, requested_by="demo")
        from app.actions.bus import action_sink

        with action_sink(seen.append):
            with action_scope(ctx):
                ActionBus(executor=lambda t, a: "ok").invoke(
                    ActionRequest(
                        task_id=task_id,
                        tool_name="submit_reimbursement",
                        args={},
                        server_id="finance_server",
                        declared_risk="EXTERNAL",
                        requested_by="demo",
                    )
                )

        assert seen, "总线没有发出事件"
        sse = _action_sse_events(seen[0], "conv-1", task_id)
        appr = next(e for e in sse if e["type"] == "approval_required")
        assert appr["approval_id"] is not None, "approval_required 缺 approval_id"
        assert appr["expires_at"], "approval_required 缺 expires_at(用户无从判断有效期)"
