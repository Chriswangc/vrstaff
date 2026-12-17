"""
================================================================
模块名: entity_provenance.py
作用: 实体节点的「来源文档」维护 —— 存量回填 / 删除时摘除 / 孤儿清理
================================================================
设计思路 (2026-12-05 评审修复, P0: 私密文档的实体全员可见):
  1. 为什么实体要记 source_doc_ids?
     → 可见性谓词 (kg/queries._visibility_clause 与
       permissions/retrieval_filter.entity_node_visible) 靠它回答
       「这个实体来自哪些文档」。实体描述是 LLM 从**文档内容**里提炼的,
       文档无权 ⇒ 实体也无权。而此前**没有任何写入方**: 谓词读到恒为空,
       用户从私密文档里抽出的实体与描述全员可见, 还会经图谱召回进别人的 prompt。

  2. 为什么还要一个 ingest_created 标记?
     → 实体按 name+label MERGE —— 文档里的实体会与**同名种子节点**合并成一个节点
       (AGENTS.md 约定 #6)。种子的内容是公开的, 合并之后不能因为「被一份私密
       文档提到过」就对全员隐藏。标记回答的是「这个节点是不是导入建出来的」:
         导入建出                ⇒ 内容来自文档 ⇒ 按来源文档授权
         导入之前就存在 (种子等) ⇒ 始终可见, 来源只作溯源记录
       删除文档时同一个标记还决定处置: 导入建出的实体没有剩余来源 ⇒ 删;
       更早就存在的节点 ⇒ 只把来源复位, 节点本身留着。

  3. 为什么存量数据要回填, 且能安全地回填?
     → 修复上线时图里已有存量实体 (无来源、无标记)。来源事实一直都在:
       MENTIONS 边 (Document → 实体) 从第一版导入就在写, 回填只是把事实抄成
       谓词读的形态。「出身」判定不依赖种子数据内容, 只看属性集:
         导入侧有史以来只给实体写过 name + description (git 历史可查),
         而 builder 写的每个种子节点都带自有属性 (status / answer / tier ...)
       ⇒ 「被文档提到」+「除 name/description 外没有任何属性」= 导入建出来的。
       与种子同名合并过的节点带着种子属性, 不会被误判成导入建出的。

  ⚠️ 已知边界 (回填只处理有 MENTIONS 边的节点 —— 那是唯一可靠的证据):
     · 修复**之前**就已删除文档的存量实体: 没有边可查 ⇒ 无法与种子区分 ⇒ 维持
       修复前行为 (可见)。彻底清除的办法是图谱全量重建 (清库 → seed → 重新导入)。
     · 文档抽取出的**关系**没有记来源 (MERGE 在两个实体之间, 无 provenance),
       删除文档后关系仍在。关系只泄露结构 (谁连谁), 不带文档正文。
================================================================
"""

from __future__ import annotations

import logging
import threading
import time

from neo4j import Driver

from app.knowledge.kg.queries import get_neo4j_driver

logger = logging.getLogger(__name__)

# 导入侧写给实体的全部属性。回填的出身判定与它对齐: 集合之外还有属性的节点,
# 一定不是 (只靠) 导入建出来的。
INGEST_ONLY_KEYS = frozenset({"name", "description", "source_doc_ids", "ingest_created"})

_BACKFILL_CYPHER = """
    MATCH (d:Document)-[:MENTIONS]->(n)
    WHERE n.source_doc_ids IS NULL AND NOT 'Document' IN labels(n)
    WITH n, collect(DISTINCT d.doc_id) AS ids,
         ALL(k IN keys(n) WHERE k IN ['name', 'description']) AS ingest_made
    SET n.source_doc_ids = ids
    SET CASE WHEN ingest_made THEN n END.ingest_created = true
    RETURN count(n) AS filled, sum(CASE WHEN ingest_made THEN 1 ELSE 0 END) AS stamped
"""

