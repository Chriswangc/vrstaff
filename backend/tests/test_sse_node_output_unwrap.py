"""
================================================================
模块名: test_sse_node_output_unwrap.py
作用: on_chain_end 事件取值 — SSE 思考面板能否显示真实节点结果
级别: L0 单元测试
================================================================

真实 bug (端到端 HTTP 验证时发现):

后端日志里 intent 节点**明明判对了**:
    [Agent:intent_recognition] 意图: knowledge (置信度: 0.95)
但 SSE 推给前端的是:
    {"intent":"general","confidence":0.0}  +  ROLE 小助手
    entities: []   supervisor decision: ""

⭐ 症状极具迷惑性: **答案本身是对的**(图按真实意图跑完了),
只有思考面板显示成"闲聊"。看起来像意图识别坏了, 实际只是事件取值错了 ——
排障方向会被完全带偏到 LLM/prompt 上(我第一次就查错了地方)。

⚠️ 本文件的事件形状来自**实测探针**, 不是照文档推断的:
  每个节点会触发 **3 次** on_chain_end, 且 `event["output"]` 恒为 None:

    #1  data.output = IntentResult   (LLM 层的结构化对象)
    #2  data.output = str            (链层文本)
    #3  data.output = dict           ← **唯一带 intent/entities 的节点返回值**

    实测样本:
      #1 {'intent':'knowledge'}(IntentResult)  #2 str  #3 {'intent':'knowledge'}
"""

from app.api.chat import _build_step_payload, _node_output


def _ev(data_output):
    """构造一个 on_chain_end 事件 (output 恒为 None, 真实行为)"""
    return {"event": "on_chain_end", "output": None, "data": {"output": data_output}}


class _FakeIntentResult:
    """LLM 层结构化对象: 既不是 dict 也不是 str"""
    intent = "knowledge"


class TestNodeOutputExtraction:
    def test_takes_dict_layer(self):
        assert _node_output(_ev({"intent": "knowledge"})) == {"intent": "knowledge"}

    def test_ignores_structured_object_layer(self):
        """第 1 层是 IntentResult, 取到会让面板拿到取不到字段的对象"""
        assert _node_output(_ev(_FakeIntentResult())) == {}

    def test_ignores_str_layer(self):
        assert _node_output(_ev("一些链层文本")) == {}

    def test_falls_back_to_top_level_dict(self):
        assert _node_output({"output": {"intent": "x"}}) == {"intent": "x"}

    def test_empty_and_malformed_are_empty(self):
        assert _node_output(_ev({})) == {}
        assert _node_output(_ev(None)) == {}
        assert _node_output({}) == {}


class TestThreeLayerEventSequence:
    """
    ⭐ 真实序列: 同一节点 3 次 on_chain_end, 只有第 3 次是 dict。
    打标时机错了, 第 3 次会被 seen_nodes 挡掉 —— 这正是 bug 的成因。
    """

    def test_only_dict_layer_carries_payload(self):
        layers = [
            _ev(_FakeIntentResult()),
            _ev("链层文本"),
            _ev({"intent": "knowledge", "intent_confidence": 0.95}),
        ]
        payloads = [_node_output(e) for e in layers]
        assert payloads[0] == {} and payloads[1] == {}
        assert payloads[2]["intent"] == "knowledge", "只有 dict 层带节点返回值"

        # 逐层消费 + seen_nodes 语义: 前两层空 → 不打标, 第三层才拿到
        seen = set()
        got = {}
        for e in layers:
            if "intent_recognition" in seen:
                continue
            out = _node_output(e)
            if not out:
                continue
            seen.add("intent_recognition")
            got = out
        assert got["intent"] == "knowledge"
        assert got["intent_confidence"] == 0.95


