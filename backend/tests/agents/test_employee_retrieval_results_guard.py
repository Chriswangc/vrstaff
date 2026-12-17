"""
================================================================
测试: 内核必须回传检索结果 —— 引用溯源不能失效（切片 1 改写）
================================================================
缺陷（2026-10-21 审计发现的那一族）:
    某个分支**调了**检索, 却把结果丢掉, 返回值里没有检索侧车。

后果是三重失效, 而且**症状与"检索全空"完全同形**:
  · 合规层拿不到证据上下文 ⇒ 引用侧车恒空 ⇒ 引用合规率恒 0
    （"没跑"与"跑出来是 0"在数据上不可区分）
  · SSE 的 sources 事件只从检索侧车取 ⇒ 用户看不到来源
  · 答案里不会出现 [n] 引用

⭐ 这条守卫的意义不是"多回一个字段", 而是**让"没跑"与"跑了是 0"可区分**:
   引用率指标恒为 0 时, 至少要能确定"是真的没有可引用的证据",
   而不是"这条路径根本没把证据传上来"。

切片 1 之后这条路径的**新家**:
  · 旧家: `app/agents/employees.py` 的员工节点（整层已删）
  · 新家: `app/agent/kernel/graph.py::tools_node` —— 检索结果由工具写进
    `ToolContext.last_search`，再由 tools 节点回填到 state 的
    `retrieval_results`（工具**不改 state**，节点统一翻译）。

本文件守的不变量:
  K1 tools 节点必须把检索结果回填到 state 的 `retrieval_results`
  K2 回填的形状是**条目列表**（`entries`），每条带编号/来源 id/标题/正文
     —— 引用编号必须能对上（决策 17：编号在融合之后分配）
  K3 合规层必须能从 state 里取到检索结果并抽出引用（`known=True`）
  K4 没有检索过就**不许**回填 ⇒ "没跑"与"跑了是 0"必须可区分
================================================================
"""

from __future__ import annotations

import asyncio

import pytest

from tests._hermetic import no_domain_servers


# ⭐ 测试期「没配扩展源」闸门 ——
#   本文件跑的是内核的 tools 节点（它会**构造工具**）⇒ 一旦测试环境里配了
#   扩展源，构造过程就会拉起 MCP stdio 子进程（每个一个）。
#   守卫 `tests/test_extension_gate_guard.py` 把本文件列在
#   「必须各自带局部闸门」的名单里（实测起过子进程的文件）⇒ 这里保留闸门。
#   ⚠️ 为什么闸门在**文件里**不在 conftest 里: conftest 的 `_reset_app_modules`
#   每个用例前后把 sys.modules 里的 app.* 整个清掉 ⇒ conftest 级 autouse
#   装在 app.* 上的补丁**活不过一个用例**（实测失效）。
@pytest.fixture(autouse=True)
def _no_extension_sources():
    """测试期默认「没配扩展源」⇒ 工具注册中心不起 MCP 子进程。"""
    with no_domain_servers():
        yield


def _api():
    """取**当前**的 kernel 符号（conftest 每个用例前后会重载 app.*）。"""
    from app.agent.kernel import graph, knowledge

    return graph, knowledge


def _run_tools(state: dict) -> dict:
    """`tools_node` 自 S4 起是 async（委派子智能体要 await）⇒ 这里把它跑完。"""
    graph, _ = _api()
    return asyncio.run(graph.tools_node(state))


def _patch_retrieval(monkeypatch):
    """把检索换成确定性的假结果（不碰 Milvus / BM25）。"""
    _, knowledge = _api()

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
            total_candidates=1,
        )

    monkeypatch.setattr(knowledge, "search_documents", _fake_search)