# 一条语句做完三件事 (原子; 只碰来源里带着这份文档的节点):
#   ① 摘掉这份文档  ② 被摘空的节点按出身分流  ③ 导入建出的孤儿连同关系删除
# 被摘空的两类节点处置不同 (见模块 docstring 第 2 条):
#   导入建出的 ⇒ 删 (它的全部内容都来自已删除的文档);
#   更早就存在的 ⇒ 来源复位成「从未被提到」, 节点留着 (种子的内容不属于任何文档)。
_DETACH_CYPHER = """
    MATCH (n) WHERE $doc_id IN coalesce(n.source_doc_ids, [])
    SET n.source_doc_ids = [x IN n.source_doc_ids WHERE x <> $doc_id]
    WITH n, size(n.source_doc_ids) AS remaining, coalesce(n.ingest_created, false) AS ingest_made
    WHERE remaining = 0
    SET n.source_doc_ids = CASE WHEN ingest_made THEN n.source_doc_ids ELSE null END
    WITH n WHERE ingest_made
    DETACH DELETE n
    RETURN count(n) AS deleted
"""

_backfill_lock = threading.Lock()
# 进程级状态: "pending" = 本进程还没成功回填过; "done" = 已回填 (幂等, 之后不再发查询)。
_backfill_state = "pending"


def backfill_entity_source_doc_ids(driver: Driver | None = None) -> tuple[int, int]:
    """给存量实体补 `source_doc_ids` (来源取自已有的 MENTIONS 边)。幂等。

    返回 (补了来源的节点数, 其中被判定为导入建出并打上标记的节点数)。
    只补 `source_doc_ids IS NULL` 的节点 —— 已有值不动 (删除文档时收缩过的列表
    不会被重新撑开, 那时 MENTIONS 边也已随 Document 节点删除)。

    driver: 调用方已经握有驱动时传入 (单例, 不在这里 close)。
    """
    driver = driver or get_neo4j_driver()
    with driver.session() as session:
        record = session.run(_BACKFILL_CYPHER).single()
    if not record:
        return 0, 0
    return int(record["filled"] or 0), int(record["stamped"] or 0)


def ensure_entity_sources_backfilled(
    driver: Driver | None = None, attempts: int = 1, delay: float = 0.0,
) -> bool:
    """每个进程成功回填一次 (幂等; 已回填则直接返回, 不发查询)。

    返回当前是否处于「已回填」。失败只记日志并返回 False —— 状态留在 pending,
    下一次调用会再试; 调用方按自己的节奏决定重试次数 (启动线程多重试几次,
    删除文档的路径上试一次就够: Neo4j 真不通时后面的删除同样会失败并留日志)。

    ⚠️ 失败必须吭声, 而且要说清后果: 回填没做成时, 存量实体在图里仍没有来源,
      可见性谓词会把它们当成内置种子放行 —— 也就是本次要修的那个洞。把它记成
      一句 "backfill failed" 会让排查的人以为只是一次维护任务没跑完。
    """
    global _backfill_state
    if _backfill_state == "done":
        return True
    with _backfill_lock:
        if _backfill_state == "done":
            return True
        total_attempts = max(1, attempts)
        attempt = 0
        while True:
            attempt += 1
            try:
                filled, stamped = backfill_entity_source_doc_ids(driver)
            except Exception as exc:  # noqa: BLE001 - 回填失败降级, 但必须留日志
                if attempt < total_attempts:
                    time.sleep(delay)
                    continue
                logger.warning(
                    "[kg] 存量实体 source_doc_ids 回填失败 (第 %d/%d 次): %s: %s —— "
                    "完成回填前, 修复上线前导入的文档所抽取的实体仍对所有用户可见",
                    attempt, total_attempts, type(exc).__name__, exc,
                )
                return False
            _backfill_state = "done"
            if filled or stamped:
                logger.info(
                    "[kg] 存量实体来源回填完成: 补来源 %d 个, 判定导入建出 %d 个",
                    filled, stamped,
                )
            return True


def detach_document_from_entities(doc_id: str, driver: Driver | None = None) -> int:
    """删除文档时维护实体来源, 返回被一并删除的实体数。

    只认「来源里带着这份文档」的节点 (按属性匹配, 不依赖 MENTIONS 边) ——
    所以调用方必须**先**调本函数、**后** DETACH DELETE Document 节点: 反过来也
    能跑 (边删了属性还在), 但一旦将来有人改成按边匹配, 顺序反了就静默空转。

    ⚠️ 只对**已回填**的图起作用: 修复上线前导入的文档, 其实体可能还没有来源属性,
      这里按属性匹配就找不到它们。调用方负责先 ensure_entity_sources_backfilled。
    """
    driver = driver or get_neo4j_driver()
    with driver.session() as session:
        record = session.run(_DETACH_CYPHER, doc_id=doc_id).single()
    return int(record["deleted"] or 0) if record else 0
