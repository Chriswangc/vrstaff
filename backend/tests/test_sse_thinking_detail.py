"""
================================================================
模块名: test_sse_thinking_detail.py
作用: 思考过程可观测性 —— 判定详情下发给前端 + 动态单行不吞 step
级别: L0 单元测试
================================================================

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/modules/chat/router.py::_AGENT_LABELS` + `_build_step_payload`
          （一张**四表派生**的步骤文案表：意图 / 节点 / 角色 / 判定详情）
  新落点: `app/modules/chat/router.py::KERNEL_NODE_INFO`（内核三个节点的展示文案）
          + `_iter_graph_events`（事件流）

  ⭐ 规约决策 10：**意图与角色不再是概念** ⇒
     ① 不再有「识别意图 / 抽取实体 / 知识管家 / IT 工程师」这类**角色步骤**；
     ② 界面上只剩**工具时间线**（`step` 事件，规约决策 11 的载荷）；
     ③ 判定详情（意图概率分布 / 判定护栏 / 段落门控）随旧编排一起退役 ——
        判定层现在只在教学包里，生产路径上没有判定详情可下发。

  ⇒ 本文件守的**仍然成立**的不变量:
     · 内核的三个节点**都有**展示文案（缺一个 ⇒ 面板上出现空白条目）
     · on_chain_start 与 on_chain_end 必须用**两个独立集合**
       （曾经共用 seen_nodes ⇒ start 分支先把节点标记掉 ⇒
         随后的 end 分支发不出 step 事件 ⇒ 面板永远停在"正在思考"）
     · 不在 KERNEL_NODE_INFO 里的节点**不发** reasoning（避免噪音）
"""

from __future__ import annotations

import pytest

# ============================================================
# ① 内核节点的展示文案
# ============================================================


class TestKernelNodeInfo:
    def test_every_kernel_node_has_a_label_and_description(self):
        """⭐ 内核的每个节点都必须有展示文案。

        ⚠️ 缺 label ⇒ 界面上出现一个空白条目（用户看到一个没名字的步骤）。
        """
        from app.modules.chat.router import KERNEL_NODE_INFO

        assert KERNEL_NODE_INFO, "内核节点展示信息是空的"
        for node, info in KERNEL_NODE_INFO.items():
            assert info.get("label", "").strip(), f"节点 {node} 没有 label"
            assert info.get("desc", "").strip(), f"节点 {node} 没有 desc"

    def test_kernel_node_info_matches_the_graph_nodes(self):
        """⭐ 展示信息必须**覆盖图里的全部业务节点**（不多不少）。

        ⚠️ 少一个 ⇒ 该节点的步骤在界面上没有名字；
           多一个 ⇒ 界面上出现一个根本不存在的步骤。
        """
        from app.modules.chat.router import KERNEL_NODE_INFO
        from app.agent.kernel.graph import kernel_node_names

        graph_nodes = {
            n for n in kernel_node_names() if n not in ("__start__", "__end__")
        }
        assert set(KERNEL_NODE_INFO) == graph_nodes, (
            f"展示信息与图节点不一致: 只在展示表 {set(KERNEL_NODE_INFO) - graph_nodes}, "
            f"只在图里 {graph_nodes - set(KERNEL_NODE_INFO)}"
        )

    def test_node_info_is_domain_neutral(self):
        """⭐ 展示文案**不许**含领域/角色名（换垂类不该改产品代码）。"""
        from app.modules.chat.router import KERNEL_NODE_INFO

        forbidden = ("知识管家", "业务专家", "IT 工程师", "主管", "意图", "实体", "派单")
        for node, info in KERNEL_NODE_INFO.items():
            blob = f"{info.get('label', '')}{info.get('desc', '')}"
            hit = [w for w in forbidden if w in blob]
            assert not hit, f"节点 {node} 的展示文案含角色/意图字样 {hit}: {blob!r}"


# ============================================================
# ② ⭐ reasoning 不吞 step（两个独立集合）
# ============================================================


