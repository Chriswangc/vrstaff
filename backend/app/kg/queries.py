"""
================================================================
模块名: queries.py
作用: Neo4j Cypher 查询模板

设计思路:
  1. 为什么预定义查询模板？
     → 避免在业务代码中拼接 Cypher 字符串，集中管理，便于维护
     → 模板化查询通过参数（$name）传入，防止 Cypher 注入
  2. 为什么驱动是单例？
     → Neo4j Driver 内置连接池，创建成本高（握手、路由表）
     → 检索路径每次请求都要查图，反复建连/销毁是巨大浪费
     → 进程生命周期内复用一个驱动实例即可
  3. 为什么只读查询？
     → 知识图谱在运行时只读，写入由建图脚本完成
================================================================
"""

from neo4j import GraphDatabase, Driver
from app.config import settings


# ============================================================
# 驱动单例
# ============================================================

_driver: Driver | None = None


def get_neo4j_driver() -> Driver:
    """
    获取 Neo4j 驱动单例

    Driver 是线程安全的，内部维护连接池。
    全局只创建一次，进程退出时自动释放（无需手动 close）。
    """
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(
            settings.NEO4J_URI,
            auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD),
        )
    return _driver


def close_driver():
    """显式关闭驱动（仅测试/脚本场景使用，Web 服务不需要）"""
    global _driver
    if _driver is not None:
        _driver.close()
        _driver = None


# ============================================================
# 实体查询
# ============================================================

def get_entity_by_name(driver: Driver, label: str, name: str) -> dict | None:
    """
    按名称精确查询实体

    参数:
        driver: Neo4j 驱动
        label: 节点类型（如 "Product", "FAQ"）
        name: 实体名称

    返回:
        实体属性字典，不存在返回 None
    """
    with driver.session() as session:
        result = session.run(
            f"MATCH (n:{label} {{name: $name}}) RETURN n",
            name=name,
        )
        record = result.single()
        return dict(record["n"]) if record else None


def get_entity_neighbors(
    driver: Driver,
    label: str,
    name: str,
    rel_types: list[str] = None,
    direction: str = "outgoing",
    limit: int = 10,
) -> list[dict]:
    """
    查询实体的邻居节点 — GraphRAG 图谱路径的核心查询

    参数:
        driver: Neo4j 驱动
        label: 起始节点类型
        name: 起始节点名称
        rel_types: 关系类型过滤（可选），如 ["HAS_FEATURE", "HAS_FAQ"]
        direction: "outgoing" | "incoming" | "both"
        limit: 返回数量限制

    返回:
        [{"node": {...}, "relationship": "HAS_FEATURE"}, ...]
    """
    # 构建方向子句
    if direction == "outgoing":
        pattern = f"(a:{label} {{name: $name}})-[r]->(b)"
    elif direction == "incoming":
        pattern = f"(a:{label} {{name: $name}})<-[r]-(b)"
    else:
        pattern = f"(a:{label} {{name: $name}})-[r]-(b)"

    # 构建关系类型过滤
    # 注意: 每个类型单独引号包裹后再拼接，避免把分隔符混进类型名
    rel_filter = ""
    if rel_types:
        quoted = ", ".join(f"'{rt}'" for rt in rel_types)
        rel_filter = f"WHERE type(r) IN [{quoted}]"

    query = f"""
        MATCH {pattern}
        {rel_filter}
        RETURN b, type(r) as relationship
        LIMIT {limit}
    """

    with driver.session() as session:
        result = session.run(query, name=name)
        return [
            {"node": dict(record["b"]), "relationship": record["relationship"]}
            for record in result
        ]


def search_entities(
    driver: Driver,
    labels: list[str],
    keyword: str,
    limit: int = 5,
) -> list[dict]:
    """
    模糊搜索实体（按 name 包含关键词）

    用于 Entity Linking 失败时的降级策略

    参数:
        labels: 搜索的节点类型列表
        keyword: 搜索关键词
    """
    if not labels:
        return []

    label_filter = " OR ".join([
        f"n:{label}" for label in labels
    ])

    with driver.session() as session:
        result = session.run(
            f"""
            MATCH (n)
            WHERE ({label_filter})
              AND toLower(n.name) CONTAINS toLower($keyword)
            RETURN n, labels(n) as node_labels
            LIMIT {limit}
            """,
            keyword=keyword,
        )
        return [
            {"node": dict(record["n"]), "labels": record["node_labels"]}
            for record in result
        ]