class TestStepPayloadSeesRealResult:
    def test_payload_reports_real_intent_not_default(self):
        wrapped = _ev({
            "intent": "knowledge",
            "intent_confidence": 0.9,
            "intent_source": "deepseek",
            "intent_probabilities": {"knowledge": 0.9, "business": 0.1},
        })
        before = _build_step_payload("intent_recognition", wrapped)
        after = _build_step_payload("intent_recognition", _node_output(wrapped))

        assert before["intent"] == "general", "未取值时确实是默认值(复现 bug)"
        assert before["confidence"] == 0.0
        assert after["intent"] == "knowledge"
        assert after["confidence"] == 0.9
        assert after["source"] == "deepseek"
        assert after["probabilities"]["knowledge"] == 0.9

    def test_safety_checks_survive_extraction(self):
        """safety 是红线, 取值出错会让安全判定在面板上不可见"""
        ev = _ev({"safety_checks": {
            "disclaimer_added": True, "sensitive_masked": True, "should_transfer": True,
        }})
        data = _build_step_payload("safety_compliance", _node_output(ev))
        assert data["disclaimer"] is True
        assert data["masked"] is True
        assert data["transfer"] is True

    def test_entities_survive_extraction(self):
        """只展示链接成功的实体名 (entity_extraction 分支的既有契约)"""
        ev = _ev({"entities": [
            {"canonical": "支付网关", "label": "Product", "linked": True},
            {"canonical": "未链接", "label": "Feature", "linked": False},
        ]})
        data = _build_step_payload("entity_extraction", _node_output(ev))
        assert data["entities"] == ["支付网关"]

    def test_supervisor_decision_survives_extraction(self):
        ev = _ev({"supervisor_decision": "knowledge_agent",
                  "judgment_tool_suggestion": {}})
        data = _build_step_payload("supervisor", _node_output(ev))
        assert data["decision"] == "knowledge_agent"
        assert data["to_agent"] != "未决定"

    def test_retrieval_survives_extraction(self):
        ev = _ev({"retrieval_results": {
            "merged": [{"content": "x"}], "weknora_results": [], "has_results": True,
        }})
        data = _build_step_payload("retrieval", _node_output(ev))
        assert data["result_count"] == 1
        assert data["has_results"] is True


class TestIntentAgentReturnsConfidence:
    """
    ⭐ intent 节点必须把 confidence 回传, 否则 SSE 面板恒显示 0.0。

    实测: 日志里明明是 "意图: knowledge (置信度: 0.95)",
    但节点只 `return {"intent": intent}` 把 confidence 丢了 →
    面板显示 0.0, 看起来像"模型没把握"。这类"日志对、面板错"的
    不一致极难排查, 因为两边读的是同一个节点。
    """

    def test_structured_path_returns_confidence(self, monkeypatch):
        from app.agents.intent import IntentRecognitionAgent, IntentResult
        from langchain_core.messages import HumanMessage

        calls = {"n": 0}

        class FakeLLM:
            def with_structured_output(self, schema, **kw):
                class _S:
                    def invoke(self, messages):
                        calls["n"] += 1
                        return IntentResult(
                            intent="knowledge", confidence=0.95, reason="查配置")
                return _S()

        monkeypatch.setattr("app.agents.intent.get_llm", lambda **k: FakeLLM())
        out = IntentRecognitionAgent()({
            "messages": [HumanMessage(content="支付网关限流怎么配")],
        })
        assert out["intent"] == "knowledge"
        assert out["intent_confidence"] == 0.95, "confidence 不得被丢弃"
        assert calls["n"] == 1, "应走结构化路径, 不该触发降级"

    def test_confidence_survives_into_step_payload(self):
        """端到端: 节点回传 → 面板显示真实置信度"""
        ev = _ev({
            "intent": "knowledge",
            "intent_confidence": 0.95,
            "intent_source": "deepseek",
        })
        data = _build_step_payload("intent_recognition", _node_output(ev))
        assert data["intent"] == "knowledge"
        assert data["confidence"] == 0.95
        assert data["source"] == "deepseek"

    def test_fallback_path_also_reports_confidence(self, monkeypatch):
        """降级路径同样要带 confidence, 否则降级时面板反而"没数据" """
        from app.agents.intent import IntentRecognitionAgent
        from langchain_core.messages import HumanMessage

        class FakeLLM:
            def with_structured_output(self, schema, **kw):
                class _S:
                    def invoke(self, messages):
                        return None  # 触发降级
                return _S()

            def invoke(self, messages):
                class _R:
                    content = '{"intent": "troubleshoot", "confidence": 0.88}'
                return _R()

        monkeypatch.setattr("app.agents.intent.get_llm", lambda **k: FakeLLM())
        out = IntentRecognitionAgent()({
            "messages": [HumanMessage(content="ERR-SYS5001 怎么处理")],
        })
        assert out["intent"] == "troubleshoot"
        assert out["intent_confidence"] == 0.88
        assert out["intent_source"] == "deepseek_fallback"


