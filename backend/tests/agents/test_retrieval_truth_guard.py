"""
============================================================
模块名: tests/agents/test_retrieval_truth_guard.py
作用: 检索「**命中**」与「**健康**」必须分开 —— 弱证据不许冒充答案
===============================================================

⭐⭐ 守的是 2026-11-23 浏览器级「180 秒无追问」的根因（实测, 非推理）:

  隔离浏览器环境里, 检索处于**半残**状态:
    · 向量路（唯一判断相关性的那路）故障 —— 隔离后端不挂模型目录
      ⇒ `failed_paths=['vector']`
    · 关键词路（BM25）活着 —— `documents.spec.ts` 的导入流水线会从
      **共享** Milvus 读回 125 条语料并重建索引
  ⇒ `grounded_retrieve` 只给出 `has_results=True`
  ⇒ 旧代码 `is_high_risk = not has_results` ⇒ 排障路径判定「KB 命中」
  ⇒ **不进诊断门** ⇒ 不挂起 ⇒ **没有追问** ⇒ 前端只能空等 180 秒。

  ⚠️ 病根不在"隔离环境没有语料", 而在**产品把半残当健康**:
    AGENTS.md 约定 #14.1.1 —— 「缺省没做某件事, 与做了但结果为空,
    在返回值上无法区分」。这条守卫钉的就是那个"区分"。

断言纪律:
  1. 断言落在**效果**（用户能不能拿到追问 / 答案有没有标注降级），
     不是"调用了某个函数"。
  2. ⚠️ **反向断言同样重要**: 证据健康时**不许**加降级说明、不许改分支 ——
     否则就是在所有答案上撒怀疑，等于把真降级也淹没了。
  3. 判据与文案必须**只有一份**（app/agents/retrieval_truth.py）——
     抄第二份就会漂，且漂了没有任何报错。
"""

from __future__ import annotations

import inspect
from unittest.mock import patch

import pytest
from app.agents.retrieval_truth import (
    EVIDENCE_HEALTHY,
    EVIDENCE_NONE,
    EVIDENCE_UNRELIABLE,
    append_unreliable_notice,
    classify_retrieval_evidence,
    evidence_can_answer_directly,
    retrieval_unreliable_notice,
)


@pytest.fixture(autouse=True)
def _no_extension_sources():
    """⭐ 本文件**不需要**真扩展源（MCP）——

    导入 app.graph.supervisor 会拉起 6 个 MCP stdio 子进程（每个 ~1.7s），
    而本组用例只关心"检索证据 → 诊断门"的判定 ⇒ 按 tests/_hermetic.py 的
    约定在**模块级**关掉扩展源。
    ⚠️ 不加这道闸门，tests/conftest.py 的 mcp_guard 会直接判本文件红
    （"起了 6 个 MCP 子进程但没有豁免"）。
    """
    from tests._hermetic import no_extensions

    with no_extensions():
        yield


from langchain_core.messages import AIMessage, HumanMessage

# ============================================================
# 夹具: 两种检索返回值
# ============================================================


def _healthy() -> dict:
    """检索健康 + 有命中（语义路活着, 命中来自语义路）。"""
    return {
        "merged": [{"source": "vector", "content": "服务启动失败的处置手册"}],
        "has_results": True,
        "is_high_risk": False,
        "context_text": "[1] (vector) 服务启动失败的处置手册",
        "vector_results": [{"content": "服务启动失败的处置手册"}],
        "bm25_results": [],
        "graph_results": [],
        "failed_paths": [],
        "reranked": False,
    }


def _unreliable() -> dict:
    """⭐ 检索**半残**: 语义路故障, 只剩 BM25 词面命中。"""
    return {
        "merged": [{"source": "bm25", "content": "工单分类: 故障类(系统报错/服务异常)"}],
        "has_results": True,
        "is_high_risk": False,
        "context_text": "[1] (bm25) 工单分类: 故障类(系统报错/服务异常)",
        "vector_results": [],
        "bm25_results": [{"content": "工单分类: 故障类(系统报错/服务异常)"}],
        "graph_results": [],
        "failed_paths": ["vector"],
        "reranked": False,
    }


