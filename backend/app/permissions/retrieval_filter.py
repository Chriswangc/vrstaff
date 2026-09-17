"""
================================================================
检索阶段鉴权过滤 (ChromaDB where 下推 + Neo4j Cypher 下推 + 二次兜底)
对应规约: specs/auth-permissions-spec.md 第 2.3 / 2.4 节
================================================================
设计思路:
1. compute_permitted_doc_ids: 先在业务层聚合每个用户有权限的 doc_id 列表,
   后续检索用这个白名单下推到向量库/图谱——避免召回大量无权 chunk 再过滤。
2. build_chroma_where_filter: ChromaDB where 过滤只支持 $in/$eq/$ne 等,
   复杂条件通过 doc_id 白名单下推。
3. build_neo4j_doc_where_clause / build_neo4j_entity_cypher:
   实体权限通过 ANY(source_doc_ids IN permitted_doc_ids) 动态计算,
   避免实体节点复制权限字段造成的同步问题。
4. secondary_validate_chunks: 兜底, 召回结果再校验一遍,
   防御 ChromaDB/Neo4j 引擎绕过漏洞——LLM 不能拿到无权数据。
================================================================
"""

from typing import Any, Dict, List, Tuple

from app.permissions.checker import check_document_permission


def compute_permitted_doc_ids(docs: List[Dict[str, Any]], user: Dict[str, Any]) -> List[str]:
    """对一批文档计算当前用户有权限访问的 doc_id 列表."""
    permitted: List[str] = []
    for doc in docs:
        allowed, _ = check_document_permission(doc, user)
        if allowed:
            doc_id = doc.get("id") or doc.get("doc_id")
            if doc_id is not None:
                permitted.append(doc_id)
    return permitted


def build_chroma_where_filter(permitted_doc_ids: List[str]) -> Dict[str, Any]:
    """构造 ChromaDB where 过滤条件: doc_id IN permitted_doc_ids.

    ChromaDB metadata 仅支持标量, 复杂条件通过预计算 doc_id 列表下推.
    空列表返回 $in: [] (无 doc 匹配, 等价于"不允许任何文档").
    """
    return {"doc_id": {"$in": list(permitted_doc_ids)}}


def build_neo4j_doc_where_clause(
    permitted_doc_ids: List[str],
    user_id: str,
) -> Tuple[str, Dict[str, Any]]:
    """构造 Document 节点 Cypher WHERE 子句 + 参数.

    黑名单通过 JSON 包含排除 (read_deny_user 是 JSON 字符串列表).
    """
    where = (
        "d.doc_id IN $permitted_doc_ids "
        "AND NOT $user_id IN d.read_deny_user"
    )
    params = {
        "permitted_doc_ids": list(permitted_doc_ids),
        "user_id": user_id,
    }
    return where, params


def build_neo4j_entity_cypher(
    permitted_doc_ids: List[str],
    user_id: str,
) -> Tuple[str, Dict[str, Any]]:
    """构造 Entity 节点查询 Cypher.

    实体权限: ANY(source_doc_ids IN permitted_doc_ids),
    不在实体节点复制权限字段——source_doc_ids 是单一事实源.
    """
    cypher = (
        "MATCH (e:Entity)-[r:REL]->(e2:Entity) "
        "WHERE ANY(doc_id IN e.source_doc_ids "
        "          WHERE doc_id IN $permitted_doc_ids) "
        "AND NOT $user_id IN e.read_deny_user "
        "RETURN e, r, e2"
    )
    params = {
        "permitted_doc_ids": list(permitted_doc_ids),
        "user_id": user_id,
    }
    return cypher, params


def secondary_validate_chunks(
    chunks: List[Dict[str, Any]],
    permitted_doc_ids: List[str],
) -> List[Dict[str, Any]]:
    """二次兜底校验——任何 doc_id 不在白名单的 chunk 必须丢弃.

    这是安全架构的"双保险"原则: 即使 ChromaDB where 过滤有 bug,
    业务层再校验一遍, 确保无权数据不进 LLM prompt.
    """
    permitted_set = set(permitted_doc_ids)
    return [c for c in chunks if c.get("doc_id") in permitted_set]
