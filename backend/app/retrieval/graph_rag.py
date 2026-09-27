"""
================================================================
模块名: graph_rag.py
作用: 四路混合检索 — 向量 + BM25 + WeKnora + 图谱 召回 → RRF 融合 → 重排

设计思路:
  1. 为什么是四路？
     → 向量路: 理解语义（"网关"≈"gateway"），但错误码/工单号等专有 token 召回差
     → BM25 路: 精确匹配关键词，错误码/系统名/工单号靠它兜底
     → WeKnora 路: 跨项目/跨团队的外部知识库（bug 排查文档、架构图、运维 SOP）
     → 图谱路: 结构化关系扩展（支付网关→HAS_FEATURE→支付回调），补充事实上下文
     → 四者互补覆盖更多 query 类型
  2. 检索流水线:
     召回: 向量 top-20 + BM25 top-20 + WeKnora top-15 + 图谱 top-10（各路独立、可并行）
     融合: RRF（Reciprocal Rank Fusion, k=60）合并四路排名 → top-20
     重排: bge-reranker cross-encoder 精排 → top-5
     补充: 图谱邻居去重追加到最终结果（最多 top_k*2）
  3. 优雅降级（任一路异常不中断检索）:
     → 向量服务挂 → BM25+WeKnora+图谱 三路
     → BM25 索引缺 → 纯向量+WeKnora+图谱
     → WeKnora 服务挂 → 跳过外部知识库
     → 重排服务挂 → 保持 RRF 顺序
     → 图谱查询挂 → 跳过图谱补充
  4. Neo4j 驱动: 进程级单例（get_neo4j_driver），不 close
================================================================
"""

import asyncio
import re
from concurrent.futures import ThreadPoolExecutor

from app.kg.queries import get_neo4j_driver, get_entity_neighbors
from app.retrieval.chroma_store import get_chroma_store
from app.retrieval.bm25 import get_bm25
from app.retrieval.weknora_client import search_weknora
from app.retrieval import reranker


# ============================================================
# Query 补全 (错误码/工单号正则补全, 提升 BM25 召回率)
# ============================================================

# 纯数字 4 位 → 可能是错误码尾号 (ERR-SYS5001 → "5001")
_ERROR_CODE_TAIL = re.compile(r'(?<!\w)(\d{4})(?!\w)')
# 纯数字 7 位 → 可能是工单号尾号 (TKT-2024001 → "2024001")
_TICKET_TAIL = re.compile(r'(?<!\w)(\d{7})(?!\w)')


def _normalize_query(question: str) -> str:
    """补全用户输入的错误码/工单号前缀, 提升 BM25 精确匹配率

    用户常输入 "5001" 而非完整 "ERR-SYS5001", 此函数补全前缀:
    - 4 位数字 → 尝试补全为 ERR-* 格式 (追加原始 + 补全, 不替换)
    - 7 位数字 → 追加 TKT- 前缀

    策略: 不替换原始 query, 追加补全版本, 让 BM25 + 向量都能匹配
    """
    enhanced = question

    # 4 位数字 → 可能是错误码
    for match in _ERROR_CODE_TAIL.finditer(question):
        num = match.group(1)
        # 不替换, 追加补全版本
        enhanced += f' ERR-SYS{num}'

    # 7 位数字 → 可能是工单号
    for match in _TICKET_TAIL.finditer(question):
        num = match.group(1)
        enhanced += f' TKT-{num}'

    return enhanced


# ============================================================
# RRF 融合函数（纯函数，可单测）
# ============================================================

