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

from __future__ import annotations

import logging
from typing import Any

from neo4j import Driver, GraphDatabase

from app.config import settings
from app.permissions.retrieval_filter import entity_node_visible

logger = logging.getLogger(__name__)

# ============================================================
# 驱动单例
# ============================================================

_driver: Driver | None = None


# ---- 白名单 (P0-02: 防 Cypher label/rel_type 注入) ----
from app.knowledge.kg.schema import ALL_NODE_LABELS, ALL_RELATION_TYPES

# 可视化/查询允许的节点 label = 全部节点类型 + Document (文档节点)
ALL_VISUAL_LABELS = [*ALL_NODE_LABELS, "Document"]


def _validate_label(label: str) -> str:
    """校验节点 label 必须在白名单内 (防 Cypher 注入), 非法抛 ValueError"""
    if not label or label not in ALL_VISUAL_LABELS:
        raise ValueError(f"Invalid label: {label!r} — 必须是 {ALL_VISUAL_LABELS} 之一")
    return label


def _validate_rel_types(rel_types: list[str] | None) -> list[str] | None:
    """校验关系类型必须在白名单内, 非法抛 ValueError (None 表示不过滤, 允许)"""
    if rel_types is None:
        return None
    for rt in rel_types:
        if rt not in ALL_RELATION_TYPES:
            raise ValueError(
                f"Invalid relationship type: {rt!r} — 必须是 {ALL_RELATION_TYPES} 之一"
            )
    return rel_types


def get_neo4j_driver() -> Driver:
    """
    获取 Neo4j 驱动单例

    Driver 是线程安全的，内部维护连接池。
    全局只创建一次，进程退出时自动释放（无需手动 close）。
    """
    global _driver
    if _driver is None:
        # ⚠️ 超时必须显式配置: 驱动默认无超时, Neo4j 不可达时每实体重试
        #   24~30s (entity_linker docstring 实测), 故障场景请求路径被拖死。
        #   配了超时后连接失败秒级抛出, 走既有 linked=False 降级 (语义不变, 只是快了)。
        #
        # ⚠️ 这里**故意只配连接级超时**, 不配事务执行超时:
        #   `max_transaction_execution_time` 在本项目装的 neo4j 5.28.6 上根本不是
        #   合法配置项 —— 实测 `GraphDatabase.driver(..., max_transaction_execution_time=5)`
        #   直接抛 `ConfigurationError: Unexpected config keys`, 整个驱动建不起来,
        #   所有图谱调用全挂。加之前必须先在目标驱动版本上验证这个键存在。
        _driver = GraphDatabase.driver(
            settings.NEO4J_URI,
            auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD),
            connection_timeout=settings.NEO4J_CONNECTION_TIMEOUT,
            connection_acquisition_timeout=settings.NEO4J_CONNECTION_ACQUISITION_TIMEOUT,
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
    _validate_label(label)  # P0-02: 白名单校验前置 (防 Cypher 注入)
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
    rel_types: list[str] | None = None,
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
    _validate_label(label)  # P0-02: 白名单校验前置
    _validate_rel_types(rel_types)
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


