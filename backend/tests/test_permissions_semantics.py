"""
================================================================
test_permissions_semantics.py — permitted_doc_ids 的三态语义（内核版）
================================================================
缺陷 S2（历史）：业务 Agent 写的是 `state.get("permitted_doc_ids") or None`。
空列表 `[]` 是 falsy → 被 `or None` 改写成 `None` → 检索层收到 `None`
⇒ `permitted_set = None` ⇒ **完全不过滤**。

后果方向与直觉相反：零权限用户（最该被拦住的）反而拿到**全量语料**。
「权限过滤没生效」表现为答案质量变高，不会报错、不会告警。

三态语义（本文件即其可执行定义）
----------------------------------------------------------------
| 检索入参          | 含义                 | 期望行为 | 唯一合法来源                |
|------------------|----------------------|----------|-----------------------------|
| None（缺省）      | 无权限上下文的内部调用 | 不过滤   | 内部检索入口                 |
| []                | 用户对所有文档都无权   | 全过滤   | 对话链路（用户无权限时）    |
| [d1, d2]          | 白名单                | 只放行这些 | 对话链路（用户有权限时）   |

⚠️ 不存在 admin 旁路：管理员走的是"拿到包含全部 doc_id 的列表"这条 [..] 路径。

----------------------------------------------------------------
切片 1 迁移说明 (2026-12-06)
----------------------------------------------------------------
  旧架构：4 个业务 agent 各转发一次 `permitted_doc_ids`（靠
  `app/agents/retrieval_args.py` 收口），旧守卫守的是"转发点集合 == 内核"。

  新架构：检索只有**一个**入口 —— `app/agent/kernel/knowledge.py::search_documents`
  （决策 14「模型按需调用」），检索范围在**构造期闭包注入**
  （`app/agent/tools/builtin.py::ToolContext`），模型看不到也填不了它。

  ⇒ 三态语义的**承重墙没变，变的是它的落点**：
    · 旧落点：4 个 agent 的转发 + `app/agents/retrieval_args.py`
    · 新落点：`app/agent/kernel/knowledge.py`（语义）+ `app/agent/tools/builtin.py`（注入）
              + `app/agent/kernel/state.py`（state 恒为 list）+ `app/agent/kernel/graph.py`
              （构造 ToolContext）

  本文件把三态守在新落点上，断言强度与旧版**逐条对应**。
================================================================
"""