def _empty() -> dict:
    """检索无命中（无证据）。"""
    return {
        "merged": [],
        "has_results": False,
        "is_high_risk": True,
        "context_text": "",
        "vector_results": [],
        "bm25_results": [],
        "graph_results": [],
        "failed_paths": ["vector"],
        "reranked": False,
    }


# ============================================================
# 判据本身
# ============================================================


class TestClassifyRetrievalEvidence:
    def test_no_evidence(self):
        assert classify_retrieval_evidence(_empty()) == EVIDENCE_NONE
        assert evidence_can_answer_directly(_empty()) is False

    def test_healthy_when_nothing_failed(self):
        assert classify_retrieval_evidence(_healthy()) == EVIDENCE_HEALTHY
        assert evidence_can_answer_directly(_healthy()) is True

    def test_keyword_only_hit_with_vector_down_is_unreliable(self):
        """⭐⭐ 本批的核心判据: 语义路故障 + 只剩词面命中 ⇒ 证据不可信。"""
        assert classify_retrieval_evidence(_unreliable()) == EVIDENCE_UNRELIABLE
        assert evidence_can_answer_directly(_unreliable()) is False

    def test_graph_hit_is_not_downgraded_to_unreliable(self):
        """⚠️ 图谱路的命中是实体邻居（结构相关），不该被降级成"不可信"。"""
        payload = dict(_unreliable())
        payload["merged"] = [{"source": "graph", "content": "邻居节点"}]
        assert classify_retrieval_evidence(payload) == EVIDENCE_HEALTHY

    def test_bm25_only_hit_while_vector_alive_is_healthy(self):
        """⚠️ 语义路活着却只有关键词命中 = **设计如此**（错误码/工单号全靠它），
        不是降级 —— 否则会把 BM25 这条腿误伤成"不可信"。"""
        payload = dict(_healthy())
        payload["merged"] = [{"source": "bm25", "content": "ERR-SYS5001 处理办法"}]
        payload["failed_paths"] = []
        assert classify_retrieval_evidence(payload) == EVIDENCE_HEALTHY

    def test_missing_failed_paths_key_means_healthy(self):
        """failed_paths 缺失（老替身/老数据）⇒ 按"没降级"处理，不崩。"""
        payload = dict(_healthy())
        payload.pop("failed_paths")
        assert classify_retrieval_evidence(payload) == EVIDENCE_HEALTHY

    def test_none_retrieval_is_no_evidence(self):
        assert classify_retrieval_evidence(None) == EVIDENCE_NONE


class TestUnreliableNotice:
    def test_notice_is_empty_without_degradation(self):
        assert retrieval_unreliable_notice(None) == ""
        assert retrieval_unreliable_notice([]) == ""

    def test_notice_says_the_evidence_is_weak(self):
        notice = retrieval_unreliable_notice(["vector"])
        assert notice, "弱证据必须给出一句说明"
        assert "语义检索不可用" in notice, f"说明没有点明检索能力受限: {notice!r}"

    def test_notice_does_not_trigger_safety_transfer_keywords(self):
        """⭐⭐ 降级说明是"如实告知检索状态"，**不是**"回答不上来" ——
        不许含 safety 的转人工关键词，否则会把对话悄悄推向转人工
        （app/agents/safety.py::TRANSFER_KEYWORDS）。"""
        from app.agents.safety import TRANSFER_KEYWORDS

        notice = retrieval_unreliable_notice(["vector"])
        hit = [kw for kw in TRANSFER_KEYWORDS if kw in notice]
        assert not hit, f"降级说明含转人工关键词 {hit} ⇒ 会误触发转人工: {notice!r}"

    def test_append_helper_only_appends_when_unreliable(self):
        text = "根据知识库: 请重启服务"
        assert append_unreliable_notice(text, _healthy()) == text
        assert append_unreliable_notice(text, _empty()) == text
        out = append_unreliable_notice(text, _unreliable())
        assert out.startswith(text)
        assert "语义检索不可用" in out


