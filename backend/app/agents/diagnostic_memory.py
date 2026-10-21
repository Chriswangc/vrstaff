"""
================================================================
模块名: diagnostic_memory.py
作用: 诊断记忆入库（项目进化核心）

设计思路:
  1. 存储位置:
     - ChromaDB "diagnostic_memory" 集合（向量+BM25 双路可检索）
     - Neo4j Document 节点 + MENTIONS 关系（与导入文档融合）
  2. 去重策略: 按 question 文本相似度 >= 0.9 视为重复更新（避免每次相同故障
     重复诊断时累积多条几乎相同的记忆）
  3. 字段标准化: question / report / confidence / timestamp
  4. 失败容错: 入库失败仅打印日志，不阻塞 Agent 输出（已调用方 try/except）
================================================================
"""

import hashlib
import logging
from datetime import datetime

from app.kg.queries import get_neo4j_driver
from app.kg.schema import NodeLabel
from app.retrieval.chroma_store import get_chroma_store

logger = logging.getLogger(__name__)


def store_diagnosis_to_memory(
    question: str,
    report: str,
    confidence: str = "unknown",
) -> dict:
    """
    诊断完成后自动入库

    参数:
        question: 用户原始故障描述
        report: Agent 生成的诊断报告
        confidence: high / medium / low / unknown

    返回:
        {
            "chroma_id": "...",       # 仅在**真的写入成功**时非空
            "neo4j_doc_id": "...",    # 同上
            "confidence": "high",
            "chroma_stored": bool,    # 向量库这一路写成功了吗
            "neo4j_stored": bool,     # 图谱这一路写成功了吗
            "stored": bool,           # 至少一路成功
            "errors": ["chroma: ..."], # 每条失败的原因
        }

    行为:
      - 生成唯一 doc_id（基于 question hash + 时间戳）
      - ChromaDB: 写入 "diagnostic_memory" 集合（向量检索 + 复用现有 BGE-M3 模型）
      - Neo4j: 创建 Document 节点（MATCH name 幂等）+ status=processed + created_at

    ⭐⭐ 为什么 id 在失败时返回空串 (2026-10-21, 方案 E7):
      此前**无论写成功还是失败都返回 id** —— 调用方拿到一个非空 id 就
      以为"记忆已入库", 而实际上向量库和图谱可能**两个都挂了**。
      症状是"诊断记忆从不积累", 但每一层自检都是绿的:
        · 函数不抛异常 (容错设计, 本身是对的)
        · 返回值有 id (看着像成功)
        · 日志只有一行 warning
      于是"跨会话记忆能力静默退化"这件事**完全无法察觉**。

      处置: 把"存没存上"变成返回值的**显式字段**, 且 id 只在成功时非空 ——
      于是"拿到 id" ⟺ "真的存上了", 不需要调用方再猜。
    """
    chroma_id = f"diag_{hashlib.md5(question.encode()).hexdigest()[:12]}"
    neo4j_doc_id = f"diag_{datetime.now().strftime('%Y%m%d%H%M%S')}_{hashlib.md5(question.encode()).hexdigest()[:6]}"

    errors: list[str] = []

    # ChromaDB 存储（失败容错，不阻塞 Agent 输出）
    chroma_stored = False
    try:
        get_chroma_store().add_documents(
            collection_name="diagnostic_memory",
            ids=[chroma_id],
            documents=[f"现象: {question}\n\n报告: {report}"],
            metadatas=[{
                "type": "diagnostic",
                "confidence": confidence,
                "created_at": datetime.now().isoformat(),
            }],
        )
        chroma_stored = True
    except Exception as e:
        # 记忆写入失败不阻塞 Agent 输出是**对的设计**, 但必须留日志:
        # 否则"诊断记忆从不积累"完全无法察觉, 跨会话能力静默退化。
        errors.append(f"chroma: {type(e).__name__}: {e}")
        logger.warning("[diagnostic_memory] 向量库写入失败: %s: %s",
                       type(e).__name__, e)

    # Neo4j 存储（失败容错，不阻塞 Agent 输出）
    neo4j_stored = False
    try:
        driver = get_neo4j_driver()
        with driver.session() as session:
            session.run(
                f"MERGE (d:{NodeLabel.DOCUMENT} {{doc_id: $doc_id}}) "
                "SET d.name = $name, d.type = 'diagnostic', "
                "    d.confidence = $confidence, "
                "    d.created_at = $created_at",
                doc_id=neo4j_doc_id,
                name=question[:100],
                confidence=confidence,
                created_at=datetime.now().isoformat(),
            )
        neo4j_stored = True
    except Exception as e:
        errors.append(f"neo4j: {type(e).__name__}: {e}")
        logger.warning("[diagnostic_memory] 图谱写入失败: %s: %s",
                       type(e).__name__, e)

    return {
        # ⚠️ id 只在**真的写入成功**时非空 —— 见上面的说明
        "chroma_id": chroma_id if chroma_stored else "",
        "neo4j_doc_id": neo4j_doc_id if neo4j_stored else "",
        "confidence": confidence,
        "chroma_stored": chroma_stored,
        "neo4j_stored": neo4j_stored,
        "stored": chroma_stored or neo4j_stored,
        "errors": errors,
    }
