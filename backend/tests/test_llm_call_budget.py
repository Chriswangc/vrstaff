"""
================================================================
守卫: LLM 调用预算 —— 请求路径上不得有多余的模型调用
================================================================
目标（规约决策 5 / ADR-0005）：典型问答 2 次 LLM 调用
（一次工具循环的模型步 + 一次作答），**不多不少**。

⭐ 为什么先钉"调用点"而不是"调用次数"
------------------------------------
"典型问答调用几次"是**动态**性质，要驱动整条请求链、喂对每一种响应形状
（意图结构化输出 / 实体结构化输出 / 派单工具调用 / 业务作答 / 融合合并）——
替身一旦喂错形状，测到的就是"替身对不对"，不是"架构调用数"。

而**"请求路径上有几个模块会调模型"**是**结构**性质：它不依赖任何替身，
也不依赖模型行为。调用点多 ⇒ 调用次数必然多。

⭐ 切片 1.8-c：旧编排（`app/agents/`、`app/graph/`）整体删除 ⇒
  · 结构判据（A）从「xfail 等着转绿」变成「**恒绿**」：请求路径上
    只剩内核那三个调用点（模型步 / 图谱工具 / 历史压缩）。
  · 动态判据（C）**新增**：走 HTTP 接缝，剧本固定为「恰好一次检索」，
    断言总调用数 **2**（规约「LLM 调用预算」那条守卫的原文口径）。
================================================================
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent

#: ⭐ 请求路径（产品代码）—— 旧编排目录已删除，这里只剩内核与 API 层。
REQUEST_PATH_DIRS = ("app/agent/kernel", "app/api")

#: 会发起模型调用的函数名（工厂 + 封装器）
LLM_CALL_NAMES = frozenset({"get_llm", "chat_invoke", "chat_stream", "chat_astream"})

#: ⭐ 切片 1 之后，请求路径上允许调模型的模块**只有内核这三个**：
#:   app/agent/kernel/graph.py      —— agent 内核的模型步（工具循环）
#:   app/agent/kernel/graph_tool.py —— graph_query 工具内部的一次判定模型调用
#:   app/agent/kernel/history.py    —— 历史压缩的一次性摘要调用
#:
#: ⚠️ 这三个**不是**「典型问答的调用次数」：graph_tool 只在用图谱工具时
#:   触发、history 只在历史超预算时触发 ⇒ 典型问答仍然是 2 次（见 C）。
ALLOWED_MODULES_AFTER_SLICE1 = frozenset(
    {
        "app/agent/kernel/graph.py",
        "app/agent/kernel/graph_tool.py",
        "app/agent/kernel/history.py",
    }
)

#: 典型问答的 LLM 调用数（一次工具循环的模型步 + 一次作答）
TYPICAL_QA_LLM_CALLS = 2

#: ⭐ **不在请求路径上、但仍会调模型、且长期存在**的模块（台账）。
#:
#: `app/agent/tasks/harness_llm.py`（切片 3 的 harness）：初始化器 / 工作者 / 验收
#: 各调模型，但它跑在**任务**路径上（不是对话请求路径）⇒ 不影响
#: 「典型问答 2 次」这条预算 ⇒ 但**仍要登记**：没人偷偷加一个调模型的模块。
#:
#: ⚠️ 它与 `DEFERRED_MODULES` 的区别：那张表是「**将来要删**」的，
#:   这张表是「**长期存在**的」—— 两者的生命周期不同，混在一张表里
#:   会让"该删的没删"与"该留的没留"都看不出来。
OFF_REQUEST_PATH_MODULES: frozenset[str] = frozenset(
    {
        "app/agent/tasks/harness_llm.py",
    }
)

#: ⭐ **不在请求路径上、但仍会调模型、且已登记归属切片的**模块 → 归属切片。
#:
#: ⚠️ 2026-12-07 切片 3：`app/agent/tasks/trigger_inbox.py`（Trigger 收件箱的
#:   LLM 二筛）已随规约决策 39 **删除** ⇒ 这张表现在是**空的**
#:   （留着条目 = 让台账自己腐烂）。
DEFERRED_MODULES: dict[str, int] = {}


def _llm_calling_modules(dirs: tuple[str, ...] = REQUEST_PATH_DIRS) -> list[str]:
    """请求路径上会发起模型调用的模块（相对 backend 的 posix 路径）。"""
    modules: list[str] = []
    for rel_dir in dirs:
        base = BACKEND_ROOT / rel_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            rel_parts = path.relative_to(BACKEND_ROOT).parts
            if "learn" in rel_parts or "__pycache__" in rel_parts:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = None
                if isinstance(func, ast.Name):
                    name = func.id
                elif isinstance(func, ast.Attribute):
                    name = func.attr
                if name in LLM_CALL_NAMES:
                    modules.append(path.relative_to(BACKEND_ROOT).as_posix())
                    break
    return sorted(set(modules))


# ============================================================
# A. 请求路径上只剩内核那几个调用点
# ============================================================


def test_request_path_only_has_kernel_llm_call_sites() -> None:
    """请求路径上会调模型的模块，只允许是内核那几个。"""
    modules = _llm_calling_modules()
    extra = sorted(set(modules) - ALLOWED_MODULES_AFTER_SLICE1)
    assert not extra, (
        f"请求路径上还有 {len(extra)} 个模块会调模型: {extra} —— "
        "意图识别 / 实体抽取 / 派单 / 答案融合 都是编排层的多余调用，"
        "它们是本轮要消灭的东西"
    )


# ============================================================
# B. 台账：全产品里调模型的模块都在名册里（没人偷偷加）
# ============================================================


def test_llm_calling_modules_have_an_owner() -> None:
    """⭐ 全产品里会调模型的模块，必须在内核（名册）里或在延期台账里。

    这条要求"没人偷偷加了一个调模型的模块"：新加一个会调模型的模块
    = 多一次模型调用 ⇒ 先在规约里说清楚它替掉了哪一次调用。

    ⭐ 两张表的分工：
      · `ALLOWED_MODULES_AFTER_SLICE1` = **请求路径上的内核名册**
        （典型问答走的就是它们）；
      · `OFF_REQUEST_PATH_MODULES` = **不在请求路径上**、但仍调模型、
        且**长期存在**的模块（当前只有切片 3 的 harness）；
      · `DEFERRED_MODULES` = 不在请求路径上、且**已登记归属切片**
        （⇒ 切片 3 删掉 Trigger 二筛后已清空）。
    """
    modules = _llm_calling_modules(("app/agent/kernel", "app/api", "app/agent/tasks", "app/agent/actions"))
    unregistered = [
        m
        for m in modules
        if m not in ALLOWED_MODULES_AFTER_SLICE1
        and m not in DEFERRED_MODULES
        and m not in OFF_REQUEST_PATH_MODULES
    ]
    assert not unregistered, (
        f"这些模块会调模型但不在内核名册里: {unregistered} —— "
        "新加一个会调模型的模块 = 多一次模型调用，"
        "请先在规约里说清楚它替掉了哪一次调用，再改内核名册"
    )

    stale = [m for m in ALLOWED_MODULES_AFTER_SLICE1 if m not in modules]
    assert not stale, (
        f"内核名册里这些模块已经不再调模型了（可能已删）: {stale} —— "
        "请从 ALLOWED_MODULES_AFTER_SLICE1 里摘掉，别让名册自己腐烂"
    )

    stale_deferred = [m for m in DEFERRED_MODULES if m not in modules]
    assert not stale_deferred, (
        f"延期台账里这些模块已经不再调模型了（可能已删）: {stale_deferred} —— "
        "请从 DEFERRED_MODULES 里摘掉，别让台账自己腐烂"
    )

    stale_off_path = [m for m in OFF_REQUEST_PATH_MODULES if m not in modules]
    assert not stale_off_path, (
        f"非请求路径台账里这些模块已经不再调模型了（可能已删）: {stale_off_path} —— "
        "请从 OFF_REQUEST_PATH_MODULES 里摘掉，别让台账自己腐烂"
    )


# ============================================================
# C. 动态判据：HTTP 接缝 · 恰好一次检索 ⇒ 总调用数 = 2
# ============================================================


class _FakeLLM:
    """按剧本返回的假模型（记录调用次数）。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.bound_tools: list = []
        self.payloads: list = []

    def bind_tools(self, tools):
        self.bound_tools = list(tools)
        return self

    def invoke(self, messages):
        self.calls += 1
        self.payloads.append(list(messages))
        if not self.responses:
            raise AssertionError(f"假 LLM 的剧本用完了（第 {self.calls} 次调用）")
        return self.responses.pop(0)