# ============================================================
# 接线 · troubleshoot（排障路径必须去取证，而不是拿弱证据直答）
# ============================================================


class TestTroubleshootWiring:
    def _run(self, retrieval: dict, diag_result: tuple[str, bool]) -> dict:
        from app.agents.troubleshoot import TroubleshootingAgent

        agent = TroubleshootingAgent()
        state = {
            "messages": [HumanMessage(content="服务启动报错 500，帮我排查")],
            "intent": "troubleshoot",
        }
        with patch("app.agents.troubleshoot.grounded_retrieve", return_value=retrieval):
            with patch.object(agent, "_diagnose_with_agent", return_value=diag_result):
                with patch("app.agents.troubleshoot.get_llm") as mock_llm:
                    mock_llm.return_value.invoke.return_value = AIMessage(content="直答内容")
                    with patch("app.agents.troubleshoot.chat_invoke") as mock_invoke:
                        mock_invoke.return_value = AIMessage(content="直答内容")
                        return agent(state)

    def test_unreliable_evidence_does_not_answer_directly(self):
        """⭐⭐ 弱证据命中 ⇒ **不许**直答（那正是"180 秒无追问"的成因）。"""
        out = self._run(_unreliable(), ("## 需要补充信息\n请补充日志", True))
        assert "diagnostic_pending" in out, (
            "弱证据命中时必须挂起取证（diagnostic_pending），而不是直接作答"
        )
        assert "直答内容" not in str(out.get("agent_outputs", {}))

    def test_unreliable_evidence_suspends_the_graph(self):
        """⭐ 追问文案要能上屏 —— 挂起态必须带 question。"""
        out = self._run(_unreliable(), ("## 需要补充信息\n请补充日志", True))
        question = out["diagnostic_pending"]["question"]
        assert question.strip(), "挂起态的追问文案不能为空"

    def test_followup_question_carries_the_degradation_truth(self):
        """⭐⭐ 说真话: 用户看到的追问里必须写明"这是降级档的证据"。"""
        out = self._run(_unreliable(), ("## 需要补充信息\n请补充日志", True))
        question = out["diagnostic_pending"]["question"]
        assert "语义检索不可用" in question, (
            f"追问里没有说明检索能力受限 ⇒ 用户以为这是正常结论: {question!r}"
        )

    def test_healthy_evidence_still_answers_directly(self):
        """⚠️ 反向断言: 检索健康时**不许**改分支（否则是把所有问题都变成追问）。"""
        out = self._run(_healthy(), ("## 需要补充信息\n请补充日志", True))
        assert "diagnostic_pending" not in out
        assert "直答内容" in out["agent_outputs"]["troubleshoot"]

    def test_healthy_answer_has_no_degradation_notice(self):
        out = self._run(_healthy(), ("## 需要补充信息\n请补充日志", True))
        assert "语义检索不可用" not in out["agent_outputs"]["troubleshoot"]

    def test_no_evidence_still_goes_to_diagnosis(self):
        """老行为不许丢: 没有证据 ⇒ 诊断取证。"""
        out = self._run(_empty(), ("## 需要补充信息\n请补充日志", True))
        assert "diagnostic_pending" in out


# ============================================================
# 接线 · 诊断 Agent 的 KB 快通道（弱证据不许被当成"知识库已匹配"）
# ============================================================


