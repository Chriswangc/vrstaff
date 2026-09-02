"""
================================================================
模块名: graph.py
作用: 知识图谱可视化 API — 全图数据 + 节点详情

设计思路:
  1. 为什么单独一个 router？
     → 图谱可视化是独立功能域（不依赖对话管线）
  2. def 而非 async def：Neo4j 驱动是同步的，走线程池不阻塞事件循环
  3. 节点 id 用 Neo4j elementId（唯一），前端 G6 直接作为节点主键
================================================================
"""

from fastapi import APIRouter, HTTPException

from app.kg.queries import get_graph_for_visualization, get_node_detail


router = APIRouter(prefix="/api/graph", tags=["graph"])


@router.get("")
def get_graph():
    """
    获取全图数据（G6 可视化渲染用）

    返回:
        {"nodes": [{"id", "name", "label"}],
         "edges": [{"source", "target", "type"}],
         "stats": {"node_count", "edge_count"}}
    """
    try:
        return get_graph_for_visualization(limit=300)
    except Exception as e:
        # Neo4j 未启动等场景给前端可读的错误
        raise HTTPException(502, f"知识图谱查询失败: {type(e).__name__}")


@router.get("/node/{element_id}")
def get_node(element_id: str):
    """
    获取节点详情 + 邻居（前端点击节点 Drawer 展示用）

    返回:
        {"node": {...属性}, "label", "neighbors": [{"name", "label", "relation", "direction"}]}
    """
    result = get_node_detail(element_id)
    if not result:
        raise HTTPException(404, "节点不存在")
    return result