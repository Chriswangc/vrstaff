"""
================================================================
测试: graph_rag.py 扩展源检索 — 修复 asyncio.run 在运行中 loop 的 bug (P0-08)
================================================================
对应审查报告 Archi §A-04:
  - backend/app/retrieval/graph_rag.py:294 在 graph.astream 事件循环里调用
    asyncio.run(_run_all()) → 必抛 RuntimeError, 被 except 吞掉, 扩展源
    (MCP/自定义 API) 静默失效
目标:
  1. 当 hybrid_retrieve 在已有 event loop 内被调用 (async context), 扩展源仍能正常返回
  2. 当 hybrid_retrieve 在 sync context 调用 (无 loop), 扩展源仍能正常返回
  3. 不破坏现有同步 API 签名
================================================================
"""

import asyncio
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: 同步 context 调用 hybrid_retrieve 不应被破坏
# ============================================================

def test_sync_call_extensions_works(monkeypatch):
    """无运行中 loop 时, hybrid_retrieve 应正常完成, 扩展源结果被加入融合"""
    # Patch 所有依赖, 让 hybrid_retrieve 走完
    with patch("app.retrieval.graph_rag.get_chroma_store") as mock_chroma, \
         patch("app.retrieval.graph_rag.get_bm25") as mock_bm25, \
         patch("app.retrieval.graph_rag.search_weknora") as mock_wek, \
         patch("app.retrieval.graph_rag.get_neo4j_driver") as mock_neo, \
         patch("app.retrieval.graph_rag.reranker") as mock_rer, \
         patch("app.api.extensions.list_enabled") as mock_list, \
         patch("app.api.extensions.dispatch_query") as mock_dispatch:

        # 模拟空数据
        mock_chroma_inst = MagicMock()
        mock_chroma_inst.search.return_value = []
        mock_chroma.return_value = mock_chroma_inst
        mock_bm25.return_value.search.return_value = []
        mock_wek.return_value = []
        mock_neo.return_value.session.return_value.__enter__.return_value.run.return_value = []
        mock_rer.rerank.return_value = []

        # 关键: 扩展源返回非空结果
        async def fake_dispatch(ext, query):
            return [{"id": "ext_1", "content": "extension result", "score": 0.9}]
        mock_dispatch.side_effect = fake_dispatch
        mock_list.return_value = [{"id": "ext_a", "type": "api"}]

        from app.retrieval.graph_rag import hybrid_retrieve
        result = hybrid_retrieve("test query", linked_entities=[], top_k=5,
                                 permitted_doc_ids=None)

        # 扩展源结果应被返回 (修复前会因 RuntimeError 被吞)
        merged = result.get("merged", []) if isinstance(result, dict) else result
        assert any(r.get("id") == "ext_1" for r in merged), \
            f"扩展源结果未出现在 merged 中 (asyncio.run bug?): {result}"
        mock_dispatch.assert_called_once()


# ============================================================
# T2: async context 调用 hybrid_retrieve 不应抛 RuntimeError
# ============================================================

def test_async_context_extensions_still_return(monkeypatch):
    """当 hybrid_retrieve 在已有 event loop 内被调用时, 扩展源仍能返回结果 (P0-08 核心修复)

    修复前: asyncio.run() 在 event loop 中抛 RuntimeError, 扩展源被吞, 返回空
    修复后: 应使用 ThreadPoolExecutor 把 _run_all() 放到独立线程跑 asyncio.run
    """
    with patch("app.retrieval.graph_rag.get_chroma_store") as mock_chroma, \
         patch("app.retrieval.graph_rag.get_bm25") as mock_bm25, \
         patch("app.retrieval.graph_rag.search_weknora") as mock_wek, \
         patch("app.retrieval.graph_rag.get_neo4j_driver") as mock_neo, \
         patch("app.retrieval.graph_rag.reranker") as mock_rer, \
         patch("app.api.extensions.list_enabled") as mock_list, \
         patch("app.api.extensions.dispatch_query") as mock_dispatch:

        mock_chroma_inst = MagicMock()
        mock_chroma_inst.search.return_value = []
        mock_chroma.return_value = mock_chroma_inst
        mock_bm25.return_value.search.return_value = []
        mock_wek.return_value = []
        mock_neo.return_value.session.return_value.__enter__.return_value.run.return_value = []
        mock_rer.rerank.return_value = []

        async def fake_dispatch(ext, query):
            return [{"id": "ext_async_1", "content": "ext in async ctx", "score": 0.95}]
        mock_dispatch.side_effect = fake_dispatch
        mock_list.return_value = [{"id": "ext_a", "type": "api"}]

        async def call_in_async_ctx():
            """模拟 LangGraph astream 事件循环内调用 hybrid_retrieve"""
            # 在已有 loop 中调用同步 hybrid_retrieve
            # 修复前: 会触发 RuntimeError: asyncio.run() cannot be called from a running event loop
            # 修复后: 扩展源结果应正常返回
            from app.retrieval.graph_rag import hybrid_retrieve
            return hybrid_retrieve("test query in async ctx", linked_entities=[], top_k=5,
                                   permitted_doc_ids=None)

        result = asyncio.run(call_in_async_ctx())

        # 关键断言: 扩展源结果在融合结果中
        merged = result.get("merged", []) if isinstance(result, dict) else result
        assert any(r.get("id") == "ext_async_1" for r in merged), \
            f"async context 下扩展源被吞! 修复前 bug 仍在. 结果: {result}"


# ============================================================
# T3: 单元测试 — 在已有 loop 中检测 (helper)
# ============================================================

def test_run_async_extension_in_running_loop_helper(monkeypatch):
    """_run_async_extension_safe 应在已有 loop 中用 ThreadPoolExecutor, 无 loop 时直接 asyncio.run"""
    from app.retrieval.graph_rag import _run_async_extension_safe

    async def coro():
        return [{"id": "x", "content": "ok", "score": 1.0}]

    # 1. 无运行中 loop (sync context) — 传 coroutine object (coro())
    result = _run_async_extension_safe(coro())
    assert result == [{"id": "x", "content": "ok", "score": 1.0}]

    # 2. 有运行中 loop (async context)
    async def call_in_loop():
        return _run_async_extension_safe(coro())

    result_in_loop = asyncio.run(call_in_loop())
    assert result_in_loop == [{"id": "x", "content": "ok", "score": 1.0}]

    # 3. coroutine 抛错应被捕获并返回 [] (保持优雅降级)
    async def failing():
        raise RuntimeError("extension failed")

    result_fail = _run_async_extension_safe(failing())
    assert result_fail == []

    # 4. 超时应返回 [] 而非阻塞
    async def slow():
        await asyncio.sleep(60)
        return []

    import time
    start = time.time()
    result_timeout = _run_async_extension_safe(slow(), timeout=1.0)
    elapsed = time.time() - start
    assert result_timeout == []
    assert elapsed < 5.0  # 不阻塞超过 5s
