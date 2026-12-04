"""
================================================================
守卫: 派单上下文必须带 intent/entities, 且 **prompt 一个字都不许动**
================================================================

背景 (审计 D-4, 2026-10-21 报告 §7):

  "supervisor 的 prompt 拿不到 intent 与 entities → 同一问题被分类两次"

  · 上游 intent 节点在**合并调用**里已经把错误码/工单号抽出来了
    (intent.py 的 entities 字段), 而 supervisor 只能让模型**重新从字符串里
    认一遍** —— 上游已产出的结构化证据被丢弃。
  · 而"intent 与 supervisor 决策不一致"这件事**无人观测**:
    dispatch_log 只记 decision, 不记 intent。

本批(7-I)的处置 —— 经用户拍板, **只做"把 intent/entities 补进派单上下文"**:

  · 黄金集跑的是**整图**(含 supervisor), 门禁余量只有 2 条
    ⇒ 动 prompt 会改黄金集基线 ⇒ **不动 prompt 模板、不动基线**。
  ⇒ 于是把上游证据带进**派单记录**(侧车), 并让"intent 与决策不一致"
    变成可读事实。

⭐ 本文件同时把"不动 prompt"这条约束**变成能变红的守卫**:
  把 intent/entities 塞进 prompt 是最容易想到的"修法", 但它会动基线
  —— 所以这里钉住"supervisor 发给 LLM 的消息逐字未变",
  以后谁想动它, 必须先显式改这条守卫(而不是悄悄改掉基线)。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 去掉 append_dispatch 里的上下文 → test_dispatch_record_carries_intent_and_entities 变红
  · 员工派单不写记录 → test_employee_dispatch_records_decision 变红
  · intent_mismatches 恒返回空 → test_intent_mismatch_is_observable 变红
  · 把 intent/entities 拼进 HumanMessage → test_supervisor_prompt_is_verbatim 变红
  · 员工派单改用 type="dispatch" → test_employee_dispatch_does_not_pollute_used_agents 变红
"""

from langchain_core.messages import HumanMessage

# ---------------------------------------------------------------- 工具


class _FakeResponse:
    """模拟 LLM 返回一次工具调用。"""

    def __init__(self, tool_name: str):
        self.tool_calls = [{"name": tool_name, "args": {}, "id": "c1"}]
        self.content = ""


class _FakeLLM:
    def __init__(self):
        self.bound_tool_names: list[str] = []

    def bind_tools(self, tools):
        self.bound_tool_names = [t.name for t in tools]
        return self


def _tool_for_node(node: str) -> str:
    """节点名 → profile 里的派单工具名。"""
    from app.graph import supervisor as sup

    for name, target in sup.TOOL_TO_NODE.items():
        if target == node:
            return name
    raise AssertionError(f"profile 里没有 {node} 的派单工具")


def _run_supervisor(monkeypatch, state: dict, tool_name: str) -> tuple[dict, list]:
    """跑一次 supervisor 节点, 返回 (节点返回, 发给 LLM 的消息)。"""
    from app.graph import supervisor as sup

    captured: list = []

    def _fake_chat_invoke(model, messages, *, node="", **kwargs):
        captured.extend(messages)
        return _FakeResponse(tool_name)

    monkeypatch.setattr(sup, "get_llm", lambda *a, **k: _FakeLLM())
    monkeypatch.setattr(sup, "chat_invoke", _fake_chat_invoke)
    return sup.SupervisorAgent()(state), captured


# ---------------------------------------------------------------- 1. 派单记录带上下文


def test_dispatch_record_carries_intent_and_entities(monkeypatch):
    """每条派单记录都必须带 intent + entities(上游证据不再被丢弃)。

    变红方式: 去掉 append_dispatch 里附加上下文的逻辑。
    """
    state = {
        "messages": [HumanMessage(content="我的工单号 TKT-001 报错 ERR-1002")],
        "intent": "troubleshoot",
        "entities": [{"type": "ticket_id", "value": "TKT-001"}],
        "dispatch_log": [],
        "agent_outputs": {},
        "degradations": [],
    }

    out, _ = _run_supervisor(monkeypatch, state, _tool_for_node("troubleshooting"))

    dispatches = [e for e in out["dispatch_log"] if e.get("type") == "dispatch"]
    assert dispatches, f"没有派单记录: {out.get('dispatch_log')}"
    for entry in dispatches:
        assert entry.get("intent") == "troubleshoot", f"派单记录没有 intent: {entry}"
        assert entry.get("entities"), f"派单记录没有 entities: {entry}"