class TestDiagnosticKbFastPath:
    def test_kb_search_marks_unreliable_hits(self):
        from app.agents import diagnostic_tools

        with patch("app.retrieval.graph_rag.hybrid_retrieve", return_value=_unreliable()):
            text = diagnostic_tools._kb_search("服务启动报错 500", None)
        assert "[KB_UNRELIABLE]" in text, (
            f"弱证据命中没有标记 ⇒ 上层会把它当历史方案直接结案: {text!r}"
        )

    def test_unreliable_kb_hit_does_not_take_the_fast_path(self):
        """⭐⭐ 图挂不起来的第二半原因: KB 快通道把弱证据当结论 ⇒ waiting_for_user 恒 False。"""
        from app.agents.diagnostic import DiagnosticAgent

        with patch("app.retrieval.graph_rag.hybrid_retrieve", return_value=_unreliable()):
            agent = DiagnosticAgent()
            with patch.object(
                agent, "_diagnose_loop", return_value="## 需要补充信息\n[WAITING_FOR_USER_INPUT]"
            ) as loop:
                out = agent.run("服务启动报错 500")
        loop.assert_called_once()
        assert "知识库匹配" not in out

    def test_healthy_kb_hit_keeps_the_fast_path(self):
        """⚠️ 反向断言: 检索健康时 KB 快通道**必须**照旧（省一次 LLM 往返）。"""
        from app.agents.diagnostic import DiagnosticAgent

        with patch("app.retrieval.graph_rag.hybrid_retrieve", return_value=_healthy()):
            agent = DiagnosticAgent()
            with patch.object(agent, "_diagnose_loop", return_value="SHOULD-NOT-BE-USED") as loop:
                out = agent.run("服务启动报错 500")
        loop.assert_not_called()
        assert "知识库匹配" in out


# ============================================================
# 接线 · 知识/业务/工单（仍然作答，但必须标注依据有多弱）
# ============================================================


class TestAnswerAgentsCarryTheNotice:
    """⭐ 降级档下产品**必须仍然给得出回答**
    （frontend/e2e/chatDegraded.spec.ts 明确钉了这条）⇒ 本组只钉"标注"，
    不许改成"不回答"。"""

    @pytest.mark.parametrize(
        "module_name,node,output_key",
        [
            ("app.agents.knowledge", "knowledge_agent", "knowledge"),
            ("app.agents.business", "business_agent", "business"),
            ("app.agents.claim", "claim_agent", "claim"),
        ],
    )
    def test_answer_carries_notice_when_unreliable(self, module_name, node, output_key):
        mod = __import__(module_name, fromlist=["x"])
        agent_cls = next(
            v
            for k, v in vars(mod).items()
            if inspect.isclass(v)
            and k.endswith("Agent")
            and hasattr(v, "output_key")
            and v.output_key == output_key
        )
        agent = agent_cls()
        state = {"messages": [HumanMessage(content="报销流程怎么走")], "intent": output_key}
        with patch(f"{module_name}.grounded_retrieve", return_value=_unreliable()):
            with patch(f"{module_name}.get_llm") as mock_llm:
                mock_llm.return_value.invoke.return_value = AIMessage(content="报销流程正文")
                with patch(
                    f"{module_name}.chat_invoke", return_value=AIMessage(content="报销流程正文")
                ):
                    out = agent(state)
        text = out["agent_outputs"][output_key]
        assert "报销流程正文" in text, "降级档下仍然必须给得出回答"
        assert "语义检索不可用" in text, (
            f"弱证据作答没有标注 ⇒ 用户把词面命中当成语义检索的结论: {text!r}"
        )

    @pytest.mark.parametrize(
        "module_name,output_key",
        [
            ("app.agents.knowledge", "knowledge"),
            ("app.agents.business", "business"),
            ("app.agents.claim", "claim"),
        ],
    )
    def test_clean_answer_has_no_notice(self, module_name, output_key):
        mod = __import__(module_name, fromlist=["x"])
        agent_cls = next(
            v
            for k, v in vars(mod).items()
            if inspect.isclass(v)
            and k.endswith("Agent")
            and hasattr(v, "output_key")
            and v.output_key == output_key
        )
        agent = agent_cls()
        state = {"messages": [HumanMessage(content="报销流程怎么走")], "intent": output_key}
        with patch(f"{module_name}.grounded_retrieve", return_value=_healthy()):
            with patch(f"{module_name}.get_llm") as mock_llm:
                mock_llm.return_value.invoke.return_value = AIMessage(content="报销流程正文")
                with patch(
                    f"{module_name}.chat_invoke", return_value=AIMessage(content="报销流程正文")
                ):
                    out = agent(state)
        assert out["agent_outputs"][output_key] == "报销流程正文"


