"""
================================================================
守卫: 内核的**降级侧车**必须被真的写出来（切片 1.8-c 补）
================================================================
背景:
    旧编排里降级由 `app/graph/state.py::append_degradation` 记录，
    可观测面板（trace → `degradation_entries`）读的就是它。
    旧编排删掉后，内核的 state 里 `degradations` 这个键**还在**（规约决策 77
    把它列为「沿用」），但**没有任何节点写它** ⇒
    检索路径挂掉时，答案正文会写「[降级] 检索路径不可用: …」，
    而**可观测面板上什么都看不到** ——
    「可计算」不等于「看得见」（2026-10-23 批次 7-I 的同款教训）。

为什么这条值得留:
    ① 检索降级是**真实**故障（向量库/BM25 不可用），不是理论情形；
    ② 没有它 ⇒ 面板上「这一轮没有任何降级」与「降级没被记下来」**长得一样**;
    ③ 「取不到」与「没有」必须可区分（项目测试纪律）—— 这条就是那个区分。

⚠️ 前端码表对齐：后端写的 `stage` 必须在 `frontend/src/degradations.ts`
   的 `DEGRADATION_STAGE_LABELS` 里 —— 否则前端显示原始码（不崩，但不好看）。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _api():
    from app.agent.kernel import graph

    return graph


class _FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.bound_tools: list = []

    def bind_tools(self, tools):
        self.bound_tools = list(tools)
        return self

    def invoke(self, messages):
        self.calls += 1
        if not self.responses:
            raise AssertionError(f"假 LLM 的剧本用完了（第 {self.calls} 次调用）")
        return self.responses.pop(0)


def _patch_llm(monkeypatch, fake):
    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: fake)


def _patch_retrieval(monkeypatch, failed_paths: list[str]):
    import app.agent.kernel.knowledge as knowledge

    def _fake_search(question, *, permitted_doc_ids, top_k=5, max_chars=500):
        return knowledge.SearchResult(
            entries=[
                knowledge.SearchEntry(
                    index=1,
                    source_id="pkg_it_support_doc_abcdef12_chunk_0",
                    title="支付网关",
                    content="支付网关的核心功能包括下单、支付回调与对账。",
                    doc_id="pkg_it_support_doc_abcdef12",
                )
            ],
            failed_paths=list(failed_paths),
            total_candidates=1,
        )

    monkeypatch.setattr(knowledge, "search_documents", _fake_search)


def _run_once(monkeypatch, failed_paths: list[str]) -> dict:
    """跑一轮「模型调一次检索工具 → 收尾作答」，返回内核最终状态。"""
    from langchain_core.messages import AIMessage

    g = _api()
    _patch_retrieval(monkeypatch, failed_paths)

    first = AIMessage(
        content="",
        id="m1",
        tool_calls=[{
            "name": "knowledge_search",
            "args": {"query": "支付网关"},
            "id": "call-1",
            "type": "tool_call",
        }],
    )
    second = AIMessage(content="支付网关的核心功能包括下单、支付回调与对账。[1]", id="m2")
    fake = _FakeLLM([first, second])
    _patch_llm(monkeypatch, fake)

    from app.agent.kernel.state import create_kernel_state

    import asyncio

    graph = g.build_kernel_graph()
    return asyncio.run(
        graph.ainvoke(create_kernel_state("支付网关", conversation_id="t-degr"))
    )


class TestDegradationSidecar:
    def test_degraded_retrieval_is_recorded_in_the_sidecar(self, monkeypatch):
        """⭐ 检索路径不可用 ⇒ `degradations` 侧车里必须有一条。"""
        out = _run_once(monkeypatch, ["vector"])

        degradations = out.get("degradations") or []
        assert degradations, (
            "检索降级了（failed_paths 非空）但 `degradations` 侧车是空的 —— "
            "降级只存在于答案正文里，可观测面板上什么都看不到"
        )
        stages = [d.get("stage") for d in degradations]
        assert "retrieval" in stages, f"降级记录的 stage 不对: {degradations}"
        reasons = " ".join(str(d.get("reason") or "") for d in degradations)
        assert "vector" in reasons, f"降级原因里没有失效的路径名: {reasons}"

    def test_healthy_retrieval_records_no_degradation(self, monkeypatch):
        """⭐ 没降级就不许造降级（凭空造一条比不造更坏：面板会骗人）。"""
        out = _run_once(monkeypatch, [])

        assert not (out.get("degradations") or []), (
            f"检索没降级，却写了降级记录: {out.get('degradations')}"
        )

    def test_degradation_stage_is_known_to_the_frontend_codebook(self):
        """⭐ 后端写的 stage 必须在前端码表里（否则显示原始码）。"""
        codebook = (REPO_ROOT / "frontend" / "src" / "degradations.ts").read_text(encoding="utf-8")
        assert "retrieval" in codebook, (
            "前端码表里没有 `retrieval` 这个 stage —— "
            "后端写了它，前端只能显示原始码"
        )