def get_full_graph_context(
    driver: Driver,
    entity_name: str,
    entity_label: str,
    max_depth: int = 2,
) -> dict:
    """
    获取实体的完整图谱上下文（预留：多跳推理场景使用）

    从实体出发扩展 1-2 跳关系，构建子图作为 LLM 上下文。

    注意: neo4j 驱动中关系类型用 rel.type 获取
    （type(rel) 是 Python 的内置函数，返回的是对象的类名 "Relationship"）
    """
    with driver.session() as session:
        result = session.run(
            f"""
            MATCH path = (a {{name: $name}})-[*1..{max_depth}]-(b)
            RETURN path
            LIMIT 50
            """,
            name=entity_name,
        )

        nodes = set()
        relations = []

        for record in result:
            path = record["path"]
            for node in path.nodes:
                nodes.add(dict(node))
            for rel in path.relationships:
                relations.append({
                    "from": dict(rel.start_node).get("name", ""),
                    "type": rel.type,
                    "to": dict(rel.end_node).get("name", ""),
                })

        return {
            "entity": {"name": entity_name, "label": entity_label},
            "neighbors": list(nodes),
            "relations": relations,
            "path_count": len(relations),
        }


# ============================================================
# 图谱可视化查询
# ============================================================

def get_graph_for_visualization(limit: int = 300) -> dict:
    """
    获取全图数据（前端 G6 可视化用）

    返回:
        {
            "nodes": [{"id": elementId, "name", "label"}],
            "edges": [{"source": elementId, "target": elementId, "type"}],
            "stats": {"node_count", "edge_count"}
        }

    设计说明:
      - 节点 id 用 Neo4j elementId()（name 可能跨标签重复，elementId 唯一）
      - 节点上限 300 防止大图卡顿（demo 数据量 ~150 天然安全）
      - 同一对节点多种关系类型会产生多条边（G6 支持多边）
    """
    driver = get_neo4j_driver()
    with driver.session() as session:
        result = session.run(f"""
            MATCH (n)
            WITH n LIMIT {limit}
            OPTIONAL MATCH (n)-[r]->(m)
            RETURN elementId(n) AS src_id,
                   n.name AS src_name,
                   labels(n) AS src_labels,
                   elementId(m) AS dst_id,
                   type(r) AS rel_type
        """)

        nodes = {}
        edges = []

        for record in result:
            src_id = record["src_id"]
            if src_id not in nodes:
                labels = record["src_labels"] or []
                nodes[src_id] = {
                    "id": src_id,
                    "name": record["src_name"] or "(未命名)",
                    "label": labels[0] if labels else "Unknown",
                }

            dst_id = record["dst_id"]
            if dst_id is not None:
                # 目标节点补录（可能不在前 limit 个 src 中）
                if dst_id not in nodes:
                    dst_result = session.run(
                        "MATCH (m) WHERE elementId(m) = $eid "
                        "RETURN elementId(m) AS id, m.name AS name, labels(m) AS labels",
                        eid=dst_id,
                    ).single()
                    if dst_result:
                        labels = dst_result["labels"] or []
                        nodes[dst_id] = {
                            "id": dst_id,
                            "name": dst_result["name"] or "(未命名)",
                            "label": labels[0] if labels else "Unknown",
                        }
                edges.append({
                    "source": src_id,
                    "target": dst_id,
                    "type": record["rel_type"],
                })

        return {
            "nodes": list(nodes.values()),
            "edges": edges,
            "stats": {
                "node_count": len(nodes),
                "edge_count": len(edges),
            },
        }


def get_node_detail(element_id: str) -> dict | None:
    """
    获取节点详情 + 邻居（前端点击节点的 Drawer 展示用）

    返回:
        {"node": {属性}, "label", "neighbors": [{"name", "label", "relation", "direction"}]}
        不存在返回 None
    """
    driver = get_neo4j_driver()
    with driver.session() as session:
        record = session.run(
            "MATCH (n) WHERE elementId(n) = $eid "
            "RETURN n, labels(n) AS labels",
            eid=element_id,
        ).single()

        if not record:
            return None

        labels = record["labels"] or []
        node = dict(record["n"])

        # 邻居（双向：出边 + 入边）
        neighbors = []
        result = session.run(
            "MATCH (n)-[r]-(m) WHERE elementId(n) = $eid "
            "RETURN m.name AS name, labels(m) AS labels, type(r) AS rel, "
            "CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction "
            "LIMIT 50",
            eid=element_id,
        )
        for rec in result:
            n_labels = rec["labels"] or []
            neighbors.append({
                "name": rec["name"] or "(未命名)",
                "label": n_labels[0] if n_labels else "Unknown",
                "relation": rec["rel"],
                "direction": rec["direction"],
            })

        return {
            "node": node,
            "label": labels[0] if labels else "Unknown",
            "neighbors": neighbors,
        }