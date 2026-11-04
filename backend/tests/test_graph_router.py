"""graph/router.py + supervisor.py 单元测试 — Phase 3 Supervisor 编排"""
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_route_after_intent_general():
    from app.graph.router import route_after_intent
    assert route_after_intent({"intent": "general"}) == "general_conversation"


def test_route_after_intent_transfer():
    from app.graph.router import route_after_intent
    assert route_after_intent({"intent": "transfer"}) == "answer_fusion"


def test_route_after_intent_other():
    from app.graph.router import route_after_intent
    assert route_after_intent({"intent": "knowledge"}) == "entity_extraction"
    assert route_after_intent({"intent": "anything"}) == "entity_extraction"
    assert route_after_intent({}) == "general_conversation"  # default intent=general


# ============================================================
# Phase 3: route_after_supervisor — LLM 决策 → 节点
# ============================================================

def test_route_after_supervisor_decision_nodes():
    from app.graph.router import route_after_supervisor
    assert route_after_supervisor({"supervisor_decision": "knowledge_agent"}) == "knowledge_agent"
    assert route_after_supervisor({"supervisor_decision": "business_agent"}) == "business_agent"
    assert route_after_supervisor({"supervisor_decision": "troubleshooting"}) == "troubleshooting"
    assert route_after_supervisor({"supervisor_decision": "claim_agent"}) == "claim_agent"


def test_route_after_supervisor_direct_goes_to_safety():
    """supervisor 直接作答 → 仍强制经过安全合规层 (红线不可绕过)"""
    from app.graph.router import route_after_supervisor
    assert route_after_supervisor({"supervisor_decision": "direct"}) == "safety_compliance"


def test_route_after_supervisor_missing_decision_falls_back_to_intent():
    """决策缺失 → 按 intent 静态兜底"""
    from app.graph.router import route_after_supervisor
    assert route_after_supervisor({"intent": "business"}) == "business_agent"
    assert route_after_supervisor({}) == "knowledge_agent"


# ============================================================
# SupervisorAgent 节点 — LLM 工具选择 + 降级
# ============================================================

def _make_state(msg: str, intent: str = "knowledge", agent_outputs: dict | None = None):
    from langchain_core.messages import HumanMessage
    return {
        "messages": [HumanMessage(content=msg)],
        "intent": intent,
        "agent_outputs": agent_outputs or {},
    }


def test_supervisor_llm_tool_call_routes_to_agent():
    """LLM 返回 tool_calls → 决策为对应节点"""
    from app.graph import supervisor as sup
    from langchain_core.messages import AIMessage

    llm = MagicMock()
    llm.bind_tools.return_value.invoke.return_value = AIMessage(
        content="",
        tool_calls=[{"name": "ask_troubleshoot", "args": {"question": "报错"}, "id": "c1"}],
    )
    with patch.object(sup, "get_llm", return_value=llm):
        out = sup.SupervisorAgent()(_make_state("系统报错了"))

    assert out["supervisor_decision"] == "troubleshooting"


def test_supervisor_direct_answer_written_to_agent_outputs():
    """LLM 不调工具直接作答 → 内容进 agent_outputs['supervisor'], 决策 direct"""
    from app.graph import supervisor as sup
    from langchain_core.messages import AIMessage

    llm = MagicMock()
    llm.bind_tools.return_value.invoke.return_value = AIMessage(content="你好呀")
    with patch.object(sup, "get_llm", return_value=llm):
        out = sup.SupervisorAgent()(_make_state("你好", intent="general"))

    assert out["supervisor_decision"] == "direct"
    assert out["agent_outputs"]["supervisor"] == "你好呀"


def test_supervisor_llm_failure_degrades_to_static_intent():
    """LLM 调用失败 → 静态 intent 映射兜底 (调度不是单点依赖)"""
    from app.graph import supervisor as sup

    llm = MagicMock()
    llm.bind_tools.return_value.invoke.side_effect = RuntimeError("api down")
    with patch.object(sup, "get_llm", return_value=llm):
        out = sup.SupervisorAgent()(_make_state("退款多久", intent="business"))

    assert out["supervisor_decision"] == "business_agent"