def get_entity_neighbors_batch(
    driver: Driver,
    entities: list[dict],
    limit: int = 10,
    direction: str = "outgoing",
    permitted_doc_ids: list[str] | None = None,
    user_id: str | None = None,
) -> dict[str, list[dict]]:
    """
    批量查询实体邻居 — 按 label 分组, 每 label 一条 UNWIND 查询

    为什么按 label 分组: Neo4j 的 label 不能参数化 (P0-02 白名单校验后内插),
    没法把不同 label 的实体塞进同一条查询; 同 label 的实体用 UNWIND 一次
    带走 —— N 个实体通常集中在 1-2 个 label 上, 查询次数从 N 降到 label 数,
    图谱召回路不再为每个实体付一次完整往返。

    参数:
        entities: [{"label": ..., "canonical": ..., "linked": bool}, ...]
            linked=False / canonical 为空的条目被跳过
        limit: 每条查询的返回上限 (同一 label 的实体共享 limit×实体数 的预算)
        permitted_doc_ids / user_id: 传入 permitted_doc_ids 即启用**权限下推**
            (None = 不过滤)。两端都过滤, 用的是与图谱页同一个 _visibility_clause:
              · 起点实体 (a): ⭐ 2026-12-05 评审修复 —— 起点若是从私密文档抽出的
                实体, 它与公开种子节点的关系本身就是不该泄露的结构信息
                (用户知道名字就能问出"X 依赖哪些系统")。此前起点完全不设防:
                调用方只对**邻居**做二次校验, 那是过滤不掉起点的。
              · 邻居 (b): 下推减少召回量; 调用方 (graph_rag._recall_graph) 还会
                用 filter_visible_nodes 再校验一次 —— 两层, 少一层都不算完成。
            ⚠️ 起点只有下推这一层 (返回形状约定"与单实体版一致", 不能夹带起点属性
              给调用方做二次校验), 所以这条查询的权限参数由 visibility_params
              成对构造, 不给"少传一个"留机会。

    返回:
        {canonical_name: [{"node": {...}, "relationship": ...}, ...]}
        值的形状与逐个调 get_entity_neighbors 完全一致 (消费方零改动)
    """
    grouped: dict[str, list[str]] = {}
    for entity in entities:
        if not entity.get("linked"):
            continue
        name = entity.get("canonical")
        if not name:
            continue
        label = entity.get("label") or entity.get("type") or "Product"
        grouped.setdefault(label, []).append(name)

    out: dict[str, list[dict]] = {}
    if not grouped:
        return out

    if direction == "outgoing":
        pattern = "-[r]->(b)"
    elif direction == "incoming":
        pattern = "<-[r]-(b)"
    else:
        pattern = "-[r]-(b)"

    where_sql = ""
    extra_params: dict[str, Any] = {}
    if permitted_doc_ids is not None:
        where_sql = (
            " WHERE " + _visibility_clause("a").strip()
            + " AND " + _visibility_clause("b").strip()
        )
        extra_params = visibility_params(permitted_doc_ids, user_id)

    with driver.session() as session:
        for label, names in grouped.items():
            _validate_label(label)  # P0-02: 白名单校验前置, 批量也不豁免
            query = f"""
                UNWIND $names AS name
                MATCH (a:{label} {{name: name}}){pattern}
                {where_sql}
                RETURN name, b, type(r) as relationship
                LIMIT {limit * len(names)}
            """
            result = session.run(query, names=names, **extra_params)
            for record in result:
                out.setdefault(record["name"], []).append({
                    "node": dict(record["b"]),
                    "relationship": record["relationship"],
                })
    return out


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

    for _lb in labels:  # P0-02: 任一非法即拒
        _validate_label(_lb)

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
    _validate_label(entity_label)  # P0-02
    if not isinstance(max_depth, int) or max_depth < 1 or max_depth > 5:
        raise ValueError(f"Invalid max_depth: {max_depth!r} — 必须是 1~5 的整数")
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

def _not_denied_clause(var: str) -> str:
    """`var` 没把当前用户拉黑 (user_id 为空 = 没有可拉黑的人, 一律通过)。

    ⚠️ read_deny_user 在图里是 **JSON 字符串** (见 ingest._write_to_graph)。原来的写法
      `NOT $user_id IN {var}.read_deny_user` 对字符串**不报错、恒为 False**
      (Neo4j 5.25 实测) ⇒ 取反恒真 ⇒ Cypher 层的黑名单从来没生效过。
      字符串形态下改用「带引号的 id 是否是它的子串」判定 (JSON 数组元素总带引号);
      真列表形态仍走 IN; 属性为空 = 没拉黑任何人。
    ⚠️ 形态判定必须用 STARTS WITH: Neo4j 5.25 的 `valueType()` 返回的是
      `'STRING NOT NULL'` / `'LIST<STRING NOT NULL> NOT NULL'` (带约束后缀),
      写成 `= 'STRING'` 恒不成立 ⇒ 静默落回列表分支 (也就是失效的那个旧写法)。
      —— 这是把本子句放到真实实例上跑才暴露出来的, 单测的替身驱动发现不了。
    ⚠️ `$user_id IS NULL` 必须单独放行: `'"' + null + '"'` 是 null, `CONTAINS null`
      与 `IN null` 都返回 null, 整个谓词就成 null ⇒ WHERE 把这一行**全部过滤掉** ——
      表现为"没传 user_id 的调用方看不到任何带黑名单属性的文档"。那不是安全, 是故障。
    """
    return (
        f"($user_id IS NULL OR $user_id = '' "
        f"OR {var}.read_deny_user IS NULL "
        f"OR CASE WHEN valueType({var}.read_deny_user) STARTS WITH 'STRING' "
        f"THEN NOT {var}.read_deny_user CONTAINS ('\"' + $user_id + '\"') "
        f"ELSE NOT $user_id IN {var}.read_deny_user END)"
    )


