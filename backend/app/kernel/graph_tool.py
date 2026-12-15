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

#: 第一个 MATCH 子句（`MATCH` / `OPTIONAL MATCH`）。
_MATCH_PATTERN = re.compile(r"\b(?:OPTIONAL\s+)?MATCH\b", re.IGNORECASE)

#: ⭐ **子句边界**（Cypher 的顶层子句关键字）。
#:
#: 为什么需要它：包过滤谓词必须挂在**第一个 MATCH 的模式之后** ——
#: 挂在"最后一个 RETURN 之前"在**带 WITH 子句**的查询里会生成
#: `WITH … WHERE p.pack_id = $pack_id RETURN …` ⇒ **语法错**（Neo4j 报
#: `Invalid input 'WHERE'`）。
#: ⇒ 实测事故记录：`docs/baseline/slice1-implementation-status.md` §3.3。
_CLAUSE_BOUNDARY = re.compile(
    r"\b(?:WHERE|RETURN|WITH|UNWIND|ORDER\s+BY|SKIP|LIMIT|UNION|CALL|CREATE"
    r"|MERGE|SET|REMOVE|DELETE|DETACH\s+DELETE|OPTIONAL\s+MATCH|MATCH)\b",
    re.IGNORECASE,
)


def _mask_literals(cypher: str) -> str:
    """把字符串字面量（与反引号标识符）的内容换成**等长空格**。

    ⭐ 为什么需要：字面量里可以出现子句关键字 ——
       `MATCH (n {title:'RETURN me'})` ⇒ 不屏蔽就会把字面量里的
       `RETURN` 当成子句边界 ⇒ 谓词插到错误的位置。
    ⇒ 用**等长**替换是刻意的：后面所有下标都与原串**逐字对齐**。
    """
    out = list(cypher)
    i = 0
    n = len(cypher)
    quote: str | None = None
    while i < n:
        ch = cypher[i]
        if quote is not None:
            if ch == "\\":
                out[i] = " "
                if i + 1 < n:
                    out[i + 1] = " "
                i += 2
                continue
            if ch == quote:
                quote = None
            else:
                out[i] = " "
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out[i] = " "
        i += 1
    return "".join(out)


def _paren_depths(masked: str) -> list[int]:
    """每个字符位置的**括号深度**（该字符自身计入前的深度）。

    ⭐ 为什么需要：Cypher 的子句关键字可以出现在**嵌套表达式**里：
       `WHERE any(rel IN r WHERE type(rel) IN [...])` ——
       里层那个 `WHERE` **不是**子句边界，只是模式表达式的一部分。
       ⇒ 不看括号深度就会把包过滤谓词插到 `any(...)` **里面** ⇒
         生成 `any(rel IN r AND p.pack_id = $pack_id WHERE …)`
         ⇒ Neo4j 报 "Type mismatch: expected Boolean but was Relationship"。
       （实测事故：真模型档 2026-12-06 第 2 片日志里抓到。）
    """
    depths: list[int] = []
    depth = 0
    for ch in masked:
        depths.append(depth)
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
    return depths


