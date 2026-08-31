"""
================================================================
模块名: graph_rag.py
作用: GraphRAG 混合检索 — 双路并行 + 互补融合

设计思路:
  1. 为什么是双路并行？
     → 向量检索：理解语义（"头疼"→"头痛"），但不理解结构化关系
     → 图谱检索：理解关系（"康宁重疾"→HAS_FEATURE→"重大疾病保障"），但不理解同义词
     → 两者互补：向量路找语义相似的实体，图谱路扩展结构化关系
  2. 为什么先检索再融合？
     → 并行执行减少延迟，融合时去重 + 按相关性排序
  3. Neo4j 驱动说明：
     → get_neo4j_driver() 返回进程级单例（内部带连接池）
     → 这里绝不 close()——关掉共享驱动会让后续所有请求失败
================================================================
"""

from app.kg.queries import get_neo4j_driver, get_entity_neighbors
from app.retrieval.chroma_store import get_chroma_store


def hybrid_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
) -> dict:
    """
    GraphRAG 双路混合检索

    流程:
      1. 向量路径: 用户问题 → ChromaDB 语义召回 FAQ
      2. 图谱路径: 链接的实体 → Neo4j 结构化扩展
      3. 融合: 去重 + 按相关性排序

    参数:
        question: 用户原始问题
        linked_entities: 实体链接后的实体列表
        top_k: 每路返回数量

    返回:
        {
            "vector_results": [...],    # 向量路结果
            "graph_results": [...],     # 图谱路结果
            "merged": [...],            # 融合后的结果
            "context_text": "..."       # 拼接后的上下文字符串
        }
    """
    store = get_chroma_store()
    driver = get_neo4j_driver()  # 单例，进程内复用，不 close

    vector_results = []
    graph_results = []

    # ============================================================
    # 路径 1: 向量检索 — 语义相似 FAQ
    # ============================================================
    vector_raw = store.search(
        collection_name="faqs",
        query=question,
        n_results=top_k,
    )

    if vector_raw["ids"] and vector_raw["ids"][0]:
        for i, doc_id in enumerate(vector_raw["ids"][0]):
            score = 1 - vector_raw["distances"][0][i]
            doc = vector_raw["documents"][0][i] if vector_raw["documents"] else ""
            vector_results.append({
                "source": "vector",
                "id": doc_id,
                "content": doc,
                "score": round(score, 4),
            })

    # ============================================================
    # 路径 2: 图谱检索 — 结构化关系扩展
    # ============================================================
    for entity in linked_entities:
        if not entity.get("linked"):
            continue

        canonical_name = entity["canonical"]
        # label 优先取链接结果的节点类型，其次取实体抽取类型，最后兜底 Product
        entity_label = entity.get("label") or entity.get("type") or "Product"

        # 获取实体邻居
        neighbors = get_entity_neighbors(
            driver,
            label=entity_label,
            name=canonical_name,
            limit=10,
        )

        for neighbor in neighbors:
            node = neighbor["node"]
            rel = neighbor["relationship"]

            # 提取文本内容
            content = node.get("description") or node.get("answer") or node.get("content") or node.get("name", "")

            graph_results.append({
                "source": "graph",
                "entity": canonical_name,
                "related_entity": node.get("name", ""),
                "relationship": rel,
                "content": content,
            })

    # ============================================================
    # 融合: 去重 + 排序
    # ============================================================
    merged = _merge_results(vector_results, graph_results, top_k)

    # 构建上下文字符串
    context_text = _build_context_text(merged)

    return {
        "vector_results": vector_results,
        "graph_results": graph_results,
        "merged": merged,
        "context_text": context_text,
    }


def _merge_results(
    vector_results: list[dict],
    graph_results: list[dict],
    top_k: int,
) -> list[dict]:
    """
    融合向量路和图谱路结果

    策略: 向量路结果优先（语义匹配），图谱路结果补充（结构化知识）
    去重: 相同内容只保留一条
    """
    seen = set()
    merged = []

    # 向量路结果优先
    for r in vector_results:
        key = r["content"][:100]  # 用前 100 字符做去重 key
        if key not in seen:
            seen.add(key)
            merged.append(r)

    # 图谱路结果补充
    for r in graph_results:
        key = r["content"][:100]
        if key not in seen and len(merged) < top_k * 2:
            seen.add(key)
            merged.append(r)

    return merged[:top_k]


def _build_context_text(results: list[dict]) -> str:
    """
    将检索结果拼接为 LLM 可用的上下文字符串

    每个结果以编号和来源标注，便于 LLM 理解
    """
    if not results:
        return "未找到相关上下文信息。"

    parts = []
    for i, r in enumerate(results):
        source_label = "向量检索" if r["source"] == "vector" else "知识图谱"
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

    与 hybrid_retrieve 的区别：
    - 强制检索基线（不可跳过）
    - 检索结果为空时标记为高风险
    - 返回富上下文供 LLM 判断是否需要 ReAct 多跳

    返回:
        {
            ...hybrid_retrieve 的字段,
            "has_results": bool,        # 是否有检索结果
            "is_high_risk": bool,       # 是否高风险（无结果的问题）
        }
    """
    results = hybrid_retrieve(question, linked_entities, top_k)

    has_results = len(results["merged"]) > 0
    is_high_risk = not has_results  # 无检索结果 → 高风险

    return {
        **results,
        "has_results": has_results,
        "is_high_risk": is_high_risk,
    }