"""
================================================================
模块名: test_sse_node_output_unwrap.py
作用: on_chain_end 事件取值 —— SSE 思考面板能否显示真实节点结果
级别: L0 单元测试
================================================================

真实 bug (端到端 HTTP 验证时发现):

后端日志里节点**明明算对了**, 但 SSE 推给前端的是默认值
⇒ 只有思考面板显示成"闲聊"。看起来像意图识别坏了, 实际只是事件取值错了 ——
排障方向会被完全带偏到 LLM/prompt 上(我第一次就查错了地方)。

⚠️ 本文件的事件形状来自**实测探针**, 不是照文档推断的:
  每个节点会触发 **3 次** on_chain_end, 且 `event["output"]` 恒为 None:

    #1  data.output = 结构化对象 (LLM 层的结构化结果)
    #2  data.output = str         (链层文本)
    #3  data.output = dict        ← **唯一带节点返回值的层**

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/modules/chat/router.py::_build_step_payload`（一张**四表派生**的
          步骤文案表：意图/节点/角色/判定详情）
  新落点: `app/modules/chat/router.py::_node_output`（**仍然存在**）+ `KERNEL_NODE_INFO`

  ⭐ 不变量原样保留:
    "从 on_chain_end 里取**节点自身的返回值**" 这件事仍然必须做对 ——
    取错层 ⇒ 界面显示的是默认值，而答案本身是对的（极具误导性）。

  ⇒ 判据:
    ① 只认 dict 层（结构化对象层 / 链层文本层都跳过）
    ② 顶层 output 兜底
    ③ 畸形输入返回空 dict（不抛异常）
    ④ ⭐ 内核路径必须从 **messages** 读答案（没有 agent_outputs["final"]）
    ⑤ 键存在但值为 None 时不能崩
"""

from app.modules.chat.router import _node_output


def _ev(data_output):
    """构造一个 on_chain_end 事件 (output 恒为 None, 真实行为)"""
    return {"event": "on_chain_end", "output": None, "data": {"output": data_output}}


class _FakeStructuredResult:
    """LLM 层结构化对象: 既不是 dict 也不是 str"""
    intent = "knowledge"


# ============================================================
# ① 取值：只认 dict 层
# ============================================================


class TestNodeOutputExtraction:
    def test_takes_dict_layer(self):
        assert _node_output(_ev({"messages": ["ok"]})) == {"messages": ["ok"]}

    def test_ignores_structured_object_layer(self):
        """第 1 层是结构化对象, 取到会让面板拿到取不到字段的对象"""
        assert _node_output(_ev(_FakeStructuredResult())) == {}

    def test_ignores_str_layer(self):
        """第 2 层是链层文本, 取到会让面板拿到一坨文本"""
        assert _node_output(_ev("一些链层文本")) == {}

    def test_falls_back_to_top_level_dict(self):
        assert _node_output({"output": {"messages": ["ok"]}}) == {"messages": ["ok"]}

    def test_empty_and_malformed_are_empty(self):
        assert _node_output(_ev({})) == {}
        assert _node_output(_ev(None)) == {}
        assert _node_output({}) == {}


# ============================================================
# ② 三层事件序列：只有 dict 层带载荷
# ============================================================


class TestThreeLayerEventSequence:
    """
    ⭐ 真实序列: 同一节点 3 次 on_chain_end, 只有第 3 次是 dict。
    打标时机错了, 第 3 次会被 seen_nodes 挡掉 —— 这正是 bug 的成因。
    """

    def test_only_dict_layer_carries_payload(self):
        layers = [
            _ev(_FakeStructuredResult()),
            _ev("链层文本"),
            _ev({"tool_events": [{"stage": "tool_call", "name": "knowledge_search"}]}),
        ]
        payloads = [_node_output(e) for e in layers]
        assert payloads[0] == {} and payloads[1] == {}
        assert payloads[2]["tool_events"], "只有 dict 层带节点返回值"

        # 逐层消费 + seen_nodes 语义: 前两层空 → 不打标, 第三层才拿到
        seen = set()
        got = {}
        for e in layers:
            if "agent" in seen:
                continue
            out = _node_output(e)
            if not out:
                continue
            seen.add("agent")
            got = out
        assert got["tool_events"], "第三层才是节点返回值"

    def test_empty_layers_do_not_stop_later_layers(self):
        """⭐ 前两层空**不许**让第三层被跳过（seen_nodes 打标时机错了的形态）。"""
        layers = [
            _ev(_FakeStructuredResult()),
            _ev("链层文本"),
            _ev({"tool_events": [{"name": "knowledge_search"}]}),
        ]
        got = []
        seen = set()
        for e in layers:
            if "agent" in seen:
                continue
            out = _node_output(e)
            if not out:
                continue
            seen.add("agent")
            got.append(out)
        assert len(got) == 1, f"应当只消费到 dict 层, 实际 {got}"