def rrf_fuse(
    ranked_lists: list[list[dict]],
    k: int = 60,
) -> list[dict]:
    """
    Reciprocal Rank Fusion — 多路排名融合

    对每个文档: score = Σ 1/(k + rank_i)
    rank_i 是该文档在第 i 路结果中的排名（从 0 开始）

    参数:
        ranked_lists: 多路检索结果，每路是 list[dict]，dict 必须有唯一 "content" 字段
        k: 平滑常数（标准值 60），越大则各路权重越均衡

    返回:
        融合后按 RRF 分数降序排列的 list[dict]，每项含 "content"/"source"/"rrf_score"
    """
    scores: dict[str, float] = {}
    docs: dict[str, dict] = {}

    for ranked in ranked_lists:
        for rank, item in enumerate(ranked):
            key = item.get("content", "")[:100]  # 用前 100 字符做去重 key
            if not key:
                continue
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            # 保留首次出现的完整 item
            if key not in docs:
                docs[key] = dict(item)

    # 按 RRF 分数降序
    sorted_keys = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
    result = []
    for key in sorted_keys:
        item = docs[key]
        item["rrf_score"] = round(scores[key], 6)
        result.append(item)
    return result


# ============================================================
# 三路混合检索
# ============================================================

def _run_async_extension_safe(coro, timeout: float = 30.0) -> list[dict]:
    """
    在可能已有 running event loop 的上下文中安全执行扩展源协程 (P0-08).

    - 无运行中 loop (同步 RAG 流程) → asyncio.run 直接执行
    - 已有 running loop (LangGraph astream 内) → ThreadPoolExecutor 里
      跑独立事件循环, 规避 "asyncio.run() cannot be called from a running loop"
    - 协程异常/超时 → 返回 [] (优雅降级, 与五路召回降级哲学一致)
    """
    async def _guarded():
        return await asyncio.wait_for(coro, timeout=timeout)

    try:
        try:
            asyncio.get_running_loop()
            with ThreadPoolExecutor(max_workers=1) as ex:
                return ex.submit(asyncio.run, _guarded()).result(timeout=timeout + 10)
        except RuntimeError:
            return asyncio.run(_guarded())
    except Exception as e:
        print(f"[GraphRAG] 扩展源协程失败 (降级为空): {type(e).__name__}: {e}")
        return []


