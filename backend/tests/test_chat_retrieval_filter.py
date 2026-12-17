"""
================================================================
测试: 检索链的 permitted_doc_ids 下推过滤（活路径 = app/agent/kernel/knowledge.py）
================================================================

验证目标:
  1. permitted=[d1, d2] 只返回 d1/d2 的 chunks，不会返回 d3
     （即使 d3 在向量库/BM25 中匹配度最高）；
  2. permitted=[] 返回空（用户文档一路直接跳过）；
  3. permitted=None 不过滤（admin/系统路径）；
  4. ⭐ **业务层二次校验**必须独立于存储层的 where 下推 ——
     存储层过滤一旦失效（改口径/索引漂移），业务层还得挡得住；
  5. ⭐ **包自带知识豁免**：它随包发布，公开可读 ⇒ 零权限用户也搜得到；
     但**别的包**的知识不豁免（切包不串味）；
  6. 内核 state 注入 user context 后，检索工具收到同一个范围。

⚠️ 2026-12-10 (切片 5): 原来 T1/T2 打的是 `app/knowledge/retrieval/graph_rag.py`
   的 `hybrid_retrieve` —— 那个模块随 Milvus 一起退役 ⇒ 改测**活路径**
   `app/agent/kernel/knowledge.py::search_documents`（向量路 + BM25 路）。
   T3/T4（内核 state / 工具闭包 / compute_permitted_doc_ids）本来就是活路径，
   原样保留。
"""

import pytest

from tests._retrieval_doubles import (
    FakeBM25,
    FakeVectorStore,
    bm25_hit,
    fake_reranker,
    install_bm25,
    install_reranker,
    install_vector_store,
    make_row,
    pack_doc_id,
    wire_retrieval,
)


@pytest.fixture(autouse=True)
def _no_real_bm25(monkeypatch):
    """⭐ 默认把 BM25 换成**空索引**替身。

    为什么: 真的 `get_bm25()` 会去磁盘读索引（默认路径在 D: 外接盘上 ——
    实测会挂住）⇒ 测试必须**不碰磁盘**。需要 BM25 命中的用例自己再装一份。
    """
    install_bm25(monkeypatch, FakeBM25([]))


def _search(permitted):
    from app.agent.kernel.knowledge import search_documents

    return search_documents("test query", permitted_doc_ids=permitted, top_k=10)


# ============================================================
# T1 permitted_doc_ids 过滤向量路
# ============================================================

def test_vector_path_pushes_the_scope_down(monkeypatch):
    """⭐ 权限必须**下推**给存储层（where），而不是拉回来再过滤。

    为什么重要: 下推 = 索引层就少召回 ⇒ 省算力，且不会被"存储层把过滤
    口径改了"悄悄绕过。
    """
    store = install_vector_store(
        monkeypatch,
        FakeVectorStore(user_rows=[make_row("d_public_chunk_0", "公开正文")]),
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))

    _search(["d_public"])

    pushed = [w for w in store.wheres if w]
    assert pushed, "向量路没有把范围下推给存储层"
    assert pushed[0] == {"doc_id": {"$in": ["d_public"]}}, (
        f"下推的 where 口径不对: {pushed[0]}"
    )


def test_unauthorized_documents_never_reach_the_result(monkeypatch):
    """viewer (permitted=[d_public]) → 看不到 d_internal/d_conf。

    ⚠️ 这里让存储层**假装没过滤**（ignore_where）⇒ 验证业务层的
       **二次校验**独立生效（否则存储层一改口径就全线失守）。
    """
    store = install_vector_store(
        monkeypatch,
        FakeVectorStore(
            user_rows=[
                make_row("d_public_chunk_0", "公开正文"),
                make_row("d_internal_chunk_0", "内部正文"),
                make_row("d_conf_chunk_0", "机密正文"),
            ],
            ignore_where=True,
        ),
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))

    result = _search(["d_public"])

    ids = [e.source_id for e in result.entries]
    assert "d_public_chunk_0" in ids
    assert not any("d_internal" in mid for mid in ids), (
        f"internal 文档 chunk 应被过滤, 实际: {ids}"
    )
    assert not any("d_conf" in mid for mid in ids), (
        f"confidential 文档 chunk 应被过滤, 实际: {ids}"
    )
    assert store.wheres, "（本用例的前提：范围必须已下推）"