# ============================================================
# 图级: 追问必须真的能走到"诊断门"并带出 payload
# ============================================================


class TestDiagnosticGateReceivesTheFollowup:
    """⭐⭐ 这是浏览器级「追问上屏」断言的**进程内替身**:
    排障 agent 产出的 diagnostic_pending → 诊断门 → interrupt payload。
    不起服务、不连浏览器，就能证明"追问文案一路传到了前端订阅的那个事件"。"""

    def test_unreliable_evidence_reaches_the_gate_with_truthful_question(self):
        import langgraph.types as lg_types
        from app.agents.troubleshoot import TroubleshootingAgent
        from app.graph import supervisor as sup

        captured: list[dict] = []

        def _fake_interrupt(payload):
            captured.append(payload)
            return "用户补充: 日志里是 NullPointerException"

        agent = TroubleshootingAgent()
        state = {
            "messages": [HumanMessage(content="服务启动报错 500，帮我排查")],
            "intent": "troubleshoot",
        }
        with patch("app.agents.troubleshoot.grounded_retrieve", return_value=_unreliable()):
            with patch.object(
                agent,
                "_diagnose_with_agent",
                return_value=("## 需要补充信息\n请补充服务日志", True),
            ):
                out = agent(state)

        assert out.get("diagnostic_pending"), "弱证据命中必须产出挂起态"
        with patch.object(lg_types, "interrupt", _fake_interrupt):
            gate = sup.DiagnosticGateAgent()
            # 恢复轮用替身: 断言的是 interrupt payload, 恢复轮不该真去检索
            # （真检索会连 Milvus/Neo4j —— 那既慢又让本用例依赖外部环境）。
            with patch.dict(
                sup._AGENT_BY_NODE,
                {"troubleshooting": lambda _state: {"agent_outputs": {"troubleshoot": "续"}}},
            ):
                gate({**state, "diagnostic_pending": out["diagnostic_pending"]})

        assert captured, "诊断门没有下发 interrupt payload ⇒ 前端收不到追问"
        question = captured[0].get("question") or ""
        assert question.strip(), "interrupt payload 的追问文案不能为空"
        assert "语义检索不可用" in question, (
            f"追问文案没说明检索能力受限 ⇒ 用户以为这是正常结论: {question!r}"
        )


# ============================================================
# 单一真相源
# ============================================================


class TestSingleSource:
    def test_evidence_states_are_defined_only_once(self):
        """⚠️ 判据只有一份 —— 抄第二份就会漂，漂了没有任何报错。"""
        for name in (EVIDENCE_HEALTHY, EVIDENCE_NONE, EVIDENCE_UNRELIABLE):
            hits = []
            for target in (
                "app/agents/troubleshoot.py",
                "app/agents/diagnostic.py",
                "app/agents/diagnostic_tools.py",
                "app/agents/knowledge.py",
                "app/agents/business.py",
                "app/agents/claim.py",
            ):
                text = _read_app(target)
                # 只允许 import, 不允许字面量赋值/比较
                if f'= "{name}"' in text or f'== "{name}"' in text:
                    hits.append(target)
            assert not hits, f"证据状态字面量在 {hits} 里被抄了第二份"

    def test_answer_agents_import_the_shared_helper(self):
        """三个答题 agent 必须走同一个出口（不许各写一份判据）。"""
        for target in (
            "app/agents/knowledge.py",
            "app/agents/business.py",
            "app/agents/claim.py",
        ):
            text = _read_app(target)
            assert "append_unreliable_notice" in text, (
                f"{target} 没有用共享出口 append_unreliable_notice"
            )

    def test_troubleshoot_uses_the_shared_classifier(self):
        text = _read_app("app/agents/troubleshoot.py")
        assert "classify_retrieval_evidence" in text, (
            "troubleshoot.py 没有用共享判据 classify_retrieval_evidence"
        )


def _read_app(rel: str) -> str:
    from pathlib import Path

    import app as app_pkg

    root = Path(app_pkg.__file__).resolve().parents[1]
    return (root / rel).read_text(encoding="utf-8")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
