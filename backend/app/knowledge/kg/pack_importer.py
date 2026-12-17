"""
================================================================
模块名: app/knowledge/kg/pack_importer.py
作用: 把**领域包的图谱种子**写进 Neo4j（**按包隔离**）
================================================================
为什么需要它（切片 2 · 规约决策 25/68）
----------------------------------------------------
  ⭐ 内核的 `graph_query` 工具**已经**按包过滤了（`n.pack_id = $pack_id`，
     见 `app/agent/kernel/graph_tool.py::scope_cypher`），
     但**没有任何东西把包里的图谱数据写进 Neo4j**：
     旧写入器（`app/knowledge/kg/builder.py`）写的是 `data/mock/*` 的模拟数据、
     **不带 pack_id** ⇒ 内核的包过滤谓词会把它们**全部过滤掉**
     ⇒ 「图谱路查不到东西」。

  ⇒ 本模块是「**按包写图谱**」的那一半：读包里的 `kg/seed.json`
    ⇒ 写节点（每个节点带 `pack_id`）⇒ 写关系（两端都限定同一个包）。

设计思路
--------
  1. ⭐ **真相源是包**（`packs/<id>/kg/seed.json`）——
     不是 `data/mock/`、不是 Python 常量。换垂类只改包，不改代码。

  2. ⭐ **白名单来自包的 schema**（`kg/schema.yaml`）：
     · 节点标签不在 `node_labels` 里 ⇒ **跳过**（不写未知标签）；
     · 关系类型不在 `relations` 里 ⇒ **跳过**。
     ⇒ 包不能往图里注入 schema 没声明的东西。

  3. ⭐ **幂等**：先删掉本包的旧节点（`DETACH DELETE`），再写 ⇒
     重跑得到同样的图；且**别的包的数据一点不动**（按 pack_id 删）。

  4. ⭐ **复合唯一约束** `(name, pack_id)`：
     旧的 `n.name IS UNIQUE`（`app/knowledge/kg/builder.py`）会让**两个包**里同名节点
     互相冲突 ⇒ 跨包切包时插不进去 ⇒ 这里建复合约束，
     并**尽力**丢掉旧的单列约束（拿不到约束名就跳过，不硬来）。

  5. ⚠️ **驱动可注入**（`driver=` 参数）⇒ 守卫能用假驱动测，
     不用真 Neo4j（真连不上时这块功能会**明确降级**，不是静默失败）。
================================================================
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class GraphImportReport:
    """一次图谱导入的账目（**可观测**：跳过多少、写了多少都要看得见）。"""

    pack_id: str = ""
    #: 是否真的写了（False = 跳过：没有种子 / 已经导过 / 驱动不可用）
    imported: bool = False
    node_count: int = 0
    relation_count: int = 0
    #: 被**跳过**的条目（标签/关系类型不在包 schema 白名单里等）
    skipped_nodes: list[str] = field(default_factory=list)
    skipped_relations: list[str] = field(default_factory=list)
    note: str = ""

    def summary(self) -> str:
        if not self.imported:
            return f"{self.pack_id}: 跳过图谱导入（{self.note or '无理由'}）"
        return (
            f"{self.pack_id}: 写入节点 {self.node_count} 个 / 关系 {self.relation_count} 条"
            + (f"，跳过 {len(self.skipped_nodes)} 节点 / {len(self.skipped_relations)} 关系" if (
                self.skipped_nodes or self.skipped_relations
            ) else "")
        )


def load_pack_seed(pack) -> dict:
    """读包的图谱种子（`{nodes: {Label: [...]}, relations: [...]}`）。

    ⚠️ 种子**不在**包里 ⇒ 返回空 dict（不是抛异常）——
       没声明种子的包就是「没有图谱数据」，不是「包坏了」。
    """
    seed_rel = getattr(pack.knowledge, "graph_seed", "") or ""
    if not seed_rel:
        return {}
    path = Path(pack.root) / seed_rel
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("[kg.pack_importer] 读包图谱种子失败: %s: %s", type(exc).__name__, exc)
        return {}
    return data if isinstance(data, dict) else {}


#: 节点**身份键**的候选顺序（按优先级）。
#:
#: ⭐ 为什么不止 `name`：IT 包的错误码节点用的是 `code` 键
#:    （`{"code": "ERR-SYS5001", ...}`）—— 旧写入器也是把 `code` 存进 `name`
#:    （`MERGE (n:ErrorCode {name: $code})`）⇒ 全图谱的节点身份键都是 `name`。
#:    ⇒ 这里按 `name → code → id` 依次取身份值，**统一写进 `name` 属性**。
#:    否则这 30 条错误码会被「缺 name」整批跳过 ⇒ 图谱里查不到错误码。
_IDENTITY_KEYS: tuple[str, ...] = ("name", "code", "id")


def _identity(row: dict) -> tuple[str, str]:
    """取节点的身份值（以及它是**从哪个键**取到的）。

    :return: `(身份值, 来源键)`；身份值为空串 ⇒ 这个节点没有身份（跳过）。
    """
    for key in _IDENTITY_KEYS:
        value = str(row.get(key) or "").strip()
        if value:
            return value, key
    return "", ""


def _allowed(pack) -> tuple[set[str], set[str]]:
    """包的图谱白名单（标签 / 关系类型）。"""
    from app.knowledge.kg.schema import load_kg_schema

    schema = load_kg_schema(pack)
    return set(schema["node_labels"].keys()), set(schema["relations"])


def _ensure_constraints(session, labels: list[str]) -> None:
    """建 **(name, pack_id)** 复合唯一约束，并尽力丢掉旧的单列约束。

    ⚠️ 旧的 `n.name IS UNIQUE` 会让**两个包**里同名节点互相冲突
    ⇒ 跨包切包时插不进去 ⇒ 这里建复合约束。
    拿不到旧约束的名字（Neo4j 自动命名）⇒ 用 `SHOW CONSTRAINTS` 找
    「单列 name」的约束再删；找不到就**跳过**（不硬来，不吞异常）。
    """
    for label in labels:
        try:
            session.run(
                f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) "
                "REQUIRE (n.name, n.pack_id) IS UNIQUE"
            )
        except Exception as exc:  # noqa: BLE001 - 约束建不了不该拖垮导入
            logger.warning("[kg.pack_importer] 建约束失败 (%s): %s: %s", label, type(exc).__name__, exc)

    try:
        # ⭐⭐ 列名**随 Neo4j 版本变**：4.x 是 `labels`，5.x 改成 **`labelsOrTypes`**
        #    （实测本项目的 neo4j:5.25-community 上 `YIELD labels` 直接语法错）。
        #    ⇒ 写死 `YIELD labels` ⇒ 语句报错 ⇒ 被下面 except 吞掉 ⇒
        #    **旧的单列约束永远删不掉** ⇒ 新写入的节点撞旧约束 ⇒
        #    整批节点 ConstraintError（真 Neo4j 上实测：300 个节点只写进 20 个）。
        #    ⇒ 用 `YIELD *`（两代都支持），列名从行里**兼容两种**取。
        # ⭐⭐ **先物化成列表再删**：在**同一个 session** 上边遍历结果边发新语句
        #    ⇒ 前一个结果会被作废 ⇒ 迭代中断 ⇒ 后面几条约束全漏（实测）。
        rows = list(session.run("SHOW CONSTRAINTS YIELD *"))
        for row in rows:
            labels_ = row.get("labelsOrTypes") or row.get("labels") or []
            props = row.get("properties") or []
            if props == ["name"] and labels_:
                # ⚠️⚠️ Cypher 里**没有** `DROP CONSTRAINT IF EXISTS`
                #    （真 Neo4j 5.25 实测：`Invalid input 'EXISTS'` ⇒ 整条语句语法错
                #      ⇒ 旧约束照样留着 ⇒ 这段清理**从来没生效过**）
                #    ⇒ 正确写法就是 `DROP CONSTRAINT <名字>`（约束名带反引号）。
                session.run(f"DROP CONSTRAINT `{row.get('name')}`")
    except Exception as exc:  # noqa: BLE001 - 老版本 Neo4j 可能不支持 SHOW
        logger.debug("[kg.pack_importer] 读约束列表失败（忽略）: %s: %s", type(exc).__name__, exc)


def import_pack_graph(pack, *, driver=None, force: bool = False) -> GraphImportReport:
    """把包的图谱种子写进 Neo4j（按包隔离）。

    :param pack: 当前激活的包
    :param driver: 可注入的 Neo4j 驱动（守卫用假驱动；默认取全局驱动）
    :param force: 已导过也重写（默认**跳过** ⇒ 启动期反复起不重复写）
    """
    report = GraphImportReport(pack_id=pack.id)
    seed = load_pack_seed(pack)
    if not seed:
        report.note = "包没有声明图谱种子"
        return report

    allowed_labels, allowed_relations = _allowed(pack)
    if not allowed_labels:
        report.note = "包没有声明图谱 schema（白名单为空）"
        return report

    if driver is None:
        from app.knowledge.kg.queries import get_neo4j_driver

        driver = get_neo4j_driver()

    nodes_by_label: dict[str, list[dict]] = dict(seed.get("nodes") or {})
    relations: list[dict] = list(seed.get("relations") or [])

    with driver.session() as session:
        _ensure_constraints(session, sorted(allowed_labels))

        # 幂等：默认**已经导过就跳过**（启动期反复起不必重写）
        if not force:
            try:
                existing = session.run(
                    "MATCH (n {pack_id: $pack_id}) RETURN count(n) AS c",
                    pack_id=pack.id,
                ).single()
                if existing and int(existing.get("c") or 0) > 0:
                    report.note = "该包的图谱已存在（幂等跳过）"
                    report.imported = False
                    return report
            except Exception as exc:  # noqa: BLE001 - 查不到就当没导过
                logger.warning("[kg.pack_importer] 查已导入节点失败: %s: %s", type(exc).__name__, exc)

        # 只删**本包**的节点（别的包一点不动）
        try:
            session.run(
                "MATCH (n {pack_id: $pack_id}) DETACH DELETE n",
                pack_id=pack.id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[kg.pack_importer] 清理本包旧节点失败: %s: %s", type(exc).__name__, exc)

        # ---- 节点 ----
        for label, rows in nodes_by_label.items():
            if label not in allowed_labels:
                report.skipped_nodes.append(f"{label}(标签不在白名单)")
                continue
            for row in rows:
                identity, source_key = _identity(row)
                if not identity:
                    report.skipped_nodes.append(f"{label}(缺身份键)")
                    continue
                props = {
                    k: v
                    for k, v in row.items()
                    if k not in ("name", "pack_id") and v is not None
                }
                # 身份值统一写进 `name`（全图谱的身份键），来源键（如 `code`）**保留为属性**。
                if source_key != "name" and source_key not in props:
                    props[source_key] = identity
                try:
                    session.run(
                        f"MERGE (n:{label} {{name: $name, pack_id: $pack_id}}) "
                        "SET n += $props",
                        name=identity,
                        pack_id=pack.id,
                        props=props,
                    )
                    report.node_count += 1
                except Exception as exc:  # noqa: BLE001 - 单条失败不中断整批
                    logger.warning(
                        "[kg.pack_importer] 写节点失败 (%s/%s): %s: %s",
                        label,
                        identity,
                        type(exc).__name__,
                        exc,
                    )
                    report.skipped_nodes.append(f"{label}/{identity}")

        # ---- 关系 ----
        for rel in relations:
            rel_type = (rel.get("type") or "").strip()
            src = rel.get("from") or []
            dst = rel.get("to") or []
            if rel_type not in allowed_relations:
                report.skipped_relations.append(f"{rel_type}(类型不在白名单)")
                continue
            if len(src) != 2 or len(dst) != 2:
                report.skipped_relations.append(f"{rel_type}(端点格式不对)")
                continue
            from_label, from_name = src[0], src[1]
            to_label, to_name = dst[0], dst[1]
            if from_label not in allowed_labels or to_label not in allowed_labels:
                report.skipped_relations.append(f"{rel_type}(端点标签不在白名单)")
                continue
            try:
                session.run(
                    f"MATCH (a:{from_label} {{name: $from_name, pack_id: $pack_id}}) "
                    f"MATCH (b:{to_label} {{name: $to_name, pack_id: $pack_id}}) "
                    f"MERGE (a)-[:{rel_type}]->(b)",
                    from_name=from_name,
                    to_name=to_name,
                    pack_id=pack.id,
                )
                report.relation_count += 1
            except Exception as exc:  # noqa: BLE001 - 单条失败不中断整批
                logger.warning(
                    "[kg.pack_importer] 写关系失败 (%s): %s: %s",
                    rel_type,
                    type(exc).__name__,
                    exc,
                )
                report.skipped_relations.append(f"{rel_type}:{from_name}->{to_name}")

    report.imported = True
    report.note = ""
    return report