def test_employee_dispatch_records_decision(monkeypatch):
    """员工派单也要**留痕**, 并带上 intent/entities。

    变红方式: 去掉 EmployeeDispatchAgent 里的 dispatch_log 回写。
    """
    from app.agents.employees import EmployeeDispatchAgent

    state = {
        "messages": [HumanMessage(content="报销单在哪提交")],
        "intent": "business",
        "entities": [{"type": "system", "value": "报销系统"}],
        "current_employee": "finance",
        "dispatch_log": [],
        "agent_outputs": {},
        "degradations": [],
    }

    out = EmployeeDispatchAgent()(state)

    records = [e for e in out.get("dispatch_log") or [] if e.get("type") == "employee_dispatch"]
    assert records, f"员工派单没有留痕: {out.get('dispatch_log')}"
    record = records[0]
    assert record.get("decision") == "finance", f"派单记录没记受理人: {record}"
    assert record.get("intent") == "business", f"派单记录没有 intent: {record}"
    assert record.get("entities"), f"派单记录没有 entities: {record}"
    assert record.get("reason"), f"派单记录没记原因: {record}"


def test_employee_dispatch_does_not_pollute_used_agents(monkeypatch):
    """员工派单**不得**混进 used_agents 的口径 —— 那会改变 supervisor 的路由。

    ⚠️ used_agents 是 supervisor 第二跳"已派过谁"的判据; 员工分支虽然与它
      互斥, 但口径是全局的 —— 混进去会让"已派过谁"多出一个**不是 agent 的
      东西**(employee_id), 进而影响工具过滤。
    """
    from app.agents.employees import EmployeeDispatchAgent
    from app.graph.dispatch_log import used_agents

    state = {
        "messages": [HumanMessage(content="报销单在哪提交")],
        "intent": "business",
        "entities": [],
        "current_employee": "finance",
        "dispatch_log": [],
        "agent_outputs": {},
        "degradations": [],
    }

    out = EmployeeDispatchAgent()(state)

    assert used_agents(out) == [], (
        f"员工派单污染了 used_agents: {used_agents(out)} —— "
        "会让 supervisor 第二跳的工具过滤摘错东西"
    )


# ---------------------------------------------------------------- 2. intent 与决策不一致可观测


def test_intent_mismatch_is_observable():
    """intent 与决策不一致时, 必须能被**读出来**。

    变红方式: 让 intent_mismatches 恒返回空列表。
    """
    from app.graph.dispatch_log import intent_mismatches

    state = {
        "dispatch_log": [
            {
                "hop": 1,
                "type": "dispatch",
                "decision": "knowledge_agent",
                "intent_node": "business_agent",
                "intent": "business",
                "source": "llm",
            }
        ]
    }

    mismatches = intent_mismatches(state)
    assert len(mismatches) == 1, f"不一致没有被观测到: {mismatches}"
    assert mismatches[0]["intent"] == "business"
    assert mismatches[0]["intent_node"] == "business_agent"
    assert mismatches[0]["decision"] == "knowledge_agent"


def test_consistent_dispatch_is_not_a_mismatch():
    """决策与 intent 一致时**不许**报不一致(否则告警会被噪声淹没)。"""
    from app.graph.dispatch_log import intent_mismatches

    state = {
        "dispatch_log": [
            {
                "hop": 1,
                "type": "dispatch",
                "decision": "business_agent",
                "intent_node": "business_agent",
                "intent": "business",
                "source": "llm",
            }
        ]
    }

    assert intent_mismatches(state) == []


def test_direct_decision_is_not_a_mismatch():
    """"直接作答"是合法分支, 不算 intent 与决策打架。"""
    from app.graph.dispatch_log import intent_mismatches

    state = {
        "dispatch_log": [
            {
                "hop": 1,
                "type": "dispatch",
                "decision": "direct",
                "intent_node": "business_agent",
                "intent": "business",
                "source": "llm",
            }
        ]
    }

    assert intent_mismatches(state) == []


