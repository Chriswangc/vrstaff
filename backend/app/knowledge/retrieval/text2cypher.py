"""
================================================================
模块名: text2cypher.py
作用: 自然语言转 Cypher 查询 — 5 层安全防护

状态: 预留/教学模块 — 当前主管线未接入（business/knowledge/troubleshoot/claim
Agent 走 GraphRAG 双路检索，不走 Text2Cypher）。保留此模块供未来多跳查询场景
和作为 Text2Cypher 安全工程的参考实现。

设计思路:
  1. 为什么需要 Text2Cypher？
     → 用户可能问"支付网关有哪些功能模块"，这需要多跳图谱查询
     → 向量检索只能找到语义相似的文本，不能做关系推理
     → Text2Cypher 将自然语言转为 Cypher 查询，实现结构化推理
  2. 5 层安全防护:
     第 1 层: 节点标签白名单（只允许知识图谱中已定义的 8 种标签）
     第 2 层: 禁止写操作关键字（CREATE/DELETE/SET/MERGE/...）
     第 3 层: 必须以 MATCH 开头
     第 4 层: 必须包含 RETURN
     第 5 层: 长度限制（防止注入超长语句）
================================================================
"""

import re

from langchain_core.language_models import BaseChatModel

from app.knowledge.kg.schema import NodeLabel, RelationType
from app.utils.llm import chat_invoke

# ============================================================
# 第 1 层: 节点标签白名单 + 关系类型白名单
# ============================================================
# 生成 Cypher 时只能引用这些标签，防止恶意用户构造未知节点类型
ALLOWED_LABELS = [
    NodeLabel.PRODUCT, NodeLabel.FEATURE, NodeLabel.FAQ,
    NodeLabel.ERROR_CODE, NodeLabel.POLICY, NodeLabel.DEPARTMENT,
    NodeLabel.RESTRICTION, NodeLabel.PRICE_PLAN,
]

ALLOWED_RELATIONS = [
    RelationType.HAS_FEATURE, RelationType.HAS_FAQ, RelationType.HAS_RESTRICTION,
    RelationType.HAS_PLAN, RelationType.CAUSES_ERROR, RelationType.RESOLVES,
    RelationType.RELATES_TO, RelationType.GOVERNS, RelationType.APPLIES_TO,
    RelationType.HANDLES, RelationType.RECOMMENDS, RelationType.REQUIRES,
]


def generate_cypher(
    llm: BaseChatModel,
    question: str,
    schema_info: str,
) -> str:
    """
    将自然语言问题转为只读 Cypher 查询

    参数:
        llm: LLM 实例
        question: 用户自然语言问题
        schema_info: 知识图谱 Schema 描述（节点类型、关系类型）

    返回:
        Cypher 查询字符串
    """
    prompt = f"""你是一个 Neo4j Cypher 查询生成器。根据用户问题生成只读 Cypher 查询。

## 知识图谱 Schema
{schema_info}

## 规则
1. 只生成 MATCH ... RETURN 查询，禁止 CREATE/DELETE/SET/MERGE/REMOVE/DROP
2. 使用参数化查询，不要拼接用户输入
3. 查询限制返回 10 条结果
4. 如果不能生成有效查询，返回 "NONE"

## 用户问题
{question}

## 生成的 Cypher 查询（只输出查询语句，不要其他内容）"""

    response = chat_invoke(llm, prompt, node="text2cypher")
    cypher = response.content.strip()

    # 移除 markdown 代码块标记
    if cypher.startswith("```"):
        cypher = cypher.split("\n", 1)[1] if "\n" in cypher else cypher[3:]
        if cypher.endswith("```"):
            cypher = cypher[:-3]

    return cypher.strip()