class TestReasoningDoesNotSwallowStep:
    """
    ⭐ on_chain_start 与 on_chain_end 必须用**两个独立集合**。

    曾经共用 seen_nodes, 结果 start 分支先把节点标记掉, 随后的 end 分支
    发不出 step 事件 —— 思考面板会永远停在"正在思考"而没有结果。
    下面用真图路径(events) 与回退路径(updates) 两条都验一遍。
    """

    @pytest.mark.asyncio
    async def test_compiled_graph_emits_both(self):
        from app.modules.chat import router as chat_mod
        from langgraph.graph.state import CompiledStateGraph

        class _FakeCompiled(CompiledStateGraph):
            def __init__(self):  # noqa: D107 - 测试替身, 绕过 compile
                pass

            async def astream_events(self, state, version=None, config=None):
                for ev in (
                    {"event": "on_chain_start", "name": "tools",
                     "metadata": {"langgraph_node": "tools"}},
                    {"event": "on_chain_end", "name": "tools",
                     "metadata": {"langgraph_node": "tools"},
                     "data": {"output": {
                         "tool_events": [
                             {"stage": "tool_call", "name": "knowledge_search",
                              "detail": "q=报销", "ms": 3},
                         ]
                     }}},
                ):
                    yield ev

        graph = _FakeCompiled()
        # 直接走 CompiledStateGraph 分支 (isinstance 判定)
        assert isinstance(graph, CompiledStateGraph)
        events = [e async for e in chat_mod._iter_graph_events(graph, {})]
        kinds = [k for k, _, _ in events]
        # ⭐ 内核路径还会多一条 "state"（节点返回值）⇒ 只断言**含**这两类，
        #   不锁死完整序列（锁死序列 ⇒ 以后加一类事件就得改测试，反而容易漏）
        assert "reasoning" in kinds and "step" in kinds, (
            f"必须有 reasoning 也有 step, 实际 {kinds}"
        )

    @pytest.mark.asyncio
    async def test_fallback_path_emits_both(self):
        from app.modules.chat import router as chat_mod

        class _FakeGraph:
            async def astream(self, state, stream_mode=None, **kw):
                yield {"tools": {"tool_events": [
                    {"stage": "tool_call", "name": "knowledge_search",
                     "detail": "q=报销", "ms": 3},
                ]}}

        events = [e async for e in chat_mod._iter_graph_events(_FakeGraph(), {})]
        kinds = [k for k, _, _ in events]
        assert "reasoning" in kinds and "step" in kinds, kinds

    @pytest.mark.asyncio
    async def test_unknown_node_no_reasoning(self):
        """不在 KERNEL_NODE_INFO 里的节点不发 reasoning (避免噪音)"""
        from app.modules.chat import router as chat_mod

        class _FakeGraph:
            async def astream(self, state, stream_mode=None, **kw):
                yield {"__internal__": {"x": 1}}

        events = [e async for e in chat_mod._iter_graph_events(_FakeGraph(), {})]
        assert "reasoning" not in [k for k, _, _ in events]


# ============================================================
# ③ step 载荷形状（规约决策 11）
# ============================================================


class TestStepPayloadShape:
    @pytest.mark.asyncio
    async def test_step_payload_has_the_four_agreed_fields(self):
        """⭐ 载荷形状就是规约决策 11 约定的四个字段。

        ⚠️ 载荷形状是**前端契约** —— 改字段名就是改前端接口。
        """
        from app.modules.chat import router as chat_mod

        class _FakeGraph:
            async def astream(self, state, stream_mode=None, **kw):
                yield {"tools": {"tool_events": [
                    {"stage": "tool_call", "name": "knowledge_search",
                     "detail": "q=报销", "ms": 12},
                ]}}

        events = [e async for e in chat_mod._iter_graph_events(_FakeGraph(), {})]
        steps = [(node, payload) for kind, node, payload in events if kind == "step"]
        assert steps, f"应当有 step 事件: {events}"
        node, payload = steps[0]
        assert node == "tools"
        assert payload == {
            "stage": "tool_call",
            "name": "knowledge_search",
            "detail": "q=报销",
            "ms": 12,
        }

    @pytest.mark.asyncio
    async def test_steps_are_incremental_not_repeated(self):
        """⭐ step 事件按**增量**发（不重发）—— 重发会让面板上出现重复条目。"""
        from app.modules.chat import router as chat_mod

        class _FakeGraph:
            async def astream(self, state, stream_mode=None, **kw):
                yield {"tools": {"tool_events": [
                    {"stage": "tool_call", "name": "knowledge_search", "ms": 1},
                    {"stage": "tool_result", "name": "knowledge_search", "ms": 2},
                ]}}

        events = [e async for e in chat_mod._iter_graph_events(_FakeGraph(), {})]
        steps = [payload for kind, _, payload in events if kind == "step"]
        assert len(steps) == 2, f"两条工具活动应当各发一次 step: {steps}"