def hybrid_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
    permitted_doc_ids: list[str] | None = None,
    user_id: str | None = None,
    user_roles: list[str] | None = None,
) -> dict:
    """
    四路混合检索 + RRF 融合 + 重排 (含文档权限过滤)

    流程:
      1. 召回: 向量路 top-20 + BM25 路 top-20 + WeKnora 路 top-15 + 图谱路 top-10
      2. 融合: RRF 合并四路 → top-20
      3. 重排: bge-reranker 精排 → top-5
      4. 图谱邻居去重追加到最终结果（最多 top_k*2）
      5. 构建上下文字符串

    权限过滤 (⭐ SPEC 2.3 节):
      permitted_doc_ids: 当前用户可访问的 doc_id 白名单. None 表示不过滤 (admin/系统路径).
      - ChromaDB `documents` 集合 where 下推: doc_id IN permitted_doc_ids
      - BM25: 二次兜底过滤 (BM25 索引不直接支持 metadata 查询)

    返回:
        {
            "vector_results": [...],
            "bm25_results": [...],
            "graph_results": [...],
            "weknora_results": [...],
            "merged": [...],         # 最终结果（重排+图谱补充后）
            "context_text": "...",   # LLM 上下文
            "reranked": bool,        # 是否经过重排
        }
    """
    vector_results = []
    bm25_results = []
    graph_results = []
    weknora_results = []

    # ⭐ Query 补全: 用户输入 "5001" → 补全为 "5001 ERR-SYS5001"
    enhanced_question = _normalize_query(question)

    permitted_set = set(permitted_doc_ids) if permitted_doc_ids is not None else None
    permitted_filter_active = permitted_set is not None

    # --- 路径 1: 向量召回（双集合：faqs 内置 + documents 用户导入, top-20）---
    try:
        store = get_chroma_store()
        for collection, source_tag in (("faqs", "vector"), ("documents", "doc")):
            try:
                where_filter = None
                if source_tag == "doc" and permitted_set is not None:
                    if not permitted_set:
                        continue
                    where_filter = {"doc_id": {"$in": list(permitted_set)}}
                # 向量检索用原始 question (语义检索不需要补全)
                vector_raw = store.search(
                    collection_name=collection,
                    query=question,
                    n_results=20,  # 召回量 10→20
                    where=where_filter,
                )
                if vector_raw["ids"] and vector_raw["ids"][0]:
                    for i, doc_id in enumerate(vector_raw["ids"][0]):
                        score = 1 - vector_raw["distances"][0][i]
                        doc = vector_raw["documents"][0][i] if vector_raw["documents"] else ""
                        # 二次兜底: 即使 where 失败, 业务层再校验 doc_id
                        if permitted_set is not None:
                            # doc_id 格式: "{doc_id}_chunk_{i}", 提取 doc_id
                            if "_chunk_" in doc_id:
                                owner = doc_id.rsplit("_chunk_", 1)[0]
                                if owner not in permitted_set:
                                    continue
                        vector_results.append({
                            "source": source_tag,
                            "id": doc_id,
                            "content": doc,
                            "score": round(score, 4),
                        })
            except Exception as e:
                # documents 集合可能不存在（尚未导入过文档），单独降级不影响 faqs
                print(f"[GraphRAG] {collection} 集合检索失败（跳过）: {type(e).__name__}")
    except Exception as e:
        print(f"[GraphRAG] 向量召回失败，降级为纯 BM25: {type(e).__name__}")

    # --- 路径 2: BM25 召回（rank_bm25 + jieba）---
    try:
        bm25 = get_bm25()
        bm25_raw = bm25.search(enhanced_question, top_k=20)  # BM25 用补全后的 query
        for item in bm25_raw:
            bm25_id = item["id"]
            # 二次兜底: BM25 索引不直接支持 metadata, 业务层过滤
            if permitted_set is not None and "_chunk_" in bm25_id:
                owner = bm25_id.rsplit("_chunk_", 1)[0]
                if owner not in permitted_set:
                    continue
            bm25_results.append({
                "source": "bm25",
                "id": bm25_id,
                "content": item["text"],
                "score": item["score"],
            })
    except Exception as e:
        print(f"[GraphRAG] BM25 召回失败: {type(e).__name__}")

    # --- 路径 3: WeKnora 外部知识库（REST hybrid_search）---
    # 跨项目/跨团队的企业知识：bug 排查文档、架构图、运维 SOP
    # 失败时返回空列表，不中断整个检索管线（优雅降级）
    try:
        weknora_results = search_weknora(enhanced_question)  # WeKnora 用补全后的 query
    except Exception as e:
        print(f"[GraphRAG] WeKnora 召回失败: {type(e).__name__}")

    # --- 路径 4: 图谱召回（Neo4j 邻居关系, 参与RRF融合）---
    try:
        driver = get_neo4j_driver()  # 单例，不 close
        for entity in linked_entities:
            if not entity.get("linked"):
                continue
            canonical_name = entity["canonical"]
            entity_label = entity.get("label") or entity.get("type") or "Product"

            neighbors = get_entity_neighbors(
                driver,
                label=entity_label,
                name=canonical_name,
                limit=10,
            )

            for neighbor in neighbors:
                node = neighbor["node"]
                rel = neighbor["relationship"]
                # 覆盖所有节点类型的富文本字段
                content = (
                    node.get("description")
                    or node.get("answer")
                    or node.get("content")
                    or node.get("message")
                    or node.get("solution")
                    or node.get("responsibility")
                    or node.get("value")
                    or node.get("name", "")
                )
                graph_results.append({
                    "source": "graph",
                    "entity": canonical_name,
                    "related_entity": node.get("name", ""),
                    "relationship": rel,
                    "content": content,
                })
    except Exception as e:
        print(f"[GraphRAG] 图谱召回失败: {type(e).__name__}")

    # --- 路径 5: 动态扩展源召回 (MCP / 自定义 API / 已启用扩展源) ---
    # 用户在 UI 中添加的 MCP 服务器或自定义 API, 动态加载并参与 RRF 融合
    extension_results: list[dict] = []
    try:
        import asyncio
        from app.api.extensions import list_enabled, dispatch_query
        ext_list = list_enabled()
        if ext_list:
            # 串行执行 (避免并发 + 限流); 单源超时 10s
            async def _run_all():
                results = []
                for ext in ext_list:
                    try:
                        r = await asyncio.wait_for(
                            dispatch_query(ext, enhanced_question),
                            timeout=10.0,
                        )
                        results.extend(r)
                    except Exception as inner_e:
                        print(f"[GraphRAG] 扩展源 {ext['id']} 召回失败: {type(inner_e).__name__}: {inner_e}")
                return results
            extension_results = _run_async_extension_safe(_run_all(), timeout=30.0)
    except Exception as e:
        print(f"[GraphRAG] 扩展源召回失败: {type(e).__name__}: {e}")

    # --- 融合: RRF (五路: 向量 + BM25 + WeKnora + 图谱 + 扩展源) ---
    recall_lists = [vector_results, bm25_results, weknora_results, graph_results, extension_results]
    # 只用非空路融合
    non_empty = [l for l in recall_lists if l]
    fused = rrf_fuse(non_empty, k=60)[:20] if non_empty else []  # RRF top-10→20

    # --- 重排: bge-reranker cross-encoder ---
    reranked = False
    if fused:
        try:
            # 提取文档文本用于重排
            doc_texts = [item.get("content", "") for item in fused]
            rerank_result = reranker.rerank(question, doc_texts, top_n=len(fused))
            # 按重排分数重新排序
            index_map = {r["index"]: r["relevance_score"] for r in rerank_result}
            for i, item in enumerate(fused):
                item["rerank_score"] = index_map.get(i, 0.0)
            fused.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
            reranked = True
        except Exception as e:
            print(f"[GraphRAG] 重排服务不可用，保持 RRF 顺序: {type(e).__name__}")
            # 降级: 不重排，fused 已经是 RRF 顺序

    # 截断到 top_k
    merged = fused[:top_k]

    # 图谱结果去重追加（作为额外上下文补充, 不超过 top_k*2）
    seen = {item.get("content", "")[:100] for item in merged}
    for item in graph_results:
        key = item["content"][:100]
        if key not in seen and len(merged) < top_k * 2:
            seen.add(key)
            merged.append(item)

    context_text = _build_context_text(merged)

    return {
        "vector_results": vector_results,
        "bm25_results": bm25_results,
        "graph_results": graph_results,
        "weknora_results": weknora_results,
        "merged": merged,
        "context_text": context_text,
        "reranked": reranked,
    }


