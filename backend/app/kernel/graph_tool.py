"""
================================================================
模块名: app/kernel/graph_tool.py
作用: `graph_query` 工具的实现（图谱是**独立工具**，不融进 RRF）
================================================================
设计思路:
  1. ⭐ 规约决策 16：图谱**不再**参与 RRF 融合。
     混进 RRF 的后果是"模型想查关系"时拿到一堆语义相近的段落，
     而关系事实被稀释掉了。

  2. ⭐ 三步走：**生成 → 校验 → 只读执行**。
     Cypher 出错时把**错误与 schema 摘要**返回给模型，让它自己修正
     （而不是直接失败 —— 模型拿到错误信息后重写一次通常就好了）。

  3. ⭐ **标签白名单来自包**（`packs/<id>/kg/schema.yaml`），
     不是产品代码里的常量 —— 否则换垂类就得改代码（正是这次重构要消灭的）。

  4. ⭐ 图谱节点按包隔离（`n.pack_id = $pack_id`）。
================================================================
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from app.packs.models import Pack

logger = logging.getLogger(__name__)

#: 从 Cypher 里取第一个节点别名（`MATCH (n:Label)` → `n`）。
_ALIAS_PATTERN = re.compile(r"MATCH\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)")


def load_kg_schema(pack: Pack) -> dict:
    """读包里的图谱 schema（节点标签 / 关系类型）。"""
    if not pack.knowledge.graph_schema:
        return {"node_labels": {}, "relations": []}
    path = Path(pack.root) / pack.knowledge.graph_schema
    if not path.exists():
        return {"node_labels": {}, "relations": []}
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as e:  # noqa: BLE001
        logger.warning("[kernel.graph] 读包图谱 schema 失败: %s: %s", type(e).__name__, e)
        return {"node_labels": {}, "relations": []}
    return {
        "node_labels": data.get("node_labels") or {},
        "relations": list(data.get("relations") or []),
    }


def schema_info(pack: Pack) -> str:
    """给 LLM 看的 schema 摘要。"""
    schema = load_kg_schema(pack)
    labels = schema["node_labels"]
    relations = schema["relations"]
    label_lines = "\n".join(f"- {k}（{v}）" for k, v in labels.items()) or "- （未声明）"
    rel_lines = "\n".join(f"- {r}" for r in relations) or "- （未声明）"
    return (
        f"节点标签:\n{label_lines}\n\n关系类型:\n{rel_lines}\n"
    )


def scope_cypher(cypher: str, alias: str = "") -> str:
    """给 Cypher 加上包过滤谓词。

    ⭐ 假设生成的 Cypher 形如 `MATCH (n:Label) [WHERE ...] RETURN ...`：
       谓词插在 RETURN 之前。**这不是通用 Cypher 改写器**，
       但它覆盖了本项目 Text2Cypher 的实际产出形态，
       而"猜测 WHERE 子句在哪里结束"是不可靠的。
    """
    if not alias:
        match = _ALIAS_PATTERN.search(cypher)
        if not match:
            return cypher
        alias = match.group(1)
    predicate = f"{alias}.pack_id = $pack_id"
    upper = cypher.upper()
    if " WHERE " in f" {upper} ":
        marker = upper.rfind("RETURN")
        if marker == -1:
            return cypher
        return cypher[:marker] + f" AND {predicate} " + cypher[marker:]
    marker = upper.rfind("RETURN")
    if marker == -1:
        return cypher
    return cypher[:marker] + f" WHERE {predicate} " + cypher[marker:]


def run_graph_query(question: str, *, pack: Pack) -> str:
    """执行一次图谱查询，返回给模型的文本。

    ⚠️ 失败**不抛**（返回可读的错误文本）——
       模型拿到错误与 schema 摘要后可以改写问题再试一次。
    """
    if not pack.graph_enabled:
        return "[图谱未启用] 当前领域包没有声明知识图谱，请用 knowledge_search 查文本资料。"

    try:
        from app.retrieval.text2cypher import generate_cypher, validate_cypher
        from app.utils.llm import get_llm

        schema = load_kg_schema(pack)
        allowed_labels = list(schema["node_labels"].keys())
        allowed_relations = list(schema["relations"])

        llm = get_llm()
        cypher = generate_cypher(llm, question, schema_info(pack))
        if not cypher or cypher.upper() == "NONE":
            return "[图谱查询] 无法把这个问题转成图谱查询，请改用 knowledge_search。"

        ok, error = validate_cypher(cypher, allowed_labels, allowed_relations)
        if not ok:
            return (
                f"[图谱校验失败] {error}\n"
                f"可用 schema:\n{schema_info(pack)}\n请修正后重新提问或改用 knowledge_search。"
            )

        scoped = scope_cypher(cypher)
        rows = _execute(scoped, pack.id)
        if not rows:
            return "[图谱查询] 没有命中任何实体。"
        return "[图谱结果]\n" + json.dumps(rows[:10], ensure_ascii=False, default=str)
    except Exception as e:  # noqa: BLE001
        logger.warning("[kernel.graph] 图谱查询失败: %s: %s", type(e).__name__, e)
        return f"[图谱错误] {type(e).__name__}: {e} —— 请改用 knowledge_search。"


def _execute(cypher: str, pack_id: str) -> list[dict]:
    """只读执行（带包参数）。"""
    from app.kg.queries import get_neo4j_driver
    from app.retrieval.text2cypher import execute_readonly_cypher

    driver = get_neo4j_driver()
    return execute_readonly_cypher(driver, cypher, {"pack_id": pack_id})