def _find_clause_boundary(
    masked: str, depths: list[int], start: int
) -> re.Match[str] | None:
    """从 `start` 起找**顶层**（括号深度 0）的子句关键字。

    ⚠️ 必须看深度：嵌套表达式里的同名关键字**不是**子句边界。
    """
    for m in _CLAUSE_BOUNDARY.finditer(masked, start):
        if depths[m.start()] == 0:
            return m
    return None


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
    node_labels = data.get("node_labels") or {}
    if not isinstance(node_labels, dict):
        node_labels = {}
    # ⚠️ `relations` 写成**单个字符串**（`relations: HAS_FEATURE`）是合法的 YAML，
    #    但 `list("HAS_FEATURE")` 会把它**拆成字符** ⇒ 白名单变成 {"H","A",...}
    #    ⇒ 所有关系类型都被判「不在白名单」⇒ **关系一条也写不进去**。
    #    ⇒ 这里显式归一化成列表（单串 → 单元素列表，dict → 取键）。
    # ⭐⭐ **一个字符串里还可能有多个类型**（空格分隔）：
    #    真 IT 包写的正是 `relations: HAS_FEATURE HAS_FAQ HAS_RESTRICTION ...`
    #    （实测：那台真 Neo4j 上**每一条关系**都被判「不在白名单」⇒ 图谱里
    #    一个边也没有 ⇒ 多跳图谱路在生产上是**瞎的**）。
    #    ⇒ 单串按**空白**再切一刀（`split()`）⇒ 一个类型一个元素。
    relations = data.get("relations") or []
    if isinstance(relations, str):
        relations = relations.split()
    elif isinstance(relations, dict):
        relations = list(relations)
    return {
        "node_labels": node_labels,
        "relations": list(relations),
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


def _insert(cypher: str, pos: int, text: str) -> str:
    """在 `pos` 处插入 `text`，**空白只补不缺**（不产生双空格）。"""
    left, right = cypher[:pos], cypher[pos:]
    if left and not left[-1].isspace():
        left += " "
    if right and not right[0].isspace():
        right = " " + right
    return left + text + right


def scope_cypher(cypher: str, alias: str = "") -> str:
    """给 Cypher 加上包过滤谓词（`alias.pack_id = $pack_id`）。

    ⭐ **谓词挂在第一个 MATCH 的模式之后**（不是"最后一个 RETURN 之前"）：

      | 生成的 Cypher | 谓词插在哪 |
      |---|---|
      | `MATCH (n) RETURN n` | `MATCH (n) WHERE n.pack_id = $pack_id RETURN n` |
      | `MATCH (n) WHERE n.x=1 RETURN n` | `MATCH (n) WHERE n.x=1 AND n.pack_id = $pack_id RETURN n` |
      | `MATCH (n) WITH n RETURN n` | `MATCH (n) WHERE n.pack_id = $pack_id WITH n RETURN n` |

    ⚠️ 第三行是**实测修掉的 bug**：旧实现把谓词插在"最后一个 RETURN 之前"
      ⇒ 带 `WITH` 的查询变成 `WITH … WHERE … RETURN …` ⇒ Neo4j 语法错。

    ⚠️ 这**不是通用 Cypher 改写器**（本项目 Text2Cypher 的产出形态就这几种），
      但它至少要**语法正确** —— 一个语法错的查询连"查不到东西"都算不上，
      它是在浪费模型的一次重试。
    """
    if not alias:
        match = _ALIAS_PATTERN.search(cypher)
        if not match:
            return cypher
        alias = match.group(1)
    predicate = f"{alias}.pack_id = $pack_id"

    masked = _mask_literals(cypher)
    depths = _paren_depths(masked)
    first_match = _MATCH_PATTERN.search(masked)
    if first_match is None:
        # 没有 MATCH ⇒ 不知道该把谓词挂在哪 ⇒ **原样返回**（不瞎猜）
        return cypher

    # 第一个 MATCH 子句在哪里结束（下一个**顶层**子句关键字）
    boundary = _find_clause_boundary(masked, depths, first_match.end())
    if boundary is None:
        return _insert(cypher, len(cypher), f"WHERE {predicate}")

    if boundary.group(0).upper() == "WHERE":
        # 已有 WHERE ⇒ 谓词并进那个 WHERE 子句（它的结束 = 下一个顶层子句关键字）
        end = _find_clause_boundary(masked, depths, boundary.end())
        pos = end.start() if end is not None else len(cypher)
        return _insert(cypher, pos, f"AND {predicate}")

    return _insert(cypher, boundary.start(), f"WHERE {predicate}")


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
        # ⭐ 2026-12-16 评审修复: 把**包**白名单一路透传给执行层的二次校验,
        #   否则二次校验用内置 IT 白名单 ⇒ 包 schema 合法的 Document 等必被拒。
        rows = _execute(
            scoped,
            pack.id,
            allowed_labels=allowed_labels,
            allowed_relations=allowed_relations,
        )
        if not rows:
            return "[图谱查询] 没有命中任何实体。"
        return "[图谱结果]\n" + json.dumps(rows[:10], ensure_ascii=False, default=str)
    except Exception as e:  # noqa: BLE001
        logger.warning("[kernel.graph] 图谱查询失败: %s: %s", type(e).__name__, e)
        return f"[图谱错误] {type(e).__name__}: {e} —— 请改用 knowledge_search。"


def _execute(
    cypher: str,
    pack_id: str,
    *,
    allowed_labels: list[str] | None = None,
    allowed_relations: list[str] | None = None,
) -> list[dict]:
    """只读执行（带包参数 + 包白名单透传）。"""
    from app.kg.queries import get_neo4j_driver
    from app.retrieval.text2cypher import execute_readonly_cypher

    driver = get_neo4j_driver()
    return execute_readonly_cypher(
        driver,
        cypher,
        {"pack_id": pack_id},
        allowed_labels=allowed_labels,
        allowed_relations=allowed_relations,
    )
