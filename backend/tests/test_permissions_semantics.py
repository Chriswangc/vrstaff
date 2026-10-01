"""
================================================================
test_permissions_semantics.py — S2: permitted_doc_ids 的三态语义
================================================================
缺陷 S2: 4 个业务 Agent 写的是 `state.get("permitted_doc_ids") or None`。
空列表 `[]` 是 falsy → 被 `or None` 改写成 `None` → hybrid_retrieve 收到
`None` → permitted_set = None → **完全不过滤**。

后果方向与直觉相反: 零权限用户(最该被拦住的)反而拿到**全量语料**。
「权限过滤没生效」表现为答案质量变高，不会报错、不会告警。

三态语义（本文件即其可执行定义）
----------------------------------------------------------------
| hybrid_retrieve 入参 | 含义                 | 期望行为 | 唯一合法来源                |
|---------------------|----------------------|----------|-----------------------------|
| None（缺省）        | 无权限上下文的内部调用 | 不过滤   | registry.py 的 search_knowledge_tool |
| []                  | 用户对所有文档都无权   | 全过滤   | chat 链路（用户无权限时）      |
| [d1, d2]            | 白名单                | 只放行这些 | chat 链路（用户有权限时）     |

⚠️ 不存在 admin 旁路: 管理员走的是"拿到包含全部 doc_id 的列表"这条 [..] 路径,
   根本不会传 None。所以 `None` 态只有一个来源 —— 无权限上下文的内部调用。
================================================================
"""

from unittest.mock import MagicMock, patch

import pytest

# 4 个转发 permitted_doc_ids 的业务 Agent（参数化覆盖，防止漏网）
AGENT_MODULES = [
    ("app.agents.knowledge", "_run_knowledge_sync"),
    ("app.agents.business", "BusinessAgent"),
    ("app.agents.claim", "ClaimAgent"),
    ("app.agents.troubleshoot", "TroubleshootingAgent"),
]


def _state(permitted_doc_ids):
    """构造一个最小可用的 AgentState"""
    return {
        "messages": [type("M", (), {"content": "ERP-5001 报错怎么办", "type": "human"})()],
        "permitted_doc_ids": permitted_doc_ids,
        "user_id": "u_zero",
        "user_roles": ["viewer"],
        "entities": [],
    }


def _run_agent(module_path, symbol, permitted_doc_ids):
    """跑指定 Agent，捕获它转发给 grounded_retrieve 的 permitted_doc_ids。

    ⚠️ 必须 patch **模块属性**：4 个 Agent 都在模块级 import grounded_retrieve，
    函数体内按全局名查找。patch 参数不生效（会打到真实检索链路）。
    """
    import importlib

    mod = importlib.import_module(module_path)
    # knowledge 的核心逻辑在模块级函数里，其余是类的 __call__
    if symbol.startswith("_"):
        fn = getattr(mod, symbol)
    else:
        agent = getattr(mod, symbol)()
        fn = agent.__call__

    captured = {}

    def _spy(**kwargs):
        captured.update(kwargs)
        return {
            "is_high_risk": True,   # 短路：不调 LLM，本文件只测参数转发
            "context_text": "",
            "merged": [],
            "doc_results": [],
        }

    with (
        patch.object(mod, "grounded_retrieve", _spy),
        patch.object(mod, "get_llm", MagicMock()),
    ):
        fn(_state(permitted_doc_ids))

    assert "permitted_doc_ids" in captured, (
        f"{module_path} 没有调用 grounded_retrieve —— 测试打在错误的符号上"
    )
    return captured["permitted_doc_ids"]


# ============================================================
# T1: 零权限用户必须转发 []，绝不能变成 None
# ============================================================

@pytest.mark.parametrize("module_path,symbol", AGENT_MODULES)
def test_empty_permitted_list_is_not_coerced_to_none(module_path, symbol):
    """S2 核心断言：permitted_doc_ids=[] 必须原样转发成 []。

    修复前转发的是 None → 检索层完全不过滤 → 零权限用户拿到全量语料。
    """
    forwarded = _run_agent(module_path, symbol, [])

    assert forwarded == [], (
        f"{module_path} 把空权限列表改写成了 {forwarded!r}。"
        "None 在 hybrid_retrieve 里表示「不启用权限过滤」，"
        "等于给零权限用户打开了全库检索。"
    )
    assert forwarded is not None, f"{module_path} 仍然传了 None（= 关闭权限过滤）"