def _visibility_clause(var: str) -> str:
    """节点可见性谓词 (src 与 dst **共用同一份**)。

    语义 (与 permissions/retrieval_filter.entity_node_visible 是同一张真值表;
    来源与出身的维护见 kg/entity_provenance.py):
      - Document 节点 → doc_id ∈ permitted 且没把当前用户拉黑
      - 其余节点 (实体), 先看**出身** (ingest_created: 是不是导入建出来的):
          · 不是导入建出的 (内置种子, 或与种子同名合并的节点) → 可见
          · 是导入建出的 → 至少一个来源文档 (source_doc_ids) ∈ permitted

    ⭐⭐ 2026-12-05 评审修复 (P0): 旧子句的第一个析取项是
      `NOT 'Document' IN labels(n)` —— 对**所有实体节点恒为真**, 后面带权限判断的
      分支对实体永远走不到 ⇒ 用户从私密文档里抽取出的实体与描述全员可见,
      还会经图谱召回进入别人的 prompt。而 source_doc_ids 此前**没有任何写入方**
      (导入侧 2026-12-05 起维护, 存量由 entity_provenance 启动时回填)。
      ⚠️ 空列表与「没有这个属性」必须分开: 旧 Python 判定用真值判断, [] 被当成
      内置种子放行。
    ⚠️ 为什么按出身分流、而不是"有来源就按来源授权": 实体按 name+label MERGE,
      文档里的实体会与**同名种子节点**合并。"有来源就授权"会让种子节点因为被一份
      私密文档提到过, 就对其他所有人消失 —— 那是把权限修在了不该修的地方。

    ⭐ 为什么抽成函数: 图里有**两种**节点查询 —— 主查询(MATCH n)与
      边的另一端(dst, MATCH m)。两份谓词一旦漂移, 就会出现
      "src 可见但 dst 无权"的旁路 —— 注释里写着"不允许旁路",
      实现却是"trust src 已过滤"(那是个明确的简化, 也是个洞)。
      单一真相源 + 同一个谓词 = 两端不可能不一致。
    """
    return f"""
        (
            ('Document' IN labels({var})
             AND {var}.doc_id IN $permitted_doc_ids
             AND {_not_denied_clause(var)})
            OR (
                NOT 'Document' IN labels({var})
                AND (
                    NOT coalesce({var}.ingest_created, false)
                    OR ANY(doc_id IN coalesce({var}.source_doc_ids, [])
                           WHERE doc_id IN $permitted_doc_ids)
                )
            )
        )
    """


def visibility_params(
    permitted_doc_ids: list[str], user_id: str | None,
) -> dict[str, Any]:
    """`_visibility_clause` 依赖的两个 Cypher 参数。

    ⭐ 可见性子句与它的参数必须**成对**出现: 少传 permitted_doc_ids, Cypher 直接
      报 ParameterMissing (响的故障); 少传/传错 user_id 则是上面 _not_denied_clause
      说的静默故障。集中在一处构造, 调用方就没有"忘了传"的机会。
    """
    return {"permitted_doc_ids": list(permitted_doc_ids), "user_id": user_id or ""}


