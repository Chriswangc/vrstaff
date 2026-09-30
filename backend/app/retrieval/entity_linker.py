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
  4. ⭐ 降级必须**可观测**（AGENTS.md #14 的另一半）
     → 降级本身是对的: Neo4j 挂了不该让整个管线崩, 图谱退化成纯向量仍能答。
     → 但本模块曾把失败全静默成 linked=False。**"图谱挂了"和"实体确实不在图谱里"
        在下游完全不可区分** —— 生产环境 Neo4j 掉了, 图谱检索已经退化成纯向量,
        却没有任何一处记录, 没人知道检索质量已经降级。
     → 关键信号是**耗时**: Neo4j 不可达时每次调用会重试数秒, 本机实测单实体
        24~30s。慢到不像话本身就是"依赖挂了"的证据, 必须打出来而不是咽下去。
================================================================
"""

import logging
import time

from app.domain.loader import get_profile
from app.kg.queries import (
    get_entity_by_name,
    get_neo4j_driver,
    search_entities,
)
from app.retrieval.chroma_store import get_chroma_store

logger = logging.getLogger(__name__)

# 实体类型与图谱标签的唯一真相源（此前是三处独立硬编码）
_PROFILE = get_profile()


# 时钟 seam: 模块级名字, 测试可替换。
# ⚠️ 不要在测试里 monkeypatch `time.perf_counter` —— 那是**标准库的全局**,
#   会连带影响同进程内 asyncio 调度、日志、覆盖率统计等所有调用方,
#   让一个单测的行为溢出到整轮测试。改成替换本模块的这个名字,
#   作用域就锁死在 entity_linker 里。
_now = time.perf_counter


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

    # ⚠️ ChromaDB 不可用时**不能**当成"没找到实体": 那会把"向量库挂了"伪装成
    # "这个词没建过实体", 两种情况的下游处置完全不同 (前者是故障, 后者是正常未命中)。
    # 所以这里单独捕获并降级到图谱模糊搜索, 同时给出明确的降级原因。
    try:
        results = store.search(
            collection_name="entities",
            query=entity_text,
            n_results=5,
            where=where_filter,
        )
    except Exception as e:
        logger.warning(
            "[entity_linker] 向量检索不可用, 降级到图谱模糊搜索: entity=%s %s: %s",
            entity_text, type(e).__name__, e,
        )
        return _fallback_search(entity_text, candidate_labels, reason="vector_store_unavailable")

    if not results["ids"] or not results["ids"][0]:
        return _fallback_search(entity_text, candidate_labels, reason="no_vector_hit")

    # 步骤 2: 阈值判定
    best_score = 1 - results["distances"][0][0]  # ChromaDB 返回距离，转为相似度
    best_doc = results["documents"][0][0] if results["documents"] else ""

    if best_score < threshold:
        # 向量检索不够自信，尝试降级策略
        return _fallback_search(
            entity_text, candidate_labels,
            reason=f"below_threshold({best_score:.3f}<{threshold})",
        )

    # 步骤 3: 从元数据获取节点类型，并在 Neo4j 中确认实体存在
    label = "Product"  # 默认
    if results["metadatas"] and results["metadatas"][0]:
        label = results["metadatas"][0][0].get("label", "Product")

    # ⚠️ Neo4j 不可达与"图谱里没这个节点"必须分开报。前者每次调用要重试数秒
    # (本机实测单实体 24~30s), 是依赖故障的强信号, 静默咽掉等于让图谱检索
    # 在无人知晓的情况下退化成纯向量检索。
    try:
        entity = get_entity_by_name(get_neo4j_driver(), label, best_doc)
    except Exception as e:
        logger.warning(
            "[entity_linker] Neo4j 确认实体失败 (图谱检索已降级), entity=%s %s: %s",
            best_doc, type(e).__name__, e,
        )
        return None

    if entity:
        return {
            "name": best_doc,
            "label": label,
            "score": best_score,
        }

    return None


def _fallback_search(
    entity_text: str,
    candidate_labels: list[str] = None,
    reason: str = "",
) -> dict | None:
    """
    降级策略：在 Neo4j 中按名称包含关系模糊搜索

    当向量检索相似度不足时，直接在 Neo4j 中按名称包含关系搜索。

    ⚠️ Neo4j 本身不可达时**必须打日志**: 这不是"没找到", 是依赖故障,
    且每次调用要重试数秒。静默返回 None 会让整条图谱检索链路无声失效。
    """
    try:
        # 兜底候选标签集也来自 profile（此前是一份硬编码的 6 标签列表,
        # 与 kg/schema.py 的标签集又是一次独立复制）
        fallback_labels = candidate_labels or [
            et.kg_label for et in _PROFILE.entity_types
        ]
        results = search_entities(
            get_neo4j_driver(),
            labels=fallback_labels,
            keyword=entity_text,
            limit=3,
        )
    except Exception as e:
        logger.warning(
            "[entity_linker] Neo4j 模糊搜索失败 (图谱链路已完全降级), "
            "entity=%s reason=%s %s: %s",
            entity_text, reason or "n/a", type(e).__name__, e,
        )
        return None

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
    failed: list[str] = []
    for entity in entities:
        # 实体类型 → 候选图谱标签: **从 DomainProfile 派生**
        # ⚠️ 此前是一份硬编码字典, 与 entity.py 的类型闭集、kg/schema.py 的标签集
        #   是三处独立维护。任一处新增类型而另一处漏改, 后果是"抽到了实体
        #   但连不上图谱" —— GraphRAG 静默退化为纯向量, 不报错、不告警。
        #   现在三者同源, 换域只需换一个 profile。
        candidate_labels = [et.kg_label for et in _PROFILE.entity_types
                            if et.type == entity.get("type", "")] or None

        # 单个实体链接失败（如向量服务暂不可用）跳过，不中断检索管线
        started = _now()
        try:
            result = link_entity(
                entity_text=entity.get("value", ""),
                candidate_labels=candidate_labels,
                threshold=threshold,
            )
        except Exception as e:
            logger.warning(
                "[entity_linker] 单实体链接失败（跳过）: %s: %s", entity.get("value"),
                f"{type(e).__name__}: {e}",
            )
            result = None
        elapsed_ms = (_now() - started) * 1000

        # 单实体耗时异常高 = 底层依赖在重试 (Neo4j 不可达时本机实测 24~30s)。
        # 正常链路是百毫秒级, 慢了 100 倍本身就是"依赖挂了"的证据, 值得打出来。
        if elapsed_ms > 5_000:
            logger.warning(
                "[entity_linker] 实体链接耗时异常 %.0fms (阈值 %.0fms), 疑似依赖不可达: %s",
                elapsed_ms, 5_000, entity.get("value"),
            )

        if result is None:
            failed.append(str(entity.get("value", "")))

        linked_entity = {
            **entity,
            "canonical": result["name"] if result else entity.get("value", ""),
            # label 必须传播——下游 graph_rag 用它决定查哪类节点
            "label": result["label"] if result else entity.get("type", "Product"),
            "linked": result is not None,
            "score": result.get("score", 0) if result else 0,
        }
        linked.append(linked_entity)

    # 整批汇总: 全部未链接成功几乎不可能是正常的, 通常意味着 ChromaDB/Neo4j 故障,
    # 此时图谱检索已静默退化为纯向量检索 —— 质量下降但接口照常返回, 不打出来就没人知道。
    if entities and len(failed) == len(entities):
        logger.warning(
            "[entity_linker] 全部 %d 个实体均未链接成功, 图谱检索疑似已降级: %s",
            len(entities), failed,
        )

    return linked