def validate_cypher(
    cypher: str,
    allowed_labels: list[str] | None = None,
    allowed_relations: list[str] | None = None,
) -> tuple[bool, str]:
    """
    5 层 Cypher 安全校验

    参数:
        cypher: 待校验的 Cypher
        allowed_labels: 允许的节点标签白名单。**None = 用本模块的默认值**
            （IT 域的那套 —— 产品代码里的默认值只对 IT 域成立；
            换垂类的包应当传自己的标签集，见 `app/agent/kernel/graph_tool.py`）。
        allowed_relations: 允许的关系类型白名单（同样可覆盖）。

    返回:
        (is_valid, error_message)
    """

    # ============================================================
    # 第 1 层: 节点标签白名单（只允许已定义的标签）
    # ============================================================
    # 提取 Cypher 中所有 :Label 形式的标签引用
    label_pattern = re.compile(r':(\w+)')
    found_labels = set(label_pattern.findall(cypher))
    labels_allowed = set(allowed_labels) if allowed_labels is not None else set(ALLOWED_LABELS)
    relations_allowed = (
        set(allowed_relations) if allowed_relations is not None else set(ALLOWED_RELATIONS)
    )
    for label in found_labels:
        # 排除关系类型（在 [] 中的）和变量名
        if label not in labels_allowed and label not in relations_allowed:
            # 检查是否是已知的函数名（如 toLower, count 等）
            known_funcs = {"toLower", "toUpper", "count", "sum", "size",
                          "collect", "distinct", "type", "labels", "keys"}
            if label not in known_funcs:
                return False, f"未授权的节点标签或关系类型: {label}"

    # ============================================================
    # 第 2 层: 禁止写操作关键字
    # ============================================================
    FORBIDDEN_KEYWORDS = [
        "CREATE", "DELETE", "SET", "MERGE", "REMOVE", "DROP",
        "DETACH", "LOAD", "CALL", "FOREACH", "UNWIND",
    ]

    cypher_upper = cypher.upper()
    for keyword in FORBIDDEN_KEYWORDS:
        # ⭐ 2026-12-16 评审修复: 关键字按**词边界**匹配 —— 裸子串命中会把
        #   合法只读查询误杀: `created_at` 含 CREATE、`OFFSET` 含 SET 等。
        if re.search(rf"\b{keyword}\b", cypher_upper):
            return False, f"禁止的 Cypher 关键字: {keyword}"

    # ============================================================
    # 第 3 层: 必须以 MATCH 开头
    # ============================================================
    if not cypher_upper.strip().startswith("MATCH"):
        return False, "Cypher 必须以 MATCH 开头"

    # ============================================================
    # 第 4 层: 必须包含 RETURN
    # ============================================================
    if "RETURN" not in cypher_upper:
        return False, "Cypher 必须包含 RETURN"

    # ============================================================
    # 第 5 层: 长度限制（防止注入超长恶意语句）
    # ============================================================
    if len(cypher) > 1000:
        return False, "Cypher 查询过长（超过 1000 字符）"

    return True, ""


def execute_readonly_cypher(
    driver,
    cypher: str,
    params: dict | None = None,
    *,
    allowed_labels: list[str] | None = None,
    allowed_relations: list[str] | None = None,
) -> list[dict]:
    """
    执行只读 Cypher 查询

    参数:
        driver: Neo4j 驱动
        cypher: 经过校验的 Cypher 查询
        params: 查询参数
        allowed_labels / allowed_relations: **包**的标签/关系白名单 (透传给
            validate_cypher; None = 本模块内置默认)。
            ⭐ 2026-12-16 评审修复: 此前这里无参调 validate_cypher ⇒ 恒用内置
              IT 白名单二次校验 ⇒ 包 schema 里合法的 Document/MENTIONS 等标签
              关系必被拒 (graph_query 在上游用包白名单放过, 到这里必炸)。

    返回:
        查询结果列表
    """
    # 最终校验
    is_valid, error = validate_cypher(cypher, allowed_labels, allowed_relations)
    if not is_valid:
        raise ValueError(f"Cypher 安全校验失败: {error}")

    with driver.session() as session:
        result = session.run(cypher, params or {})
        return [dict(record) for record in result]
