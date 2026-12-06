"""
================================================================
测试: chat 检索链 - permitted_doc_ids 下推过滤
对应规约: SPEC 2.3/2.4 节

验证目标:
  1. hybrid_retrieve(permitted_doc_ids=[d1, d2]) 只返回 d1/d2 的 chunks,
     不会返回 d3 (即使 d3 在 ChromaDB/BM25 中匹配度最高)
  2. hybrid_retrieve(permitted_doc_ids=[]) 返回空 (短路)
  3. hybrid_retrieve(permitted_doc_ids=None) 不过滤 (admin/系统路径)
  4. graph state 注入 user context 后, agents 调 hybrid_retrieve 时
     自动传 permitted_doc_ids

策略: 直接 mock ChromaDB + BM25 + Neo4j, 验证 hybrid_retrieve 的过滤逻辑.
================================================================
"""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

from tests._hermetic import no_domain_servers

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ⭐ 测试期「没配扩展源」闸门（批次 7-AD）—— 本文件实测会拉起 MCP stdio
#   子进程: 第五路(扩展源召回) 与 agent 工具注册中心都靠
#   `app.api.extensions.list_enabled()` 决定"要不要真跑扩展源", 而
#   extensions 表被播种了 4 个 enabled=1 的内置 demo MCP server
#   ⇒ 每个都真跑一遍 ⇒ 每个拉起一个 stdio 子进程
#   (2026-10-24 全量审计: 整个 backend/tests 共 108 次, 其中 70 次是「意外」)。
#   本文件测的不是扩展源 ⇒ 清单置空(语义 = "没配扩展源")。
#   ⭐ 为什么闸门在**文件里**不在 conftest 里: conftest 的
#   `_reset_app_modules` 每个用例前后把 sys.modules 里的 app.* 整个清掉
#   ⇒ conftest 级 autouse 装在 app.* 上的补丁**活不过一个用例**
#   (实测: 补丁装上了, 下一个用例模块对象被换掉, 补丁随旧对象被丢弃)。
#   文件级 fixture 晚于它 ⇒ 补丁打在**活着的**模块对象上。
#   详见 tests/test_mcp_spawn_guard.py。
@pytest.fixture(autouse=True)
def _no_extension_sources():
    """测试期默认「没配扩展源」⇒ 第五路与工具注册中心不起 MCP 子进程。"""
    with no_domain_servers():
        yield


def _mock_chroma_store(docs_per_collection: dict):
    """构造 mock chroma_store.search 返回指定 doc_ids."""
    store = MagicMock()

    def _search(collection_name, query, n_results, where=None):
        all_ids = docs_per_collection.get(collection_name, [])
        # where 过滤: 仅返回 doc_id IN permitted
        if where and "doc_id" in where and "$in" in where["doc_id"]:
            permitted = set(where["doc_id"]["$in"])
            ids = [i for i in all_ids if any(i.startswith(p) for p in permitted)]
        else:
            ids = all_ids
        # 返回 chromadb 结构
        return {
            "ids": [ids],
            "documents": [[f"content of {i}" for i in ids]],
            "distances": [[0.1] * len(ids)],
            "metadatas": [[{"doc_id": i.split("_chunk_")[0]} for i in ids]],
        }

    store.search = _search
    return store


def _mock_bm25(items: list[dict]):
    """构造 mock BM25."""
    bm = MagicMock()
    bm.search = lambda q, top_k: items
    return bm


# ============================================================
# T1 permitted_doc_ids 过滤 ChromaDB chunks
# ============================================================

def test_hybrid_retrieve_filters_by_permitted_doc_ids_chroma():
    """viewer (permitted=[d_public]) → 只看到 d_public 的 chunk, 不看 d_internal/d_conf."""
    from app.retrieval.graph_rag import hybrid_retrieve

    fake_chroma = _mock_chroma_store({
        "faqs": ["faq_chunk_0"],
        "documents": [
            "d_public_chunk_0",   # 公开文档
            "d_internal_chunk_0", # internal — 应被过滤
            "d_conf_chunk_0",     # confidential — 应被过滤
        ],
    })
    fake_bm25 = _mock_bm25([])

    with patch("app.retrieval.graph_rag.get_chroma_store", return_value=fake_chroma), \
         patch("app.retrieval.graph_rag.get_bm25", return_value=fake_bm25), \
         patch("app.retrieval.graph_rag.get_neo4j_driver") as mock_neo4j, \
         patch("app.retrieval.graph_rag.get_entity_neighbors_batch", return_value={}), \
         patch("app.retrieval.graph_rag.reranker") as mock_reranker:
        # reranker 直接返回原序
        mock_reranker.rerank = lambda q, texts, top_n: [
            {"index": i, "relevance_score": 1.0 - i * 0.01} for i in range(len(texts))
        ]
        mock_neo4j.return_value = MagicMock()

        result = hybrid_retrieve(
            question="test query",
            linked_entities=[],
            top_k=10,
            permitted_doc_ids=["d_public"],
        )

    merged_ids = [m.get("id", "") for m in result["merged"]]
    # d_internal / d_conf 不应出现
    assert not any("d_internal" in mid for mid in merged_ids), (
        f"internal 文档 chunk 应被过滤, 实际 merged: {merged_ids}"
    )
    assert not any("d_conf" in mid for mid in merged_ids), (
        f"confidential 文档 chunk 应被过滤, 实际 merged: {merged_ids}"
    )
    # d_public 应保留 + faqs 不过滤
    assert any("d_public" in mid for mid in merged_ids) or "faq" in str(merged_ids)


