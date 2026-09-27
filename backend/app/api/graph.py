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

from fastapi import APIRouter, HTTPException, Depends

from app.kg.queries import get_graph_for_visualization, get_node_detail
from app.api.deps import get_current_user, UserContext
from app.permissions.retrieval_filter import compute_permitted_doc_ids


router = APIRouter(prefix="/api/graph", tags=["graph"])


def _get_user_permitted_doc_ids(user: UserContext) -> set[str]:
    """计算当前用户的 permitted_doc_ids (全量文档 → 过滤)."""
    from app.ingestion.ingest import list_documents as _list_docs
    all_docs = _list_docs()
    docs_for_perm = [
        {
            "id": d["id"],
            "author_id": d.get("author_id"),
            "team_id": d.get("team_id", "team_default"),
            "is_public": bool(d.get("is_public", 1)),
            "status": d.get("doc_status", "published"),
            "read_deny_user": _safe_json_list(d.get("read_deny_user", "[]")),
            "security_level": d.get("security_level", "public"),
        }
        for d in all_docs
    ]
    user_dict = {
        "id": user.id,
        "roles": list(user.roles),
        "team_id": user.team_id,
    }
    return set(compute_permitted_doc_ids(docs_for_perm, user_dict))


def _safe_json_list(s) -> list:
    import json as _json
    if not s:
        return []
    try:
        v = _json.loads(s)
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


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
         "stats": {"node_count", "edge_count"}}
    """
    try:
        permitted = _get_user_permitted_doc_ids(user)
        # 无权限时 permitted 为空, Neo4j 查询返回空 (不漏数据)
        result = get_graph_for_visualization(
            limit=300,
            # 三态: None=admin 不过滤 / []=无权限 (下游短路) / [...] =白名单
            permitted_doc_ids=list(permitted) if permitted is not None else None,
        )
        return result
    except Exception as e:
        # Neo4j 未启动等场景给前端可读的错误
        raise HTTPException(502, f"知识图谱查询失败: {type(e).__name__}")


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