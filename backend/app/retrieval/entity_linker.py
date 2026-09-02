"""
================================================================
模块名: entity_linker.py
作用: 实体链接 — 将口语化表达映射到知识图谱中的规范实体

设计思路:
  1. 为什么需要 Entity Linking？
     → 用户说"支付网关"，知识图谱中规范实体名为"支付网关"
     → 向量检索可以找到语义相似的实体，但需要阈值控制避免错误链接
  2. 为什么阈值是 0.85？
     → 太低（0.7）："网关集群" 可能错误链接到 "支付网关"
     → 太高（0.95）：很多有效链接被拒绝
     → 0.85 是经验值，平衡准确率和召回率，宁漏勿错
  3. Neo4j 驱动说明：
     → 使用进程级单例驱动（queries.get_neo4j_driver），不手动 close
================================================================
"""

from app.retrieval.chroma_store import get_chroma_store
from app.kg.queries import (
    get_neo4j_driver,
    get_entity_by_name,
    search_entities,
)


def link_entity(
    entity_text: str,
    candidate_labels: list[str] = None,
    threshold: float = 0.85,
) -> dict | None:
    """
    将口语化实体文本链接到知识图谱中的规范实体

    流程:
      1. 向量检索 → 在 ChromaDB 中找语义最相似的实体
      2. 阈值判定 → 相似度 >= 0.85 才接受链接
      3. 降级策略 → 如果链接失败，在 Neo4j 中模糊搜索

    参数:
        entity_text: 用户表达的实体文本（如 "网关"）
        candidate_labels: 候选节点类型列表（如 ["Product"]），None 表示不限
        threshold: 链接阈值（0-1）

    返回:
        链接成功: {"name": "支付网关", "label": "Product", "score": 0.92}
        链接失败: None
    """
    store = get_chroma_store()

    # 步骤 1: 向量检索（按候选 label 过滤，防止 feature/department 类实体误链到 Product）
    # ChromaDB where 语法: {"label": {"$in": [...]}}
    where_filter = None
    if candidate_labels:
        where_filter = {"label": {"$in": candidate_labels}}

    results = store.search(
        collection_name="entities",
        query=entity_text,
        n_results=5,
        where=where_filter,
    )

    if not results["ids"] or not results["ids"][0]:
        return _fallback_search(entity_text, candidate_labels)

    # 步骤 2: 阈值判定
    best_score = 1 - results["distances"][0][0]  # ChromaDB 返回距离，转为相似度
    best_doc = results["documents"][0][0] if results["documents"] else ""

    if best_score < threshold:
        # 向量检索不够自信，尝试降级策略
        return _fallback_search(entity_text, candidate_labels)

    # 步骤 3: 从元数据获取节点类型，并在 Neo4j 中确认实体存在
    label = "Product"  # 默认
    if results["metadatas"] and results["metadatas"][0]:
        label = results["metadatas"][0][0].get("label", "Product")

    entity = get_entity_by_name(get_neo4j_driver(), label, best_doc)

    if entity:
        return {
            "name": best_doc,
            "label": label,
            "score": best_score,
        }

    return None


def _fallback_search(entity_text: str, candidate_labels: list[str] = None) -> dict | None:
    """
    降级策略：在 Neo4j 中模糊搜索

    当向量检索相似度不足时，直接在 Neo4j 中按名称包含关系搜索
    """
    results = search_entities(
        get_neo4j_driver(),
        labels=candidate_labels or ["Product", "Feature", "FAQ", "ErrorCode", "Policy", "Department"],
        keyword=entity_text,
        limit=3,
    )

    if results:
        best = results[0]
        return {
            "name": best["node"].get("name", ""),
            "label": best["labels"][0] if best["labels"] else "Unknown",
            "score": 0.5,  # 降级策略，置信度较低
        }

    return None


def link_entities_batch(
    entities: list[dict],
    threshold: float = 0.85,
) -> list[dict]:
    """
    批量实体链接

    参数:
        entities: 实体列表，格式 [{"value": "支付网关", "type": "system"}]
        threshold: 链接阈值

    返回:
        链接后的实体列表，每项包含:
        - canonical: 规范实体名（链接成功时）或原始值
        - label: 知识图谱节点类型（Product/ErrorCode/...）
        - linked: 是否链接成功
        - score: 链接置信度
    """
    linked = []
    for entity in entities:
        # 根据 entity type 确定候选标签
        type_to_label = {
            "system": ["Product"],
            "business": ["Product"],
            "feature": ["Feature"],
            "error_code": ["ErrorCode"],
            "policy": ["Policy"],
            "department": ["Department"],
            "ticket": ["FAQ"],
        }
        candidate_labels = type_to_label.get(entity.get("type", ""), None)

        # 单个实体链接失败（如向量服务暂不可用）跳过，不中断检索管线
        try:
            result = link_entity(
                entity_text=entity.get("value", ""),
                candidate_labels=candidate_labels,
                threshold=threshold,
            )
        except Exception as e:
            print(f"[EntityLinker] 单实体链接失败（跳过）: {entity.get('value')}: {type(e).__name__}")
            result = None

        linked_entity = {
            **entity,
            "canonical": result["name"] if result else entity.get("value", ""),
            # label 必须传播——下游 graph_rag 用它决定查哪类节点
            "label": result["label"] if result else entity.get("type", "Product"),
            "linked": result is not None,
            "score": result.get("score", 0) if result else 0,
        }
        linked.append(linked_entity)

    return linked