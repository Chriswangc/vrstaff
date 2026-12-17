"""
================================================================
模块名: graph.py
作用: 知识图谱可视化 API — 全图数据 + 节点详情 (已加 auth + 权限过滤)

设计思路:
  1. 为什么单独一个 router？
     → 图谱可视化是独立功能域（不依赖对话管线）
  2. def 而非 async def：Neo4j 驱动是同步的，走线程池不阻塞事件循环
  3. 节点 id 用 Neo4j elementId（唯一），前端 G6 直接作为节点主键
  4. 权限过滤 (⭐ SPEC 2.4):
     → 全图查询仅展示 permitted_doc_ids 内的 Document 节点 + 关联实体
     → Entity 通过 source_doc_ids 动态校验, 无权来源隐藏
================================================================
"""

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import UserContext, get_current_user
from app.knowledge.kg.queries import get_graph_for_visualization, get_node_detail
from app.permissions.retrieval_filter import compute_permitted_doc_ids
from app.permissions.row_adapter import to_checkable_doc
from app.permissions.user_dict import user_dict_for_permissions

router = APIRouter(prefix="/api/graph", tags=["graph"])


def _get_user_permitted_doc_ids(user: UserContext) -> set[str]:
    """计算当前用户的 permitted_doc_ids (全量文档 → 过滤)."""
    from app.knowledge.ingestion.ingest import list_documents as _list_docs
    all_docs = _list_docs()
    # 投影由 permissions.row_adapter 独占(ADR-0003)
    docs_for_perm = [
        to_checkable_doc(d, context="api/graph.py:docs_for_perm")
        for d in all_docs
    ]
    user_dict = user_dict_for_permissions(user)
    return set(compute_permitted_doc_ids(docs_for_perm, user_dict))


# ⚠️ 原来的 `_safe_json_list` 已删除: 它与 chat.py / documents.py 的两份实现
#   逐字相同, 5 份实现散在 API 层(其中两份还各有独立副本)。读取侧统一收进
#   permissions.row_adapter.parse_id_list —— 严格解析 + 非法值记 warning,
#   因为 read_deny_user 是**黑名单**, 解析失败返回 [] 等于"不拦任何人"。
#   见 docs/adr/0003-document-row-projection.md


@router.get("")
def get_graph(user: UserContext = Depends(get_current_user)):
    """
    获取全图数据 (G6 可视化渲染用, 仅展示用户有权访问的子图).

    过滤策略:
      1. Document 节点: doc_id IN permitted_doc_ids
      2. Entity 节点: ANY(source_doc_ids IN permitted_doc_ids)
      3. 系统种子数据 (Product/Feature/ErrorCode 等) 始终可见

    返回:
        {"nodes": [{"id", "name", "label"}],
         "edges": [{"source", "target", "type"}],
         "stats": {"node_count", "edge_count", "total_node_count", "truncated"}}

    ⚠ node_count 是**实际加载**的节点数, total_node_count 才是可见节点的
      真实总数 —— 界面不能用前者标"全量"(G-19)。
    """
    try:
        permitted = _get_user_permitted_doc_ids(user)
        # 无权限时 permitted 为空, Neo4j 查询返回空 (不漏数据)
        result = get_graph_for_visualization(
            limit=300,
            # ⚠️ 没有"三态"这回事, 曾经的注释写错了:
            #   _get_user_permitted_doc_ids 的返回类型是 set, **恒不为 None**,
            #   所以 else 分支不可达, admin 也**不会**在这里绕过权限 ——
            #   管理员走的是"集合里包含全部 doc_id"这条路径, 与其他人同一条。
            #   真正的空集合语义是"该用户对所有文档都无权" → 下游短路, 不漏数据。
            #   （下面的 `if ... is not None else None` 是这段死代码的遗留,
            #     行为上等价于 list(permitted), 暂不改动以免混入无关变更。）
            permitted_doc_ids=list(permitted) if permitted is not None else None,
        )
        return result
    except Exception as e:
        # Neo4j 未启动等场景给前端可读的错误
        raise HTTPException(502, f"知识图谱查询失败: {type(e).__name__}") from e


@router.get("/node/{element_id}")
def get_node(
    element_id: str,
    user: UserContext = Depends(get_current_user),
):
    """
    获取节点详情 + 邻居（前端点击节点 Drawer 展示用）.
    Document 节点: 仅当用户有权访问时返回; Entity 节点: 来源文档无权时隐藏.
    """
    permitted = _get_user_permitted_doc_ids(user)
    result = get_node_detail(
        element_id,
        permitted_doc_ids=list(permitted) if permitted is not None else None,
        user_id=user.id,
    )
    if not result:
        raise HTTPException(404, "节点不存在")
    return result