def get_graph_for_visualization(
    limit: int = 300,
    permitted_doc_ids: list[str] | None = None,
    user_id: str | None = None,
) -> dict:
    """
    获取全图数据（前端 G6 可视化用）

    返回:
        {
            "nodes": [{"id": elementId, "name", "label"}],
            "edges": [{"source": elementId, "target": elementId, "type"}],
            "stats": {"node_count", "edge_count", "total_node_count", "truncated"}
        }

    ⭐⭐ stats 的四个数各是什么(2026-10-30 批次 8-N, G-19):
      · node_count        —— **实际加载出来**的节点数(含经边补录的 dst)
      · edge_count        —— 实际加载出来的边数
      · total_node_count  —— 可见节点的**真实总数**(与 node_count 同一个谓词);
                             算不出来时是 None(不是 0)
      · truncated         —— total_node_count > node_count, 即"有节点没加载";
                             算不出来时是 None
      ⚠ node_count **不是** total_node_count: 节点数超过 limit(300)时,
        前者是截断后的数。界面把它标成"全量"就是在撒谎(G-19)。

    设计说明:
      - 节点 id 用 Neo4j elementId()（name 可能跨标签重复，elementId 唯一）
      - 节点上限 300 防止大图卡顿（demo 数据量 ~150 天然安全）
      - 同一对节点多种关系类型会产生多条边（G6 支持多边）

    权限过滤 (⭐ SPEC 2.4, 2026-10-20 修正; 2026-12-05 评审修复 P0):
      判定规则只有一份, 见 _visibility_clause —— 这里只说三种入参下的**表现**:
      - permitted_doc_ids=None → 不过滤 (admin/系统路径)
      - permitted_doc_ids=[] → **只隐藏用户文档及导入建出的实体**, 内置种子图谱仍然可见
        ⚠️ 此前这里是"查询前短路返回空图" —— 那与本函数 docstring 承诺的
        "内置种子数据始终可见"**自相矛盾**: 零权限用户看到的图谱页完全是
        空白, 而真实 Neo4j 里有 193 个非 Document 节点躺在那儿。
        短路删掉后, 由**同一条**可见性谓词统一裁决:
          Document 节点 → doc_id IN [] → Cypher 里恒 false → 隐藏 (安全不变量不变)
          导入建出的实体 → 没有任何授权来源 → 隐藏
          内置种子 (含与种子同名合并的节点) → 照常返回
      - permitted_doc_ids=[d1,d2] → 只显示 doc_id IN (...) 的 Document 节点
        + 这些文档来源的、导入建出的实体 (ANY source_doc_ids IN permitted)
        + 内置种子数据 (Product/Feature/ErrorCode 等) 始终可见
      - user_id 用于黑名单排除 (read_deny_user)
        ⭐ 2026-12-05: 旧写法 `NOT $user_id IN n.read_deny_user` 对 JSON 字符串恒真
          (黑名单在 Cypher 层从未生效), 现由 _not_denied_clause 按字符串形态判定。
    """
    driver = get_neo4j_driver()
    with driver.session() as session:
        # 计算 Cypher WHERE 条件
        where_clauses = ["1=1"]
        params: dict = {"limit": limit}
        dst_where = "1=1"

        if permitted_doc_ids is not None:
            # ⚠️ 空列表也要**传下去**: `n.doc_id IN []` 在 Cypher 里恒为 false,
            #   这正是"零权限用户看不到任何 Document 节点"的实现方式。
            #   查询前的短路返回空图已被删除(见 docstring)。
            params.update(visibility_params(permitted_doc_ids, user_id))
            where_clauses.append(_visibility_clause("n"))
            # ⭐ dst 用**同一份**谓词 —— 边的另一端不能绕过 src 的过滤。
            dst_where = _visibility_clause("m")

        where_sql = " AND ".join(where_clauses)

        cypher = f"""
            MATCH (n)
            WHERE {where_sql}
            WITH n LIMIT $limit
            OPTIONAL MATCH (n)-[r]->(m)
            RETURN elementId(n) AS src_id,
                   n.name AS src_name,
                   labels(n) AS src_labels,
                   elementId(m) AS dst_id,
                   type(r) AS rel_type
        """
        result = session.run(cypher, **params)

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
                    # ⭐ 同样做权限过滤: dst 走**与 src 同一份**可见性谓词。
                    #   原实现是"trust src 已过滤" —— 那是个洞: 经 src 进来
                    #   但 dst 自己无权的节点会从边的另一端漏进来。
                    #   (零权限时尤其明显: src 是种子节点, dst 是用户文档的
                    #    Document 节点 → 不带谓词就会把无权文档的名字挂出来。)
                    dst_result = session.run(
                        "MATCH (m) WHERE elementId(m) = $eid AND "
                        + dst_where
                        + " RETURN elementId(m) AS id, m.name AS name, labels(m) AS labels",
                        eid=dst_id,
                        **{k: v for k, v in params.items() if k != "limit"},
                    ).single()
                    if dst_result:
                        labels = dst_result["labels"] or []
                        nodes[dst_id] = {
                            "id": dst_id,
                            "name": dst_result["name"] or "(未命名)",
                            "label": labels[0] if labels else "Unknown",
                        }
                # ⚠️ 2026-12-16 评审修复: 边**先暂存, 循环后按"两端节点都在
                #   nodes 里"过滤** —— dst 不可见时节点不会进 nodes, 此前这里
                #   无条件 append ⇒ 返回体带着指向隐藏节点的悬空边 (泄漏隐藏
                #   节点的 elementId 与关系类型)。不能在此处判死: dst 可能作为
                #   后续记录的 src 才被补录 (见上面 dst_result 分支)。
                edges.append({
                    "source": src_id,
                    "target": dst_id,
                    "type": record["rel_type"],
                })

        edges = [
            e for e in edges if e["source"] in nodes and e["target"] in nodes
        ]

        # ⭐⭐ G-19: 全图的**真实节点总数**(与上面同一个可见性谓词)。
        #
        # ⚠ 为什么单独一条查询而不是在主查询里一起数:
        #   主查询是 `WITH n LIMIT $limit` —— 它的行数**就是**被截断后的数。
        #   要拿到"全图有多少"就必须另跑一次不带 LIMIT 的 COUNT。
        #
        # ⚠ 为什么失败时是 None 而不是 0:
        #   0 会被界面读成"图谱是空的" —— 那正是"降级把故障伪装成正常"。
        #   None 的含义是"没算出来", 界面据此说"总数未知"。
        total_node_count: int | None = None
        try:
            count_params = {k: v for k, v in params.items() if k != "limit"}
            count_record = session.run(
                f"MATCH (n) WHERE {where_sql} RETURN count(n) AS total",  # noqa: S608
                **count_params,
            ).single()
            total_node_count = int(count_record["total"]) if count_record else 0
        except Exception as exc:  # noqa: BLE001 - 总数算不出来不该让整张图挂掉
            logger.warning(
                "[kg] 统计全图节点总数失败(降级为未知): %s: %s", type(exc).__name__, exc
            )

        return {
            "nodes": list(nodes.values()),
            "edges": edges,
            "stats": {
                # node_count = **实际加载出来的**节点数(含经边补录的 dst 节点)
                "node_count": len(nodes),
                "edge_count": len(edges),
                # ⭐⭐ G-19 (2026-10-30 批次 8-N): 全图的**真实节点总数**。
                #   界面曾把 node_count 标成"全量 N" —— 而 node_count 是
                #   **截断后**的数(limit=300): 节点超过 300 时那个数字是假的,
                #   而且假得毫无提示(读者无从判断自己看到的是不是全图)。
                #   ⚠ 算总数必须用**与上面同一个可见性谓词**: 换一套谓词
                #     就成了"两个口径互相顶替"(一个按权限过滤, 另一个不过滤)。
                #   ⚠ 总数算不出来时是 **None 而不是 0** —— 0 会被读成
                #     "图谱是空的", 而真相是"没算出来"。降级不能把故障伪装成正常。
                "total_node_count": total_node_count,
                # truncated = 有多少节点**没被加载**。None = 不知道(见上)。
                "truncated": (
                    total_node_count > len(nodes) if total_node_count is not None else None
                ),
            },
        }