def test_supervisor_garbage_output_degrades_to_static_intent():
    """无 tool_calls 且无内容 → 静态降级"""
    from app.graph import supervisor as sup
    from langchain_core.messages import AIMessage

    llm = MagicMock()
    llm.bind_tools.return_value.invoke.return_value = AIMessage(content="")
    with patch.object(sup, "get_llm", return_value=llm):
        out = sup.SupervisorAgent()(_make_state("查配置", intent="knowledge"))

    assert out["supervisor_decision"] == "knowledge_agent"


# ============================================================
# 整图构建 + checkpointer 持久化 (真实 langgraph, 全 fake agent)
# ============================================================

def _build_fake_graph(monkeypatch, tmp_path, troubleshoot_factory=None, decision="troubleshooting"):
    """全 fake agent 的真实 langgraph 图 (带 SqliteSaver)

    被替换的"agent 类"需是零参工厂 (build_supervisor_graph 会实例化它们),
    返回可调用节点: __call__(state) -> dict
    troubleshoot_factory: 自定义诊断节点工厂 (HITL 测试用)
    """
    import sqlite3

    from app.graph import supervisor as sup
    from langgraph.checkpoint.sqlite import SqliteSaver

    def _node(update):
        return lambda state: update(state)

    monkeypatch.setattr(sup, "IntentRecognitionAgent", lambda: _node(lambda s: {"intent": "knowledge"}))
    monkeypatch.setattr(sup, "EntityExtractionAgent", lambda: _node(lambda s: {"entities": []}))

    monkeypatch.setattr(
        sup, "SupervisorAgent",
        lambda: _node(lambda s: {"supervisor_decision": decision}),
    )
    monkeypatch.setattr(sup, "KnowledgeAgent", lambda: _node(lambda s: {"agent_outputs": {"knowledge": "知识回答"}}))
    monkeypatch.setattr(sup, "BusinessAgent", lambda: _node(lambda s: {"agent_outputs": {"business": "业务回答"}}))
    monkeypatch.setattr(
        sup, "TroubleshootingAgent",
        troubleshoot_factory or (lambda: _node(lambda s: {"agent_outputs": {"troubleshoot": "排查回答"}})),
    )
    monkeypatch.setattr(sup, "ClaimAgent", lambda: _node(lambda s: {"agent_outputs": {"claim": "工单回答"}}))
    monkeypatch.setattr(sup, "GeneralConversationAgent", lambda: _node(lambda s: {"agent_outputs": {"general": "闲聊回答"}}))
    monkeypatch.setattr(sup, "SafetyComplianceAgent", lambda: _node(lambda s: {"safety_checks": {"disclaimer_added": True}}))

    def _fusion_update(state):
        from langchain_core.messages import AIMessage
        outputs = state.get("agent_outputs") or {}
        final = outputs.get("knowledge") or outputs.get("troubleshoot") or outputs.get("supervisor") or "兜底"
        return {"messages": [AIMessage(content=final)], "agent_outputs": {**outputs, "final": final}}

    monkeypatch.setattr(sup, "AnswerFusionAgent", lambda: _node(_fusion_update))

    db_path = str(tmp_path / "ckpt.db")
    conn = sqlite3.connect(db_path, check_same_thread=False)
    saver = SqliteSaver(conn)
    return sup.build_supervisor_graph(checkpointer=saver)


def test_build_supervisor_graph_with_checkpointer_persists_messages(monkeypatch, tmp_path):
    """thread_id 相同的两次 invoke: 第二次应能读到第一次的消息 (多轮记忆)"""
    graph = _build_fake_graph(monkeypatch, tmp_path)
    from langchain_core.messages import HumanMessage

    cfg = {"configurable": {"thread_id": "conv_ckpt_1"}}

    graph.invoke({"messages": [HumanMessage(content="第一轮问题")], "intent": "", "agent_outputs": {}}, cfg)
    graph.invoke({"messages": [HumanMessage(content="第二轮问题")], "intent": "", "agent_outputs": {}}, cfg)

    snap = graph.get_state(cfg)
    contents = [m.content for m in snap.values["messages"] if getattr(m, "content", None)]
    assert "第一轮问题" in contents
    assert "第二轮问题" in contents
    assert "排查回答" in contents  # 第一轮的 fusion 输出也在消息链里