def _build_context_text(results: list[dict]) -> str:
    """
    将检索结果拼接为 LLM 可用的上下文字符串

    每个结果以编号和来源标注，便于 LLM 理解
    """
    if not results:
        return "未找到相关上下文信息。"

    parts = []
    for i, r in enumerate(results):
        source = r.get("source", "")
        if source == "vector":
            source_label = "向量检索"
        elif source == "doc":
            source_label = "导入文档"
        elif source == "bm25":
            source_label = "关键词检索"
        elif source == "graph":
            source_label = "知识图谱"
        elif source == "weknora":
            source_label = "外部知识库"
        else:
            source_label = source
        content = r.get("content", "")
        if content:
            parts.append(f"[{i+1}] ({source_label}) {content}")

    return "\n\n".join(parts)


def grounded_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
    permitted_doc_ids: list[str] | None = None,
    user_id: str | None = None,
    user_roles: list[str] | None = None,
) -> dict:
    """
    Grounded-ReAct 检索策略 (支持文档权限过滤)

    与 hybrid_retrieve 的区别:
    - 强制检索基线（不可跳过）
    - 检索结果为空时标记为高风险
    - 返回富上下文供 LLM 判断是否需要 ReAct 多跳

    返回:
        {
            ...hybrid_retrieve 的字段,
            "has_results": bool,
            "is_high_risk": bool,
        }
    """
    results = hybrid_retrieve(
        question, linked_entities, top_k,
        permitted_doc_ids=permitted_doc_ids,
        user_id=user_id,
        user_roles=user_roles,
    )

    has_results = len(results["merged"]) > 0
    is_high_risk = not has_results

    return {
        **results,
        "has_results": has_results,
        "is_high_risk": is_high_risk,
    }