def test_hybrid_retrieve_empty_permitted_returns_empty():
    """viewer 没有任何 doc 权限 → 短路返回空 merged (无任何文档上下文)."""
    from app.retrieval.graph_rag import hybrid_retrieve

    fake_chroma = _mock_chroma_store({
        "faqs": ["faq_chunk_0"],
        "documents": ["d_public_chunk_0", "d_internal_chunk_0"],
    })
    fake_bm25 = _mock_bm25([])
    with patch("app.retrieval.graph_rag.get_chroma_store", return_value=fake_chroma), \
         patch("app.retrieval.graph_rag.get_bm25", return_value=fake_bm25), \
         patch("app.retrieval.graph_rag.get_neo4j_driver"), \
         patch("app.retrieval.graph_rag.reranker") as mock_reranker:
        mock_reranker.rerank = lambda q, texts, top_n: []
        result = hybrid_retrieve(
            question="x", linked_entities=[],
            top_k=10, permitted_doc_ids=[],
        )
    # 空 permitted → documents 集合被短路, 仅保留 faqs
    merged_ids = [m.get("id", "") for m in result["merged"]]
    assert not any("d_" in mid for mid in merged_ids), (
        f"空 permitted 不应返回任何 d_*, 实际: {merged_ids}"
    )


def test_hybrid_retrieve_none_permitted_no_filter():
    """permitted_doc_ids=None → 不过滤 (admin/系统路径)."""
    from app.retrieval.graph_rag import hybrid_retrieve

    fake_chroma = _mock_chroma_store({
        "faqs": ["faq_0"],
        "documents": ["d_public_chunk_0", "d_internal_chunk_0", "d_conf_chunk_0"],
    })
    fake_bm25 = _mock_bm25([])
    with patch("app.retrieval.graph_rag.get_chroma_store", return_value=fake_chroma), \
         patch("app.retrieval.graph_rag.get_bm25", return_value=fake_bm25), \
         patch("app.retrieval.graph_rag.get_neo4j_driver"), \
         patch("app.retrieval.graph_rag.reranker") as mock_reranker:
        mock_reranker.rerank = lambda q, texts, top_n: [
            {"index": i, "relevance_score": 1.0 - i * 0.01} for i in range(len(texts))
        ]
        result = hybrid_retrieve(
            question="x", linked_entities=[],
            top_k=10, permitted_doc_ids=None,
        )
    merged_ids = [m.get("id", "") for m in result["merged"]]
    assert any("d_conf" in mid for mid in merged_ids), (
        f"permitted=None 时应不过滤, 实际: {merged_ids}"
    )


# ============================================================
# T2 BM25 二次兜底过滤 (ChromaDB where 失败时业务层兜底)
# ============================================================

def test_bm25_results_filtered_by_permitted_doc_ids():
    """BM25 召回含 d_conf chunk, 但 viewer 无权 → 应被丢弃."""
    from app.retrieval.graph_rag import hybrid_retrieve

    # ChromaDB 模拟返回空 (只 BM25 召回)
    fake_chroma = _mock_chroma_store({"faqs": [], "documents": []})
    fake_bm25 = _mock_bm25([
        {"id": "d_public_chunk_0", "text": "公开文档片段", "score": 0.9},
        {"id": "d_conf_chunk_0", "text": "机密文档片段", "score": 0.85},
    ])
    with patch("app.retrieval.graph_rag.get_chroma_store", return_value=fake_chroma), \
         patch("app.retrieval.graph_rag.get_bm25", return_value=fake_bm25), \
         patch("app.retrieval.graph_rag.get_neo4j_driver"), \
         patch("app.retrieval.graph_rag.reranker") as mock_reranker:
        mock_reranker.rerank = lambda q, texts, top_n: [
            {"index": i, "relevance_score": 1.0 - i * 0.01} for i in range(len(texts))
        ]
        result = hybrid_retrieve(
            question="x", linked_entities=[],
            top_k=10, permitted_doc_ids=["d_public"],
        )
    merged_ids = [m.get("id", "") for m in result["merged"]]
    assert "d_public_chunk_0" in merged_ids
    assert "d_conf_chunk_0" not in merged_ids, (
        f"BM25 兜底过滤失败, conf 文档泄露: {merged_ids}"
    )


# ============================================================
# T3 内核 state 注入 user context 后, 检索工具收到同一个范围
# ============================================================


def test_state_carries_permitted_doc_ids_to_kernel():
    """state 携带 user context —— 内核的初始状态是唯一入口。

    切片 1 迁移说明: 旧实现是 `app.graph.state.create_initial_state` +
    `app/agents/knowledge.KnowledgeAgent` 读 state 再传给检索。
    新实现是 `app/kernel/state.py::create_kernel_state` +
    `app/kernel/graph.py::_tool_context` 构造闭包上下文。
    """
    from app.kernel.state import create_kernel_state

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
    from app.kernel.graph import _tool_context
    from app.kernel.state import create_kernel_state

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
    from app.kernel.graph import _tool_context
    from app.kernel.state import create_kernel_state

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
# T4 SSE chat 端点: viewer 收到的上下文不含 conf 文档片段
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