class TestNoneValueNotMissingKey:
    """
    ⭐⭐ `dict.get(k, default)` 的默认值**只在键不存在时**生效。
    键存在但值为 None 时照样返回 None, 紧接着 .get()/下标就抛
    'NoneType' object is not subscriptable。

    实测: 图里多数节点的 state 都带 `agent_outputs` 键但值为 None,
    `node_output.get("agent_outputs", {})` 于是返回 None →
    `outputs.get("final")` 直接崩, 用户端表现为 `[错误] NoneType...`。
    """

    def test_agent_outputs_none_does_not_crash(self):
        """
        ⭐ 切片 1：内核的答案在 **messages** 里，不再有 `agent_outputs`。
        这条改成守内核的取值路径：答案必须从 messages 读，
        且**键存在但值为 None** 时不能崩。
        """
        import inspect

        from app.api import chat

        src = inspect.getsource(chat)
        assert 'node_output.get("agent_outputs") or {}' not in src, (
            "内核路径不读 agent_outputs（那是旧编排的取值路径）"
        )
        assert 'node_output.get("messages") or []' in src, (
            "内核的答案必须从 messages 读（messages[-1] 是最终答案）"
        )

    def test_step_payload_tolerates_none_valued_keys(self):
        """
        同一类错误在 _build_step_payload 里有三处:
        retrieval_results / judgment_gate_stats / merged / weknora_results /
        safety_checks / entities —— 键存在但值为 None 都不能崩。
        """
        # retrieval_results 存在但为 None
        data = _build_step_payload("retrieval", _node_output(_ev({"retrieval_results": None})))
        assert data["result_count"] == 0
        assert data["weknora_count"] == 0

        # safety_checks 存在但为 None —— 安全信息不能因此崩掉或误报
        data = _build_step_payload(
            "safety_compliance", _node_output(_ev({"safety_checks": None})))
        assert data["disclaimer"] is False
        assert data["masked"] is False
        assert data["transfer"] is False

        # merged / weknora_results 为 None (在 retrieval_results **内部**)
        data = _build_step_payload("retrieval", _node_output(_ev({
            "retrieval_results": {"merged": None, "weknora_results": None}})))
        assert data["result_count"] == 0
        assert data["weknora_count"] == 0

    def test_entities_none_tolerated(self):
        data = _build_step_payload(
            "entity_extraction", _node_output(_ev({"entities": None})))
        assert data["entities"] == []


class TestErrorDoesNotLeakUpstreamDetail:
    """
    ⭐ SSE 错误事件**不能**把上游异常原样透给前端。

    实测踩过: LLM 配额耗尽时异常体长这样 ——
      {'type':'error','error':{'type':'rate_limit_error',
       'message':'已达到 Token Plan 用量上限：... (2056)','http_code':'429'},
       'request_id':'0708d4cb3d14c037f6b1f75387d7bf70'}
    str(e) 透传会把 request_id、账户/配额信息摊到浏览器控制台。
    """

    def test_error_payload_is_generic(self):
        import inspect
        import re

        from app.api import chat

        src = inspect.getsource(chat)
        assert not re.search(
            r'yield _sse\(\{\s*"type":\s*"error",\s*"message":\s*str\(e\)', src), \
            "不得把 str(e) 原样透给前端"
        assert "服务暂时不可用" in src, "应有用户可理解的通用错误文案"

    def test_exception_detail_goes_to_log(self):
        import inspect

        from app.api import chat

        src = inspect.getsource(chat)
        assert "exc_info=True" in src, "完整异常必须进日志而非只丢给前端"