def test_static_fallback_is_not_a_mismatch(monkeypatch):
    """静态兜底的决策**就是** intent 的映射 ⇒ 天然一致, 不许报不一致。"""
    from app.graph import supervisor as sup
    from app.graph.dispatch_log import intent_mismatches

    state = {
        "messages": [HumanMessage(content="随便问问")],
        "intent": "claim",
        "entities": [],
        "dispatch_log": [],
        "agent_outputs": {},
        "degradations": [],
    }

    def _boom(*a, **k):
        raise RuntimeError("模拟 LLM 挂了")

    monkeypatch.setattr(sup, "get_llm", lambda *a, **k: _FakeLLM())
    monkeypatch.setattr(sup, "chat_invoke", _boom)

    out = sup.SupervisorAgent()(state)

    assert intent_mismatches(out) == [], (
        f"静态兜底被误报成不一致: {intent_mismatches(out)}"
    )


# ---------------------------------------------------------------- 3. prompt 一个字都不许动


def test_supervisor_prompt_is_verbatim(monkeypatch):
    """⭐ supervisor 发给 LLM 的消息**逐字未变**。

    这条守卫把"不动 prompt 模板、不动黄金集基线"这条约束**变成可执行的**:
    以后谁想把 intent/entities 塞进 prompt (那是 D-4 最直觉的修法),
  必须先显式改掉这条守卫 —— 而不是悄悄把黄金集基线挪走。

    变红方式: 在 HumanMessage 里拼上 intent/entities 摘要。
    """
    from app.graph import supervisor as sup

    user_text = "我的工单号 TKT-001 报错 ERR-1002，怎么处理"
    state = {
        "messages": [HumanMessage(content=user_text)],
        "intent": "troubleshoot",
        "entities": [{"type": "ticket_id", "value": "TKT-001"}],
        "dispatch_log": [],
        "agent_outputs": {},
        "degradations": [],
    }

    _out, messages = _run_supervisor(
        monkeypatch, state, _tool_for_node("troubleshooting")
    )

    assert len(messages) == 2, f"supervisor 的消息条数变了: {len(messages)}"
    system_msg, human_msg = messages[0], messages[1]

    assert system_msg.content == sup.SUPERVISOR_SYSTEM_PROMPT, (
        "supervisor 的系统提示词被改了 —— 黄金集基线会跟着动"
    )
    assert human_msg.content == user_text, (
        f"supervisor 的用户消息被改了(应逐字等于用户原话):\n{human_msg.content!r}"
    )
    # ⚠️ 只查"**原话里没有**"的那些 token: 用户自己打的 "TKT-001" 出现在
    #   prompt 里是正常的(那本来就是原话), 把它当"泄漏"会把这条守卫
    #   变成永远红的假警报 —— 而假警报的守卫等于没有守卫。
    upstream_tokens = [
        state["intent"],
        *(str(e.get("value", "")) for e in state["entities"]),
    ]
    for token in upstream_tokens:
        if not token or token in user_text:
            continue
        assert token not in human_msg.content, (
            f"上游结构化证据被拼进了 prompt: {token!r} —— 这会改变黄金集基线"
        )


# ---------------------------------------------------------------- 4. 上下文归一


def test_entities_none_is_normalized_to_empty_list():
    """state["entities"] 为 None 时必须归一成 [](AGENTS.md §11.2 那个坑)。"""
    from app.graph.dispatch_log import upstream_context

    ctx = upstream_context({"intent": "knowledge", "entities": None})

    assert ctx["entities"] == [], f"None 没被归一: {ctx}"
    assert ctx["intent"] == "knowledge"


def test_upstream_context_does_not_alias_state_list():
    """上下文里的 entities 必须是**副本** —— 调用方改了它不能污染 state。"""
    from app.graph.dispatch_log import upstream_context

    entities = [{"type": "ticket_id", "value": "TKT-001"}]
    ctx = upstream_context({"intent": "knowledge", "entities": entities})

    ctx["entities"].append({"type": "x", "value": "y"})

    assert len(entities) == 1, "上下文里的 entities 与 state 共享同一个列表"