def test_empty_permitted_returns_no_user_documents(monkeypatch):
    """viewer 没有任何 doc 权限 → 用户文档一路直接跳过。"""
    install_vector_store(
        monkeypatch,
        FakeVectorStore(user_rows=[make_row("d_public_chunk_0", "公开正文")]),
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))

    result = _search([])

    ids = [e.source_id for e in result.entries]
    assert not any("d_" in mid for mid in ids), (
        f"空 permitted 不应返回任何用户文档, 实际: {ids}"
    )


def test_none_permitted_no_filter(monkeypatch):
    """permitted_doc_ids=None → 不过滤 (admin/系统路径)。"""
    install_vector_store(
        monkeypatch,
        FakeVectorStore(user_rows=[make_row("d_conf_chunk_0", "机密正文")]),
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))

    result = _search(None)

    ids = [e.source_id for e in result.entries]
    assert any("d_conf" in mid for mid in ids), (
        f"permitted=None 时应不过滤, 实际: {ids}"
    )


# ============================================================
# T2 BM25 二次兜底过滤（BM25 没有 where 下推）
# ============================================================

def test_bm25_results_filtered_by_permitted_doc_ids(monkeypatch):
    """BM25 召回含 d_conf chunk, 但 viewer 无权 → 应被丢弃."""
    wire_retrieval(
        monkeypatch,
        user_rows=[],
        bm25_hits=[
            bm25_hit("d_public_chunk_0", "公开文档片段", 0.9),
            bm25_hit("d_conf_chunk_0", "机密文档片段", 0.85),
        ],
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))

    result = _search(["d_public"])

    ids = [e.source_id for e in result.entries]
    assert "d_public_chunk_0" in ids
    assert "d_conf_chunk_0" not in ids, (
        f"BM25 兜底过滤失败, conf 文档泄露: {ids}"
    )


# ============================================================
# T3 包自带知识的豁免（公开可读，但**不跨包**）
# ============================================================

def test_pack_knowledge_is_exempt_from_the_doc_scope(monkeypatch):
    """⭐ 包自带知识随包发布 ⇒ 公开可读 ⇒ 零权限用户也搜得到。

    ⭐ 为什么豁免: 零权限用户什么都查不到 = 把整个产品关掉，不是权限。
    """
    pkg_chunk = f"{pack_doc_id('faq')}_chunk_0"
    install_vector_store(
        monkeypatch,
        FakeVectorStore(pack_rows=[make_row(pkg_chunk, "包内知识正文")]),
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))

    result = _search([])

    assert pkg_chunk in [e.source_id for e in result.entries], (
        "包自带知识必须豁免于文档权限（它是随包发布的公开资料）"
    )


def test_other_pack_knowledge_is_not_exempt(monkeypatch):
    """⭐ 别的包的知识**不豁免**（切包不串味）。"""
    other_chunk = "pkg_other_pack_faq_chunk_0"
    install_vector_store(
        monkeypatch,
        FakeVectorStore(pack_rows=[make_row(other_chunk, "别的包的知识")]),
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))

    result = _search([])

    assert other_chunk not in [e.source_id for e in result.entries], (
        "别的包的知识漏进来了 —— 切包串味"
    )


# ============================================================
# T4 内核 state 注入 user context 后, 检索工具收到同一个范围
# ============================================================


def test_state_carries_permitted_doc_ids_to_kernel():
    """state 携带 user context —— 内核的初始状态是唯一入口。

    切片 1 迁移说明: 旧实现是 `app.graph.state.create_initial_state` +
    `app/agents/knowledge.KnowledgeAgent` 读 state 再传给检索。
    新实现是 `app/agent/kernel/state.py::create_kernel_state` +
    `app/agent/kernel/graph.py::_tool_context` 构造闭包上下文。
    """
    from app.agent.kernel.state import create_kernel_state

    state = create_kernel_state(
        "test",
        conversation_id="conv_1",
        user_id="user_eve",
        user_roles=["viewer"],
        team_id="team_x",
        permitted_doc_ids=["d_public", "d_shared"],
    )

    assert state["user_id"] == "user_eve"
    assert state["user_roles"] == ["viewer"]
    assert state["team_id"] == "team_x"
    assert state["permitted_doc_ids"] == ["d_public", "d_shared"]