# ============================================================
# T2: 白名单必须原样转发（防修复过头）
# ============================================================

@pytest.mark.parametrize("module_path,symbol", AGENT_MODULES)
def test_whitelist_is_forwarded_unchanged(module_path, symbol):
    """有权限的用户：白名单原样到达，不得被扩大成 None 或全量"""
    forwarded = _run_agent(module_path, symbol, ["d1", "d2"])

    assert forwarded == ["d1", "d2"], (
        f"{module_path} 篡改了白名单: {forwarded!r} —— "
        "放行范围只应来自 compute_permitted_doc_ids"
    )


# ============================================================
# T3/T4: 三态在检索层的**实际行为**（证明这个区分是有后果的）
# ============================================================

def _hybrid_with_capture(permitted_doc_ids):
    """跑一次 hybrid_retrieve，返回它向 faqs/documents 两个集合发起检索的参数"""
    from app.retrieval import graph_rag

    store = MagicMock()
    # 空命中即可：本文件只关心"搜没搜 documents 集合、带什么 where"
    store.search.return_value = {"ids": [[]], "documents": [[]], "distances": [[]],
                                 "metadatas": [[]]}

    bm25 = MagicMock()
    bm25.ids = ["faq-1"]          # 非空，避免触发"索引为空"的错误分支
    bm25.search.return_value = []

    with (
        patch.object(graph_rag, "get_chroma_store", return_value=store),
        patch.object(graph_rag, "get_bm25", return_value=bm25),
        patch.object(graph_rag, "get_entity_neighbors_batch", return_value={}),
        patch.object(graph_rag, "search_weknora", return_value=[]),
        patch.object(graph_rag, "get_neo4j_driver", MagicMock()),
        patch.object(graph_rag.reranker, "rerank", side_effect=RuntimeError("no rerank")),
    ):
        graph_rag.hybrid_retrieve(
            question="ERP-5001",
            linked_entities=[],
            top_k=5,
            permitted_doc_ids=permitted_doc_ids,
        )

    calls = {
        c.kwargs["collection_name"]: c.kwargs.get("where")
        for c in store.search.call_args_list
    }
    return calls


def test_empty_permitted_list_searches_no_documents_at_all():
    """三态之 []：零权限用户连 documents 集合都不该查（更不该召回任何块）

    graph_rag 在 permitted_set 为空时 `continue` 掉整个 documents 集合，
    而不是查完再过滤 —— 空集查询既慢又可能命中缓存。
    """
    calls = _hybrid_with_capture([])

    assert "faqs" in calls, "内置 FAQ 集合应当照常检索（种子数据对所有人可见）"
    assert "documents" not in calls, (
        "零权限用户仍然检索了 documents 集合 —— "
        "where 下推没生效，越权数据可能进入后续融合"
    )


def test_none_permitted_list_searches_documents_unfiltered():
    """三态之 None：无权限上下文的内部调用，不过滤（registry 的 KB 工具走这条）"""
    calls = _hybrid_with_capture(None)

    assert "documents" in calls, "None 态表示不启用过滤，documents 应当照常检索"
    assert calls["documents"] is None, (
        f"None 态不应带 where 过滤，实际: {calls['documents']!r}"
    )


def test_whitelist_pushes_where_filter_into_documents_search():
    """三态之 [d1,d2]：where 下推到向量库（减少无权召回，不是事后过滤）

    ⚠️ 断言必须按**集合**比较：graph_rag 内部 permitted_set 是 set，
    `list(permitted_set)` 的顺序不保证稳定 —— 顺序敏感断言会变成偶发红灯。
    """
    calls = _hybrid_with_capture(["d1", "d2"])

    where = calls["documents"]
    assert where is not None, "白名单必须下推 where 过滤，不能查完再过滤"
    assert set(where.keys()) == {"doc_id"}
    assert set(where["doc_id"].keys()) == {"$in"}
    assert set(where["doc_id"]["$in"]) == {"d1", "d2"}