from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.packs.storage import (
    PACK_KNOWLEDGE_COLLECTION_BASE,
    USER_DOCUMENTS_COLLECTION_BASE,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND_ROOT / "app"


# ============================================================
# 检索层的三态（`app/agent/kernel/knowledge.py`）
# ============================================================


def _search_with_capture(permitted_doc_ids, *, rows: list[dict] | None = None):
    """跑一次 `search_documents`，返回 (向量库的检索调用参数, 检索结果)。

    ⚠️ 所有外部依赖都被替身掉：向量库 / BM25 / 重排 / 集合命名。
       断言的是**权限边界**，不需要真库。

    ⭐ 切片 5.5：向量端口换成 pgvector（行式返回 + (pack_id, collection) 定位），
       替身也必须是**新契约**的替身 —— 旧契约的替身会让这里的断言形同虚设。
    """
    from app.agent.kernel.knowledge import search_documents

    from tests._retrieval_doubles import FakeVectorStore

    store = FakeVectorStore(rows=rows or [])

    bm25 = MagicMock()
    bm25.search.return_value = []

    with (
        patch("app.packs.runtime.active_collection", lambda base: base),
        patch("app.knowledge.retrieval.vector_store.get_vector_store", return_value=store),
        patch("app.knowledge.retrieval.bm25.get_bm25", return_value=bm25),
        patch("app.knowledge.retrieval.reranker.rerank", side_effect=RuntimeError("no rerank")),
    ):
        result = search_documents(
            "ERP-5001",
            permitted_doc_ids=permitted_doc_ids,
            top_k=5,
        )

    calls = {
        c["collection"]: c.get("where") for c in store.calls
    }
    return calls, result


# ============================================================
# T1: 零权限用户必须传 []，绝不能变成 None
# ============================================================


def test_empty_permitted_list_searches_no_user_documents_at_all():
    """三态之 []：零权限用户连用户文档集合都不该查（更不该召回任何块）。

    内核在 permitted_set 为空时直接跳过用户文档一路，
    而不是查完再过滤 —— 空集查询既慢又可能命中缓存。
    """
    calls, result = _search_with_capture([])

    assert PACK_KNOWLEDGE_COLLECTION_BASE in calls, (
        "包自带知识应当照常检索（随包发布的公开资料，公开可读）"
    )
    assert USER_DOCUMENTS_COLLECTION_BASE not in calls, (
        "零权限用户仍然检索了用户文档集合 —— "
        "where 下推没生效，越权数据可能进入后续融合"
    )
    assert result.entries == [], "零权限用户召回了条目 —— 权限边界被穿透"


def test_none_permitted_list_searches_user_documents_unfiltered():
    """三态之 None：无权限上下文的内部调用，不过滤。"""
    calls, _result = _search_with_capture(None)

    assert USER_DOCUMENTS_COLLECTION_BASE in calls, (
        "None 态表示不启用过滤，用户文档应当照常检索"
    )
    assert calls[USER_DOCUMENTS_COLLECTION_BASE] is None, (
        f"None 态不应带 where 过滤，实际: {calls[USER_DOCUMENTS_COLLECTION_BASE]!r}"
    )


def test_whitelist_pushes_where_filter_into_user_documents_search():
    """三态之 [d1,d2]：where 下推到向量库（减少无权召回，不是事后过滤）。

    ⚠️ 断言必须按**集合**比较：permitted_set 是 set，顺序不保证稳定 ——
    顺序敏感断言会变成偶发红灯。
    """
    calls, _result = _search_with_capture(["d1", "d2"])

    where = calls[USER_DOCUMENTS_COLLECTION_BASE]
    assert where is not None, "白名单必须下推 where 过滤，不能查完再过滤"
    assert set(where.keys()) == {"doc_id"}
    assert set(where["doc_id"].keys()) == {"$in"}
    assert set(where["doc_id"]["$in"]) == {"d1", "d2"}


# ============================================================
# T2: 业务层二次校验（where 下推之外的第二道门）
# ============================================================


def _rows_for(doc_id: str) -> list[dict]:
    """一条**行式**结果（切片 5 的新契约：{"id","document","distance","metadata"}）。"""
    from tests._retrieval_doubles import make_row

    return [make_row(f"{doc_id}_chunk_0", document="正文", doc_id=doc_id)]


def test_unauthorised_chunk_is_dropped_even_if_the_store_returns_it():
    """
    ⭐ where 下推只是**优化**；真正的边界是业务层的二次校验。

    向量库若因为任何原因返回了越权条目（缓存 / 索引错位 / 旧 where 残留），
    业务层必须把它丢掉 —— 否则"下推生效"就只是"大多数时候生效"。
    """
    _calls, result = _search_with_capture(
        ["d1"], rows=_rows_for("d3")
    )
    assert result.entries == [], (
        "向量库返回了不在白名单里的 d3, 但它没被业务层丢掉 —— "
        "权限边界只挂在下推这一道门上"
    )


def test_authorised_chunk_is_kept():
    """白名单内的条目必须**留下** —— 防止"过滤过头"（把有权的也挡了）。"""
    _calls, result = _search_with_capture(
        ["d1"], rows=_rows_for("d1")
    )
    assert len(result.entries) == 1, "白名单内的条目被误删 —— 过滤过头"
    assert result.entries[0].doc_id == "d1"


def test_read_deep_cannot_bypass_the_retrieval_scope():
    """
    ⭐ `document_read`（读深）**不能**绕过检索范围。

    检索走的是"搜索 + 过滤"，读深走的是"按 doc_id 直取" ——
    如果读深不校验范围，模型只要拿到一个 doc_id 就能读任意文档，
    权限边界就成了"建议"。
    """
    from app.agent.kernel.knowledge import read_document_chunks

    from tests._retrieval_doubles import FakeVectorStore

    store = FakeVectorStore()
    with (
        patch("app.packs.runtime.active_collection", lambda base: base),
        patch("app.knowledge.retrieval.vector_store.get_vector_store", return_value=store),
    ):
        chunks = read_document_chunks("d1", permitted_doc_ids=[])

    assert chunks == [], "零权限用户读深拿到了内容 —— 读深绕过了检索范围"
    assert not store.get_by_ids_calls, (
        "零权限用户的读深请求打到了向量库 —— "
        "说明范围校验发生在取数**之后**"
    )


# ============================================================
# T3: 检索范围是**构造期闭包注入**（模型看不见也填不了）
# ============================================================


def _ctx(permitted_doc_ids):
    from app.agent.tools.builtin import ToolContext

    return ToolContext(
        pack=MagicMock(),
        permitted_doc_ids=permitted_doc_ids,
    )


def test_scope_is_not_a_model_fillable_argument():
    """
    ⭐ 安全参数**不出现在 args_schema** ⇒ 模型既看不到也填不了。

    安全性来自结构，不来自"记得别填"。
    """
    from app.agent.tools.builtin import build_builtin_tools

    tools = {t.name: t for t in build_builtin_tools(_ctx(["d1"]))}
    for name in ("knowledge_search", "document_read"):
        tool = tools[name]
        fields = set(getattr(tool.args_schema, "model_fields", {}) or {})
        assert fields, (
            f"{name} 的入参 schema 抽不出字段 —— 抽字段的方式变了, "
            "守卫必须跟着改, 不能静默通过"
        )
        assert "permitted_doc_ids" not in fields, (
            f"{name} 的入参里出现了 permitted_doc_ids —— "
            "模型能自己填检索范围 = 越权通道"
        )
        assert "permitted_doc_ids" not in (tool.description or ""), (
            f"{name} 的描述里泄露了 permitted_doc_ids"
        )


def test_tool_forwards_the_context_scope_unchanged():
    """⭐ 工具必须把**闭包里的**范围原样交给检索层（不多不少）。"""
    from app.agent.tools.builtin import ToolContext, _knowledge_search

    captured: dict = {}
    fake_result = MagicMock()
    fake_result.entries = []
    fake_result.failed_paths = []

    def _spy(question, *, permitted_doc_ids=None, **kwargs):
        captured["permitted_doc_ids"] = permitted_doc_ids
        return fake_result

    ctx = ToolContext(pack=MagicMock(), permitted_doc_ids=["d1", "d2"])
    with (
        patch("app.agent.kernel.knowledge.search_documents", _spy),
        patch("app.agent.kernel.knowledge.format_entries", lambda result: ""),
    ):
        _knowledge_search(ctx, "ERP-5001")

    assert captured["permitted_doc_ids"] == ("d1", "d2"), (
        f"工具转发的检索范围是 {captured['permitted_doc_ids']!r} —— "
        "必须是构造期快照的原值"
    )


# ============================================================
# T4: state / ToolContext 层不得把空权限改写成 None（fail-open）
# ============================================================


def test_kernel_state_always_holds_a_list():
    """⭐ `permitted_doc_ids` **永远是 list，不存在 None**（沿用旧纪律）。"""
    from app.agent.kernel.state import create_kernel_state

    empty = create_kernel_state("问题", permitted_doc_ids=None)
    assert empty["permitted_doc_ids"] == [], (
        "state 里 permitted_doc_ids 初始值不是 [] —— "
        "None 在检索层表示「不启用权限过滤」"
    )
    assert isinstance(empty["permitted_doc_ids"], list)

    allowed = create_kernel_state("问题", permitted_doc_ids=["d1"])
    assert allowed["permitted_doc_ids"] == ["d1"]


def test_tool_context_never_coerces_empty_scope_to_none():
    """
    ⭐⭐ 空权限必须**保持空** —— 绝不能变成 None（= 关闭权限过滤）。

    内核里 `None` 态**根本不该出现**：ToolContext 的默认值虽然是 None，
    但生产路径一定显式传 tuple ⇒ 不存在"忘了传 ⇒ 不过滤"的口子。
    """
    from app.agent.kernel.graph import _tool_context

    pack = MagicMock()
    pack.graph_enabled = False

    empty_ctx = _tool_context({"permitted_doc_ids": []}, pack)
    assert empty_ctx.permitted_doc_ids is not None, (
        "空权限被改写成了 None —— 零权限用户会拿到全量语料"
    )
    assert tuple(empty_ctx.permitted_doc_ids) == (), (
        f"空权限变成了 {empty_ctx.permitted_doc_ids!r}"
    )

    whitelist_ctx = _tool_context({"permitted_doc_ids": ["d1", "d2"]}, pack)
    assert tuple(whitelist_ctx.permitted_doc_ids) == ("d1", "d2"), (
        f"白名单被篡改了: {whitelist_ctx.permitted_doc_ids!r} —— "
        "放行范围只应来自 compute_permitted_doc_ids"
    )


# ============================================================
# T5: 检索范围只有一个转发点（防"第二个越权通道"）
# ============================================================

#: 会被认成"把权限范围交给检索"的被调名
_RETRIEVAL_CALLEES = {
    "search_documents",
    "read_document_chunks",
    "grounded_retrieve",
    "hybrid_retrieve",
}

#: 生产路径（内核 + API + 工具层）的扫描范围 —— 旧编排（app/agents、app/graph）已删除。
#: ⭐ S4：工具层迁到 `app/agent/tools/`（唯一转发点是 `app/agent/tools/builtin.py`）
#:   ⇒ 扫描根必须跟着架构走，否则"转发点集合"恒为空 ⇒ 守卫静默失效。
_LIVE_ROOTS = ("agent", "api")


def _callee(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


def test_retrieval_scope_has_exactly_one_forwarding_point():
    """
    ⭐ 内核 + API 里，把 `permitted_doc_ids` 交给检索的模块**必须恰好是**
    `app.agent.tools.builtin`（唯一有守卫的点）。

    · 多一个 ⇒ 新增了一条**绕过守卫**的越权通道
    · 少一个 ⇒ 范围没传下去，三态语义无处落地（检索恒不过滤）

    ⚠️ 旧判据扫的是 `app/agents/`（旧编排的转发点清单）—— 那些模块已随
      旧编排删除 ⇒ 旧判据会扫到**零个**模块 ⇒ "没有未登记的"恒成立
      ⇒ **守卫静默失效**。⇒ 判据必须跟着架构走。
    """
    forwarding: set[str] = set()
    for root in _LIVE_ROOTS:
        for path in sorted((APP_DIR / root).rglob("*.py")):
            raw = path.read_text(encoding="utf-8")
            if "permitted_doc_ids" not in raw:
                continue
            tree = ast.parse(raw)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if _callee(node) not in _RETRIEVAL_CALLEES:
                    continue
                arg_src = ast.get_source_segment(raw, node) or ""
                if "permitted_doc_ids" in arg_src:
                    mod = path.relative_to(APP_DIR).as_posix()[:-3].replace("/", ".")
                    forwarding.add(f"app.{mod}")
                    break

    expected = {"app.agent.tools.builtin"}
    assert forwarding == expected, (
        "把 permitted_doc_ids 交给检索的模块集合与预期不符:\n"
        f"  实际: {sorted(forwarding)}\n"
        f"  预期: {sorted(expected)}\n"
        "· 多出来的 = 绕过守卫的**新越权通道**(app/agent/tools/builtin.py 是唯一被盯住的点)\n"
        "· 少掉的 = 范围没传下去, 三态语义无处落地(检索恒不过滤)"
    )
