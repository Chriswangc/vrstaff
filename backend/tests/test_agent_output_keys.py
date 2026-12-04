"""
================================================================
测试: 三套命名空间的一致性（节点名 / 输出键 / 两张白名单）
================================================================
背景 (ADR-0004):

程序里有**三套**名字在流通, 而过去没有任何东西保证它们对得上:

  1. 图节点名      knowledge_agent / business_agent / troubleshooting /
                   claim_agent / general_conversation
                   —— add_node()、ANSWER_STREAM_NODES、_AGENT_BY_NODE 用
  2. 输出键        knowledge / business / troubleshoot / claim / general /
                   supervisor / final
                   —— agent 往 agent_outputs 里写, fusion_priority 按序读
  3. 两张白名单    ANSWER_STREAM_NODES(节点名) 与 fusion_priority(输出键)

以前 2 ← 1 的映射是 `name.replace("_agent", "")` **猜**出来的, 5 个里错 2 个;
而 supervisor.py 恢复轮更是直接把节点名当输出键写进 agent_outputs,
fusion 永远读不到 —— 用户在"回复后仍缺信息"这条**活**路径上只会拿到兜底文案。

本文件守:
  - 映射由 agent 自己声明 (output_key), 不再推导
  - fusion_priority 里每个键都真的有 agent 写
  - ANSWER_STREAM_NODES 与 output_key 一一对应
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# 1. output_key 声明
# ============================================================

class TestOutputKeyDeclared:
    def test_every_answer_agent_declares_its_key(self):
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE

        missing = [n for n, cls in _AGENT_CLASS_BY_NODE.items() if not cls.output_key]
        assert not missing, f"这些节点对应的 agent 没有声明 output_key: {missing}"

    def test_output_key_is_not_derived_from_name(self):
        """回归: 曾经的 name.replace('_agent','') 推导, 5 个里错 2 个"""
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE

        # 这两个正是推导会出错的: troubleshooting→troubleshoot(少个 i)
        #                                general_conversation→general
        assert _AGENT_CLASS_BY_NODE["troubleshooting"].output_key == "troubleshoot"
        assert _AGENT_CLASS_BY_NODE["general_conversation"].output_key == "general"

    def test_the_two_registries_have_identical_keys(self):
        from app.graph.supervisor import _AGENT_BY_NODE, _AGENT_CLASS_BY_NODE

        assert set(_AGENT_BY_NODE) == set(_AGENT_CLASS_BY_NODE), (
            "两张节点表不一致 —— 恢复轮用 _AGENT_CLASS_BY_NODE 取 output_key, "
            "缺一个节点就会 KeyError"
        )

    def test_output_keys_are_unique(self):
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE

        keys = [cls.output_key for cls in _AGENT_CLASS_BY_NODE.values()]
        dupes = {k for k in keys if keys.count(k) > 1}
        assert not dupes, f"多个 agent 声明了同一个 output_key: {dupes}"

    def test_non_answer_agents_declare_nothing(self):
        """intent/entity/safety/fusion 不写 agent_outputs, 留空是正确的"""
        from app.agents.intent import IntentRecognitionAgent
        from app.agents.safety import SafetyComplianceAgent

        assert IntentRecognitionAgent.output_key == ""
        assert SafetyComplianceAgent.output_key == ""


# ============================================================
# 2. fusion_priority ⊆ 实际被写的键 (Q2-a 的守卫)
# ============================================================

class TestFusionPriorityCoversRealKeys:
    def test_every_fusion_priority_key_is_written_by_some_agent(self):
        from app.domain.loader import get_profile
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE, SupervisorAgent

        profile = get_profile()
        written = {cls.output_key for cls in _AGENT_CLASS_BY_NODE.values()}
        written.add(SupervisorAgent.output_key)   # supervisor 直接作答
        written.add("final")                       # fusion 写 final

        missing = [k for k in profile.fusion_priority if k not in written]
        assert not missing, (
            f"fusion_priority 里的 {missing} 没有任何 agent 写这个键 —— "
            "融合时会静默跳过, 读代码看不出问题"
        )

    def test_no_node_name_leaks_into_fusion_priority(self):
        """回归: 节点名被当输出键用过一次(troubleshooting vs troubleshoot)"""
        from app.domain.loader import get_profile
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE

        profile = get_profile()
        node_names = set(_AGENT_CLASS_BY_NODE)
        leaked = [n for n in node_names if n in profile.fusion_priority]
        assert not leaked, (
            f"fusion_priority 混进了图节点名 {leaked} —— 输出键与节点名是两套命名空间"
        )

    def test_every_answer_node_has_a_reachable_fusion_key(self):
        """反向: 每个产答案的节点, 其 output_key 都得在 fusion_priority 里,
        否则它的答案永远选不中"""
        from app.domain.loader import get_profile
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE

        profile = get_profile()
        unreachable = {
            node: cls.output_key
            for node, cls in _AGENT_CLASS_BY_NODE.items()
            if cls.output_key not in profile.fusion_priority
        }
        assert not unreachable, f"这些 agent 的答案永远不会被融合选中: {unreachable}"


# ============================================================
# 3. ANSWER_STREAM_NODES 与 output_key 一一对应 (Q4-a)
# ============================================================

class TestStreamNodesMatchOutputKeys:
    def test_stream_nodes_and_output_keys_line_up(self):
        from app.domain.loader import get_profile
        from app.graph.supervisor import _AGENT_CLASS_BY_NODE

        profile = get_profile()
        stream_nodes = set(profile.answer_stream_nodes)
        registered = set(_AGENT_CLASS_BY_NODE)

        assert stream_nodes == registered, (
            "token 白名单(节点名)与已注册的业务节点不一致 —— "
            f"只在白名单里: {stream_nodes - registered}; "
            f"只在注册表里: {registered - stream_nodes}"
        )


class TestEmployeeNodesAreStreamed:
    """⭐ 员工节点必须真的走真流式 token。

    为什么单独守: 员工节点**不在** profile 的 answer_stream_nodes 里
    (那个元组有"严格等于已注册业务 Agent"的硬不变量, 塞进去会破坏它),
    而是由 api/chat.py 的 _streaming_nodes() 在**运行时**求并集。

    于是这里有一处真实的回归风险: 有人把 _streaming_nodes() 改回模块级
    常量、或把员工集合算错, 员工回答就会静默退回兜底 delta 路径 ——
    **界面上完全看不出坏了**, 只是"打字机效果没了"。上面那条不变量测试
    抓不到它(它只看 profile 元组), 所以必须单独钉住。
    """

    def test_every_registered_employee_node_is_streamed(self):
        from app.api.chat import _streaming_nodes
        from app.domain.employees import load_employees

        gated = _streaming_nodes()
        specs = load_employees()
        assert specs, "员工注册表为空, 这条测试会空跑 —— 先确认 profile 在位"

        missing = {s.node for s in specs.values() if s.node} - gated
        assert not missing, (
            f"这些员工节点不在流式门控里, 他们的回答会退回非流式补发: {missing}"
        )

    def test_business_nodes_are_still_streamed(self):
        """并集不能把业务 Agent 挤掉 —— 那是同一个并集操作的另一半。"""
        from app.api.chat import _streaming_nodes
        from app.domain.loader import get_profile

        gated = _streaming_nodes()
        missing = set(get_profile().answer_stream_nodes) - gated
        assert not missing, f"业务 Agent 被挤出流式门控: {missing}"

    def test_metadata_nodes_never_streamed(self):
        """意图/实体抽取的 LLM 调用输出的是元数据, 混进回答区就是 JSON 糊脸。"""
        from app.api.chat import _streaming_nodes

        gated = _streaming_nodes()
        for excluded in ("intent_recognition", "entity_extraction", "employee_dispatch"):
            assert excluded not in gated, f"{excluded} 不该进 token 闸门"

    def test_gate_is_not_frozen_at_import(self, monkeypatch):
        """⭐ 门控必须是**惰性求值**, 且注册表坏掉时能自愈。

        若改回模块级常量 `ANSWER_STREAM_NODES | _employee_stream_nodes()`:
        import 期员工注册表一旦不可用, 该并集会被**永久**冻结成"不含员工"的
        集合, 整个进程生命周期的员工回答都无流式, 只留一条 warning 不自愈。

        ⚠️ 这条曾经写成"扫源码里有没有 `_STREAMING_NODES =`", 而真正的模块
        级变量叫 `_STREAMING_CACHE` —— 正则**永远匹配不到**, 也就是说这个
        缺陷被"守住"的方式是让它永远不会红。改为行为断言: 让注册表在调用
        时刻抛异常, 门控必须退回业务节点集合(而不是变成空集或永久残缺)。
        """
        from app.api import chat

        # 先复位: 缓存是进程级的, 可能被前面的用例预热
        chat._reset_streaming_nodes_cache()

        def _boom():
            raise RuntimeError("员工注册表此刻不可用")

        monkeypatch.setattr("app.domain.employees.load_employees", _boom)
        gated = chat._streaming_nodes()

        # 坏掉时必须仍能放行全部业务 Agent(不能变成空集)
        assert set(chat.ANSWER_STREAM_NODES) <= gated, (
            f"注册表不可用时业务 Agent 被挤出流式门控: {set(chat.ANSWER_STREAM_NODES) - gated}"
        )
        assert gated, "门控不能是空集 —— 那等于全站没有真流式"

    def test_gate_recovers_after_registry_comes_back(self, monkeypatch):
        """⭐ 注册表恢复后, 员工节点必须**重新**进得来(证明没有永久冻结)。"""
        from app.api import chat
        from app.domain.employees import load_employees as real_load

        chat._reset_streaming_nodes_cache()

        def _boom():
            raise RuntimeError("暂时不可用")

        monkeypatch.setattr("app.domain.employees.load_employees", _boom)
        chat._streaming_nodes()  # 坏的时候调一次

        monkeypatch.setattr("app.domain.employees.load_employees", real_load)
        chat._reset_streaming_nodes_cache()
        gated = chat._streaming_nodes()
        from app.domain.employees import load_employees

        emp = {s.node for s in load_employees().values() if s.node}
        assert not (emp - gated), f"恢复后员工节点仍进不来: {emp - gated}"

    def test_stream_nodes_exclude_metadata_agents(self):
        """白名单只放产答案的节点, metadata 调用不能混进回答区"""
        from app.domain.loader import get_profile

        profile = get_profile()
        for excluded in ("intent_recognition", "entity_extraction"):
            assert excluded not in profile.answer_stream_nodes


# ============================================================
# 4. 恢复轮真的用 output_key 而不是节点名
# ============================================================

class TestResumePathUsesOutputKey:
    def test_resume_ask_question_reaches_fusion(self):
        """端到端: HITL 恢复轮仍缺信息时, 追问必须落在 fusion 读得到的键上。

        回归的 bug: 原来写 agent_outputs[target_node]（"troubleshooting"）,
        而 fusion_priority 里是 "troubleshoot" —— 用户拿到的是兜底文案。

        走真实入口 DiagnosticGateAgent.__call__（它调 langgraph 的 interrupt,
        这里 patch 掉以绕过 checkpointer）。
        """
        import app.graph.supervisor as sup

        def _fake_agent(state):
            # 恢复轮重跑: 仍然缺信息 → 再次 pending
            return {"diagnostic_pending": {"question": "请提供案件号"}}

        orig_factory = sup._AGENT_BY_NODE
        try:
            sup._AGENT_BY_NODE = {"troubleshooting": _fake_agent}
            # gate 内部 `from langgraph.types import interrupt`, 且无 checkpointer
            # 时 interrupt() 会抛 "outside of a runnable context" —— patch 掉模拟恢复
            import langgraph.types as lgt
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(lgt, "interrupt", lambda _payload: "还需要什么")
                result = sup.DiagnosticGateAgent()(
                    {"diagnostic_pending": {"question": "先给个案例?"}}
                )
        finally:
            sup._AGENT_BY_NODE = orig_factory

        written = set(result.get("agent_outputs") or {})
        assert "troubleshoot" in written, (
            f"追问写到了 {written}, fusion_priority 里没有它 —— 用户只会看到兜底文案"
        )
        assert "troubleshooting" not in written, "又把节点名当输出键用了"
        assert result["agent_outputs"]["troubleshoot"] == "请提供案件号"

    def test_the_declared_key_matches_what_the_agent_writes(self):
        """output_key 与 agent 实际写入的键必须一致(不然声明只是装饰)"""
        from app.agents import knowledge as kn_mod
        from app.agents.knowledge import KnowledgeAgent
        from langchain_core.messages import HumanMessage

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(kn_mod, "grounded_retrieve", lambda **kw: {
                "merged": [], "context_text": "", "has_results": False,
                "is_high_risk": True, "vector_results": [], "bm25_results": [],
                "graph_results": [], "weknora_results": [], "reranked": False,
            })
            out = KnowledgeAgent()({
                "messages": [HumanMessage(content="无关问题")], "entities": [],
            })

        written = set(out.get("agent_outputs") or {})
        assert written == {KnowledgeAgent.output_key}, (
            f"KnowledgeAgent 声明 output_key={KnowledgeAgent.output_key!r} "
            f"但实际写了 {written}"
        )