def _state_with_tool_call(name: str = "knowledge_search", args: dict | None = None):
    """构造一个"模型请求调用某个工具"的 state。"""
    from langchain_core.messages import AIMessage

    return {
        "messages": [
            AIMessage(
                content="",
                id="m1",
                tool_calls=[{
                    "name": name,
                    "args": args if args is not None else {"query": "支付网关"},
                    "id": "call-1",
                    "type": "tool_call",
                }],
            )
        ],
        "permitted_doc_ids": [],
        "transfer_count": 0,
        "tool_calls_count": 0,
        "safety_checks": {},
        "tool_events": [],
        "retrieval_results": {},
    }


# ============================================================
# K1 / K2 —— 回填
# ============================================================


class TestToolsNodeBackfillsRetrievalResults:
    def test_retrieval_results_are_written_back(self, monkeypatch):
        """K1: 工具节点必须把检索结果回填到 state。"""
        _patch_retrieval(monkeypatch)

        out = _run_tools(_state_with_tool_call())

        assert "retrieval_results" in out, (
            "tools 节点没有回填 retrieval_results —— "
            "引用溯源/来源面板在这一条路径上整体失效"
        )
        entries = (out["retrieval_results"] or {}).get("entries") or []
        assert entries, f"回填的检索结果里没有条目: {out['retrieval_results']!r}"

    def test_entries_carry_the_fields_citations_need(self, monkeypatch):
        """K2: 每条条目必须带编号 / 来源 id / 标题 / 正文。

        ⚠️ 少一个字段的后果: 引用侧车能对上编号, 却报不出"引用的是哪条资料"
           —— 用户看到 `[1]` 却点不出原文。
        """
        _patch_retrieval(monkeypatch)

        out = _run_tools(_state_with_tool_call())
        entries = (out["retrieval_results"] or {}).get("entries") or []

        for entry in entries:
            assert entry.get("index"), f"条目没有编号: {entry!r}"
            assert entry.get("id"), f"条目没有来源 id: {entry!r}"
            assert entry.get("title"), f"条目没有标题: {entry!r}"
            assert entry.get("content"), f"条目没有正文: {entry!r}"


# ============================================================
# K3 —— 合规层能从 state 取到证据
# ============================================================


class TestSafetySeesTheEvidence:
    def test_citations_resolve_against_retrieval_results(self, monkeypatch):
        """K3: 答案里的 [n] 必须能对上检索条目（known=True）。"""
        from langchain_core.messages import AIMessage

        graph, _ = _api()
        _patch_retrieval(monkeypatch)

        tools_out = _run_tools(_state_with_tool_call())
        retrieval = tools_out["retrieval_results"]

        state = {
            "messages": [AIMessage(content="支付网关支持下单与对账。[1]", id="m2")],
            "retrieval_results": retrieval,
            "safety_checks": {},
            "unresolved_count": 0,
        }
        out = graph.safety_node(state)

        citations = out.get("citations") or []
        assert citations, "合规层没有抽出任何引用 —— 引用侧车恒空"
        assert citations[0]["index"] == 1, f"引用编号不对: {citations!r}"
        assert citations[0]["known"] is True, (
            f"引用没能对上检索条目: {citations!r} —— 答案里的 [1] 指向空气"
        )
        assert citations[0]["source"], f"引用没有来源 id: {citations!r}"


# ============================================================
# K4 —— 没检索就不许回填
# ============================================================


class TestNoSearchMeansNoRetrievalResults:
    def test_state_stays_empty_when_no_search_happened(self, monkeypatch):
        """⭐ "没跑"与"跑了是 0"必须**可区分**。

        ⚠️ 如果这里回填了一个空结果, 指标上就分不出"没有可引用的证据"
           与"这条路根本没把证据传上来" ⇒ 引用合规率恒 0 时无从判断。
        """
        _patch_retrieval(monkeypatch)

        # transfer_to_human 不检索 ⇒ 不该产生任何检索侧车
        out = _run_tools(_state_with_tool_call("transfer_to_human", {"reason": "需要人工"}))

        assert not out.get("retrieval_results"), (
            f"没有检索却回填了检索结果: {out.get('retrieval_results')!r}"
        )