def test_build_supervisor_graph_routes_via_supervisor_decision(monkeypatch, tmp_path):
    """supervisor 决策 knowledge_agent → knowledge 分支产出 → fusion 融合"""
    graph = _build_fake_graph(monkeypatch, tmp_path, decision="knowledge_agent")
    from langchain_core.messages import HumanMessage

    result = graph.invoke(
        {"messages": [HumanMessage(content="网关怎么配置")], "intent": "", "agent_outputs": {}},
        {"configurable": {"thread_id": "conv_ckpt_2"}},
    )
    assert result["agent_outputs"]["final"] == "知识回答"
    assert result["safety_checks"]["disclaimer_added"] is True


# ============================================================
# Phase 3 HITL: interrupt 暂停 + Command(resume) 恢复
# ============================================================

def test_diagnostic_gate_interrupts_and_resumes(monkeypatch, tmp_path):
    """诊断等待用户输入: 图挂起 → interrupt payload → resume 完成诊断"""
    from langchain_core.messages import HumanMessage
    from langgraph.types import Command

    calls = {"n": 0}

    def _troubleshoot_factory():
        def node(state):
            calls["n"] += 1
            if calls["n"] == 1:
                # 第一次: 诊断需要用户贴日志
                return {"diagnostic_pending": {"question": "请贴一下报错日志"}}
            # 恢复后的重诊断: 拿到用户补充 → 完成
            assert state.get("diagnostic_resume_reply") == "NPE at X.java:100"
            return {"agent_outputs": {"troubleshoot": "定位完成: 空指针"}, "retrieval_results": {}}
        return node

    graph = _build_fake_graph(monkeypatch, tmp_path, troubleshoot_factory=_troubleshoot_factory)
    cfg = {"configurable": {"thread_id": "conv_hitl_1"}}

    # 第一次执行: 在 diagnostic_gate 暂停
    graph.invoke(
        {"messages": [HumanMessage(content="ERR-5001")], "intent": "", "agent_outputs": {}},
        cfg,
    )
    snap = graph.get_state(cfg)
    assert snap.next, "图应处于挂起状态"
    interrupt_values = [
        getattr(intr, "value", None)
        for task in (snap.tasks or [])
        for intr in (getattr(task, "interrupts", None) or [])
    ]
    assert {"type": "diagnostic_waiting", "question": "请贴一下报错日志"} in interrupt_values

    # 用户回复 → Command(resume) 恢复
    result = graph.invoke(Command(resume="NPE at X.java:100"), cfg)
    assert result["agent_outputs"]["final"] == "定位完成: 空指针"
    assert calls["n"] == 2


def test_diagnostic_gate_passthrough_when_no_pending(monkeypatch, tmp_path):
    """无诊断挂起 → gate 直通, 不触发 interrupt"""
    graph = _build_fake_graph(monkeypatch, tmp_path)
    from langchain_core.messages import HumanMessage

    result = graph.invoke(
        {"messages": [HumanMessage(content="常规问题")], "intent": "", "agent_outputs": {}},
        {"configurable": {"thread_id": "conv_hitl_2"}},
    )
    assert result["agent_outputs"]["final"] == "排查回答"


def test_get_graph_singleton():
    """get_graph() returns same instance on subsequent calls."""
    from app.graph import router
    router.reset_graph_cache()  # ⚠️ 走公共 API, 不戳 _graph_sync 内部变量 (S1 起缓存已拆双份)
    fake_graph = MagicMock()
    with patch.object(router, "build_graph", return_value=fake_graph):
        a = router.get_graph()
        b = router.get_graph()
    assert a is b
    assert a is fake_graph


def test_get_graph_builds_once():
    """build_graph called only once across multiple get_graph calls."""
    from app.graph import router
    router.reset_graph_cache()
    with patch.object(router, "build_graph") as mock_build:
        mock_build.return_value = MagicMock()
        router.get_graph()
        router.get_graph()
        router.get_graph()
    assert mock_build.call_count == 1
