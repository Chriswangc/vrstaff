"""
================================================================
模块名: graph_rag.py
作用: 三路混合检索 — 向量 + BM25 召回 → RRF 融合 → 重排 → 图谱补充

设计思路:
  1. 为什么是三路（而非原来的两路）？
     → 向量路: 理解语义（"网关"≈"gateway"），但错误码/工单号等专有 token 召回差
     → BM25 路: 精确匹配关键词，错误码/系统名/工单号靠它兜底
     → 图谱路: 结构化关系扩展（支付网关→HAS_FEATURE→支付回调），补充事实上下文
     → 三者互补覆盖更多 query 类型
  2. 检索流水线:
     召回: 向量 top-10 + BM25 top-10（各路独立、可并行）
     融合: RRF（Reciprocal Rank Fusion, k=60）合并两路排名 → top-10
     重排: bge-reranker cross-encoder 精排 → top-5
     补充: Neo4j 邻居关系扩展，去重追加到最终结果
  3. 优雅降级（任一路异常不中断检索）:
     → 向量服务挂 → BM25 单路
     → BM25 索引缺 → 纯向量
     → 重排服务挂 → 保持 RRF 顺序
     → 图谱查询挂 → 跳过图谱补充
  4. Neo4j 驱动: 进程级单例（get_neo4j_driver），不 close
================================================================
"""

from app.kg.queries import get_neo4j_driver, get_entity_neighbors
from app.retrieval.chroma_store import get_chroma_store
from app.retrieval.bm25 import get_bm25
from app.retrieval import reranker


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

def hybrid_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
) -> dict:
    """
    三路混合检索 + 重排 + 图谱补充

    流程:
      1. 召回: 向量路(ChromaDB) top-10 + BM25 路 top-10
      2. 融合: RRF 合并两路 → top-10
      3. 重排: bge-reranker 精排 → top-5
      4. 补充: Neo4j 邻居关系扩展，去重追加
      5. 构建上下文字符串

    返回:
        {
            "vector_results": [...],
            "bm25_results": [...],
            "graph_results": [...],
            "merged": [...],         # 最终结果（重排+图谱补充后）
            "context_text": "...",   # LLM 上下文
            "reranked": bool,        # 是否经过重排
        }
    """
    vector_results = []
    bm25_results = []
    graph_results = []

    # --- 路径 1: 向量召回（双集合：faqs 内置 + documents 用户导入）---
    try:
        store = get_chroma_store()
        for collection, source_tag in (("faqs", "vector"), ("documents", "doc")):
            try:
                vector_raw = store.search(
                    collection_name=collection,
                    query=question,
                    n_results=10,
                )
                if vector_raw["ids"] and vector_raw["ids"][0]:
                    for i, doc_id in enumerate(vector_raw["ids"][0]):
                        score = 1 - vector_raw["distances"][0][i]
                        doc = vector_raw["documents"][0][i] if vector_raw["documents"] else ""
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
        bm25_raw = bm25.search(question, top_k=10)
        for item in bm25_raw:
            bm25_results.append({
                "source": "bm25",
                "id": item["id"],
                "content": item["text"],
                "score": item["score"],
            })
    except Exception as e:
        print(f"[GraphRAG] BM25 召回失败: {type(e).__name__}")

    # --- 融合: RRF ---
    recall_lists = [vector_results, bm25_results]
    # 只用非空路融合（两路都空则结果空）
    non_empty = [l for l in recall_lists if l]
    fused = rrf_fuse(non_empty, k=60)[:10] if non_empty else []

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

    # --- 路径 3: 图谱补充（Neo4j 邻居关系）---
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
        print(f"[GraphRAG] 图谱补充失败: {type(e).__name__}")

    # 图谱结果去重追加（不参与重排，作为上下文补充）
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
) -> dict:
    """
    Grounded-ReAct 检索策略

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
    results = hybrid_retrieve(question, linked_entities, top_k)

    has_results = len(results["merged"]) > 0
    is_high_risk = not has_results

    return {
        **results,
        "has_results": has_results,
        "is_high_risk": is_high_risk,
    }