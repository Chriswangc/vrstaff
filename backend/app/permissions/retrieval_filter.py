"""
================================================================
检索阶段鉴权过滤 (ChromaDB where 下推 + Neo4j Cypher 下推 + 二次兜底)
对应规约: specs/auth-permissions-spec.md 第 2.3 / 2.4 节
================================================================
设计思路:
1. compute_permitted_doc_ids: 先在业务层聚合每个用户有权限的 doc_id 列表,
   后续检索用这个白名单下推到向量库/图谱——避免召回大量无权 chunk 再过滤。
   ⭐ 本模块只保留**生产实际调用**的三个函数:
   compute_permitted_doc_ids / entity_node_visible / filter_visible_nodes。

   where 构造与二次兜底校验**不在这里**, 已内联在 graph_rag.hybrid_retrieve。
   原因不是重复, 是内联版严格更强(曾存在 build_chroma_where_filter /
   secondary_validate_chunks 两个 test-only 死函数, 已删除):

     · build_chroma_where_filter 只返回 {"doc_id": {"$in": [...]}},
       内联版除同样的 where 外还有 `if not permitted_set: continue` 提前短路
       —— 空集根本不查库(更快, 且不依赖查询侧过滤是否生效)。
     · secondary_validate_chunks 按 c.get("doc_id") 过滤, **依赖 metadata**;
       内联版从恒存在的分块 id 字符串 rsplit("_chunk_", 1) 取 owner,
       **不依赖 metadata**。降级写入时 metadatas 可能缺失, 此时死函数拿到
       None → 有权访问的 chunk 被静默丢弃(假阴性), 内联版不受影响。

   ⚠️ 内联版有一处**刻意的不对称**, 不要"顺手统一":
     - 权限校验读 **id 字符串**(恒可靠) —— 权限判断必须基于一定存在的数据
     - 引用溯源读 **metadata**(可能缺失, 所以有 rsplit 兜底) —— 展示可降级
   把权限校验也改成读 metadata, 等于把假阴性缺陷重新引入。

2. ⚠️ 曾有的 build_neo4j_doc_where_clause / build_neo4j_entity_cypher 已删除(2026-09-30):
   它们**零生产调用方** —— 只有 tests/test_rbac.py 引用, 而那些测试断言的是
   两段**从不被执行**的 Cypher 字符串, 属于"绿灯、零覆盖"。真正的权限下推在
   kg/queries.py 与 graph_rag.py 里内联实现, 与这两个 helper 的字符串**按构造就不一致**:
   看着像"权限下推"的实现, 读的人却以为那是真正在跑的那份。删除测试结论 —
   删掉它们, 生产逐字节不变。
   若将来要把内联查询收敛成 helper, 应先让 kg/queries.py 真的消费它, 再补行为测试。
================================================================
"""

import json
from typing import Any

from app.permissions.checker import check_document_permission
from app.rbac import resolve_user_permissions


def compute_permitted_doc_ids(docs: list[dict[str, Any]], user: dict[str, Any]) -> list[str]:
    """对一批文档计算当前用户有权限访问的 doc_id 列表.

    ⭐ 权限在这里解析**一次**, 再逐文档传给 checker —— 否则文档一多就是
    N 次解析 (自定义角色 ⇒ N 次 DB 查询)。调用方若已经在 user dict 里带了
    permissions (请求入口算好的), 就直接用那份。

    ⚠️ 传给 checker 的是**解析结果本身**(哪怕是空集): 空集在这里是
    "确实没有权限"的最终答案, checker 不该再回头解析一遍。
    """
    perms = user.get("permissions")
    if perms is None:
        perms = resolve_user_permissions(user.get("roles", []))
    permitted: list[str] = []
    for doc in docs:
        allowed, _ = check_document_permission(doc, user, permissions=perms)
        if allowed:
            doc_id = doc.get("id") or doc.get("doc_id")
            if doc_id is not None:
                permitted.append(doc_id)
    return permitted



def _as_id_list(value: Any) -> list[str]:
    """
    把 source_doc_ids / read_deny_user 归一成 list。

    ⚠️ 两者都可能是 **JSON 字符串** 而不是 list —— Neo4j 属性只存标量,
    写入方序列化成了字符串。直接当 list 用会得到 "字符串里的字符列表"
    (`any(d in permitted for d in src)` 逐字符比对), 权限判定形同虚设。
    """
    if value is None:
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            # 不是合法 JSON 就按逗号分隔的裸串处理(比直接当 list 更安全)
            return [p.strip() for p in value.split(",") if p.strip()]
        return _as_id_list(parsed) if not isinstance(parsed, list) else parsed
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    return [str(value)]


def entity_node_visible(
    node: dict[str, Any],
    permitted_doc_ids: list[str] | None,
    user_id: str = "",
) -> bool:
    """
    判断一个**图谱实体/文档节点**是否可以进入检索结果。

    规则与 kg/queries.py::get_graph / get_node_detail 的既有口径保持一致
    (那两处已实装, 这里抽出来给检索层复用, 避免同一套规则写三遍):

      1. permitted_doc_ids is None → 未启用权限过滤, 放行
      2. 节点带 source_doc_ids(来自用户导入的文档) → 必须**至少命中一个**授权 doc
      3. 节点不带 source_doc_ids(内置种子数据: Product/Feature/ErrorCode)
         → 始终可见
      4. 黑名单: user_id ∈ read_deny_user → 无论哪条都拒绝

    ⚠️ 为什么必须在召回**后**再校验一次(而不是只靠 Cypher 下推):
       get_entity_neighbors 是 GraphRAG 的核心查询, 加上权限参数会改动它的
       签名并影响所有调用方。而 RAG 侧的向量路与 BM25 路**已经是**"下推 +
       业务层二次校验"的双保险结构 —— 图谱路对齐同一模式, 权限才是
       一致的, 而不是三路三种口径。

       下推减少召回量, 二次校验保证正确性; 少任何一层都不算完成。
    """
    if permitted_doc_ids is None:
        return True

    denied = _as_id_list(node.get("read_deny_user"))
    if user_id and user_id in denied:
        return False

    source_docs = _as_id_list(node.get("source_doc_ids"))
    if not source_docs:
        # 内置种子数据没有 source_doc_ids, 按既有口径始终可见
        return True

    permitted_set = set(permitted_doc_ids)
    return any(d in permitted_set for d in source_docs)


def filter_visible_nodes(
    nodes: list[dict[str, Any]],
    permitted_doc_ids: list[str] | None,
    user_id: str = "",
) -> list[dict[str, Any]]:
    """
    对图谱召回结果做权限二次校验, 返回可见节点。

    permitted_doc_ids 为空 list(用户对所有文档都无权)时, 只剩种子数据可见 ——
    这正是"空白名单 = 谁都看不到文档"的既有语义。
    """
    if permitted_doc_ids is None:
        return list(nodes)
    return [
        n for n in nodes
        if entity_node_visible(n, permitted_doc_ids, user_id)
    ]