def get_node_detail(
    element_id: str,
    permitted_doc_ids: list[str] | None = None,
    user_id: str | None = None,
) -> dict | None:
    """
    获取节点详情 + 邻居（前端点击节点的 Drawer 展示用）

    返回:
        {"node": {属性}, "label", "neighbors": [{"name", "label", "relation", "direction"}]}
        不存在返回 None

    权限过滤: 与 get_graph_for_visualization 同样的规则, 防止无权 Document
    节点的详情通过 Drawer 端点被旁路读取.

    ⭐ 2026-10-20: 去掉了"空 permitted → 直接返回 None"的查询前短路。
      短路会让零权限用户**连种子节点的详情都点不开** —— 而图谱页现在
      (按同一次决策) 会把种子图谱显示出来, 于是"看得见却点不开"。
      逐节点判定本来就够用, 判定规则只有一份 (见下)。

    ⭐⭐ 2026-12-05 评审修复 (P0): 这里原本内联着**第三份** Python 判定, 而且与
      Cypher 那份不一致 —— `elif record.get("source_doc_ids")` 对**空列表**不成立,
      被摘空来源的实体落不进任何分支, 直接放行。现在委托给
      retrieval_filter.entity_node_visible (与图谱召回的二次校验同一个函数),
      Python 侧只剩一份规则; Cypher 侧只剩 _visibility_clause 一份。
      两份之间的一致性由 tests/test_graph_path_permissions.py 守着。
    """
    driver = get_neo4j_driver()
    with driver.session() as session:
        # 先读节点元信息, 校验权限
        record = session.run(
            "MATCH (n) WHERE elementId(n) = $eid "
            "RETURN n, labels(n) AS labels",
            eid=element_id,
        ).single()

        if not record:
            return None

        labels = record["labels"] or []
        node = dict(record["n"])
        if permitted_doc_ids is not None and not entity_node_visible(
            node, permitted_doc_ids, user_id or "", labels=labels,
        ):
            return None

        # 邻居（双向：出边 + 入边）
        # ⭐⭐ 2026-10-31 批次 8-U:
        #   ① 可见性改走 _visibility_clause("m") —— 与 get_graph_for_visualization
        #      **同一个谓词**。此前这里是 Python 里另写的一套(而且没管
        #      read_deny_user) ⇒ 抽屉能看到主图谱里已被拉黑的文档。
        #      仓库自己的守卫写着"三处口径必须一致"(tests/test_graph_path_permissions.py)。
        #   ② 额外下发 neighbors_total —— 列表有 LIMIT 50, 而界面此前把
        #      len(neighbors) 当"关联节点总数" ⇒ 超过 50 条时那是一句假话。
        #      计数**同样**按可见性谓词过滤 ⇒ 与列表一个口径。
        neighbors: list[dict] = []
        where_clause = ""
        params: dict = {"eid": element_id}
        if permitted_doc_ids is not None:
            where_clause = " AND " + _visibility_clause("m").strip()
            params.update(visibility_params(permitted_doc_ids, user_id))
        result = session.run(
            "MATCH (n)-[r]-(m) WHERE elementId(n) = $eid"
            + where_clause
            + " RETURN m.name AS name, labels(m) AS labels, type(r) AS rel, "
            "       CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction "
            "LIMIT 50",
            **params,
        )
        for rec in result:
            n_labels = rec["labels"] or []
            neighbors.append({
                "name": rec["name"] or "(未命名)",
                "label": n_labels[0] if n_labels else "Unknown",
                "relation": rec["rel"],
                "direction": rec["direction"],
            })

        total_rec = session.run(
            "MATCH (n)-[r]-(m) WHERE elementId(n) = $eid"
            + where_clause
            + " RETURN count(m) AS total",
            **params,
        ).single()
        neighbors_total = int(total_rec["total"] or 0) if total_rec else 0

        return {
            "node": node,
            "label": labels[0] if labels else "Unknown",
            "neighbors": neighbors,
            # ⭐ 权限过滤后的**真实条数**(不限 50)。界面据此说
            #   「共 N 条」而不是把显示条数当总数。
            "neighbors_total": neighbors_total,
        }