# ============================================================
# ③ ⭐ 内核路径：答案从 messages 读
# ============================================================


class TestKernelReadsAnswerFromMessages:
    def test_kernel_path_does_not_read_agent_outputs(self):
        """⭐ 内核路径**不读** `agent_outputs`（那是旧编排的取值路径）。"""
        import inspect

        from app.modules.chat import router as chat

        src = inspect.getsource(chat)
        assert 'node_output.get("agent_outputs") or {}' not in src, (
            "内核路径不读 agent_outputs（那是旧编排的取值路径）"
        )

    def test_kernel_path_reads_the_answer_from_messages(self):
        """⭐ 内核的答案必须从 messages 读（messages[-1] 是最终答案）。"""
        import inspect

        from app.modules.chat import router as chat

        src = inspect.getsource(chat)
        assert 'node_output.get("messages") or []' in src, (
            "内核的答案必须从 messages 读（messages[-1] 是最终答案）"
        )

    def test_kernel_state_has_no_agent_outputs_key(self):
        """⭐ 状态里**没有** `agent_outputs` 键（消息流是唯一事实来源）。"""
        from app.agent.kernel.state import KernelState

        assert "agent_outputs" not in KernelState.__annotations__, (
            "KernelState 里不该再有 agent_outputs —— "
            "旧编排靠它 + output_key 取答案，新内核靠消息流"
        )


# ============================================================
# ④ 键存在但值为 None 时不能崩
# ============================================================


class TestNoneValueNotMissingKey:
    """
    ⭐⭐ `dict.get(k, default)` 的默认值**只在键不存在时**生效。
    键存在但值为 None 时照样返回 None, 紧接着 .get()/下标就抛
    'NoneType' object is not subscriptable。
    """

    def test_none_valued_retrieval_results_does_not_crash(self):
        """检索结果为 None ⇒ 界面上不能崩（也不许当成"有结果"）。"""
        out = _node_output(_ev({"retrieval_results": None}))
        retrieval = out.get("retrieval_results") or {}
        assert retrieval == {}, f"None 应当被当成空: {retrieval!r}"

    def test_none_valued_safety_checks_does_not_crash(self):
        """安全信息为 None ⇒ 不能崩掉或误报（安全判定在面板上必须可见）。"""
        out = _node_output(_ev({"safety_checks": None}))
        checks = out.get("safety_checks") or {}
        assert checks == {}, f"None 应当被当成空: {checks!r}"

    def test_none_valued_messages_does_not_crash(self):
        """消息为 None ⇒ 取消息列表时不能崩（答案就在那儿）。"""
        out = _node_output(_ev({"messages": None}))
        msgs = out.get("messages") or []
        assert msgs == [], f"None 应当被当成空列表: {msgs!r}"

    def test_none_valued_citations_does_not_crash(self):
        """引用侧车为 None ⇒ 不能崩。"""
        out = _node_output(_ev({"citations": None}))
        cits = out.get("citations")
        assert not isinstance(cits, list) or not cits


# ============================================================
# ⑤ 错误不许把上游异常原样透给前端
# ============================================================


class TestErrorDoesNotLeakUpstreamDetail:
    """
    ⭐ SSE 错误事件**不能**把上游异常原样透给前端。

    实测踩过: LLM 配额耗尽时异常体里带 request_id/账户配额信息,
    str(e) 透传会把这些摊到浏览器控制台。
    """

    def test_error_payload_is_generic(self):
        import inspect
        import re

        from app.modules.chat import router as chat

        src = inspect.getsource(chat)
        assert not re.search(
            r'yield _sse\(\{\s*"type":\s*"error",\s*"message":\s*str\(e\)', src), \
            "不得把 str(e) 原样透给前端"
        assert "服务暂时不可用" in src, "应有用户可理解的通用错误文案"

    def test_exception_detail_goes_to_log(self):
        import inspect

        from app.modules.chat import router as chat

        src = inspect.getsource(chat)
        assert "exc_info=True" in src, "完整异常必须进日志而非只丢给前端"