def _patch_llm(monkeypatch, fake):
    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: fake)


def _patch_retrieval(monkeypatch):
    """把检索换成确定性的假结果（不碰 Milvus）。"""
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
            total_candidates=1,
        )

    monkeypatch.setattr(knowledge, "search_documents", _fake_search)


def test_typical_qa_costs_exactly_two_llm_calls(monkeypatch, tmp_db_path):
    """⭐ 剧本固定为「恰好一次检索」⇒ 典型问答的总 LLM 调用数 **2**。

    接缝 = **HTTP**（规约「LLM 调用预算」那条守卫的接缝）：
    走真实的 `/api/chat` 端点 ⇒ API 层若偷偷多调一次模型，这条会红。
    """
    from app.modules.chat import router as chat_api
    from app.api.deps import get_current_user
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from langchain_core.messages import AIMessage

    _patch_retrieval(monkeypatch)

    first = AIMessage(
        content="",
        id="m1",
        tool_calls=[
            {
                "name": "knowledge_search",
                "args": {"query": "支付网关有哪些核心功能？"},
                "id": "call-1",
                "type": "tool_call",
            }
        ],
    )
    second = AIMessage(content="支付网关的核心功能包括下单、支付回调与对账。[1]", id="m2")
    fake = _FakeLLM([first, second])
    _patch_llm(monkeypatch, fake)

    # ⭐ 用**无 checkpointer** 的内核图（测试 seam）：不落 checkpoint 到生产路径。
    from app.agent.kernel.graph import build_kernel_graph

    async def _fake_graph():
        return build_kernel_graph()

    monkeypatch.setattr(chat_api, "_get_graph_for_stream", _fake_graph)

    app = FastAPI()
    app.include_router(chat_api.router)
    app.dependency_overrides[get_current_user] = lambda: _anon_user()
    client = TestClient(app)

    resp = client.post(
        "/api/chat",
        json={"message": "支付网关有哪些核心功能？", "conversation_id": "budget-1"},
    )
    assert resp.status_code == 200, resp.text

    assert fake.calls == TYPICAL_QA_LLM_CALLS, (
        f"典型问答应当是 {TYPICAL_QA_LLM_CALLS} 次模型调用，实际 {fake.calls} 次 —— "
        "多出来的那次是编排层的残留（意图/实体/派单/融合），"
        "少一次则说明工具步没有回灌给模型"
    )


def _anon_user():
    from app.api.deps import UserContext

    return UserContext(id="u-budget", username="u-budget", permissions=set())


def test_scanner_actually_finds_call_sites() -> None:
    """⭐ 自证：扫描口径没坏。"""
    modules = _llm_calling_modules()
    assert modules, (
        "一个 LLM 调用点都扫不到 —— 扫描口径坏了，这条守卫会永远绿"
    )