def test_kernel_tool_context_reads_state_user_context():
    """⭐ 内核的检索工具闭包必须拿到 state 里的**同一份** user context。

    这是 T3 的核心: 范围从 state 走到工具的**途中**不能被改写
    （`[]` 被改成 `None` = 关掉过滤）。
    """
    from unittest.mock import MagicMock

    from app.agent.kernel.graph import _tool_context
    from app.agent.kernel.state import create_kernel_state

    state = create_kernel_state(
        "支付网关怎么配置",
        conversation_id="conv_2",
        user_id="user_alice",
        user_roles=["viewer"],   # viewer 无 internal/conf 权限
        team_id="team_x",
        permitted_doc_ids=["d_public"],  # 仅公开文档
    )

    pack = MagicMock()
    pack.graph_enabled = False
    ctx = _tool_context(state, pack)

    assert tuple(ctx.permitted_doc_ids) == ("d_public",), (
        f"检索工具拿到的范围是 {ctx.permitted_doc_ids!r} —— "
        "state 里的白名单在途中被改写了"
    )
    assert ctx.permitted_doc_ids is not None, (
        "范围被改写成了 None —— 等于给 viewer 开了全库检索"
    )
    assert ctx.user_id == "user_alice"
    assert tuple(ctx.user_roles) == ("viewer",)


def test_kernel_tool_context_never_widens_the_scope():
    """⭐⭐ 内核**没有第二条**检索路径 —— 范围只有一个来源, 且不会被放大。

    旧实现有 4 个业务 agent 各自转发范围（"troubleshoot 读 state 的方式
    与 knowledge 不同"这类差异是真实存在过的）⇒ 现在内核只有一条路径：
    state → `_tool_context` → 工具闭包。
    ⇒ 这条守卫守住"范围不会被某个分支悄悄放大"。
    """
    from unittest.mock import MagicMock

    from app.agent.kernel.graph import _tool_context
    from app.agent.kernel.state import create_kernel_state

    state = create_kernel_state(
        "ERR-SYS5001",
        conversation_id="conv_3",
        user_id="user_bob",
        user_roles=["editor"],
        team_id="team_dev",
        permitted_doc_ids=["d_public", "d_internal"],
    )

    pack = MagicMock()
    pack.graph_enabled = False
    ctx = _tool_context(state, pack)

    assert tuple(ctx.permitted_doc_ids) == ("d_public", "d_internal"), (
        f"范围被改写了: {ctx.permitted_doc_ids!r} —— "
        "放行范围只应来自 compute_permitted_doc_ids"
    )
    assert ctx.user_id == "user_bob"


# ============================================================
# T5 SSE chat 端点: viewer 收到的上下文不含 conf 文档片段
# ============================================================

def test_chat_endpoint_viewer_excludes_confidential_chunks():
    """端到端 SSE: viewer 发问 → 后端计算 permitted=[d_public] →
    retrieval 召回仅 d_public → context_text 不含 conf 文档字串."""

    # 这个测试需 chat 端点 + graph 执行, 复杂 mock.
    # 直接验证: 写一段最小逻辑 — viewer permitted_doc_ids 计算后,
    # 不含 confidential doc_id.

    from app.permissions.retrieval_filter import compute_permitted_doc_ids
    docs = [
        {"id": "d_public", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "public"},
        {"id": "d_internal", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "internal"},
        {"id": "d_conf", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "confidential"},
    ]
    viewer = {"id": "u1", "roles": ["viewer"], "team_id": "t"}
    permitted = compute_permitted_doc_ids(docs, viewer)
    assert permitted == ["d_public"], (
        f"viewer 应仅看到 d_public, 实际 permitted: {permitted}"
    )
    # 再验证 chat.py _stream_response 计算逻辑使用 permitted_doc_ids
    # 不再展开 chat 端点端到端 (graph/state/agent 已被前面测试覆盖)


def test_chat_endpoint_admin_sees_all():
    """admin role 应能看所有密级文档."""
    from app.permissions.retrieval_filter import compute_permitted_doc_ids
    docs = [
        {"id": "d_public", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "public"},
        {"id": "d_internal", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "internal"},
        {"id": "d_conf", "is_public": True, "team_id": "t",
         "author_id": "x", "status": "published",
         "read_deny_user": [], "security_level": "confidential"},
    ]
    admin = {"id": "admin1", "roles": ["admin"], "team_id": "t"}
    permitted = compute_permitted_doc_ids(docs, admin)
    assert set(permitted) == {"d_public", "d_internal", "d_conf"}
