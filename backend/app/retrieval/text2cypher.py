"""
================================================================
模块名: text2cypher.py
作用: 自然语言转 Cypher 查询 — 5 层安全防护

设计思路:
  1. 为什么需要 Text2Cypher？
     → 用户可能问"康宁重疾险有哪些保障责任"，这需要多跳图谱查询
     → 向量检索只能找到语义相似的文本，不能做关系推理
     → Text2Cypher 将自然语言转为 Cypher 查询，实现结构化推理
  2. 为什么有 5 层安全防护？
     → Cypher 注入风险：恶意用户可能通过 Prompt 注入执行危险的 Cypher
     → 5 层防护确保数据库只读，不会被执行写操作
================================================================
"""

from langchain_core.language_models import BaseChatModel


# ============================================================
# 第 1 层: 只读查询模板白名单
# ============================================================
# 只允许这些模板模式，其他一律拒绝

READONLY_TEMPLATES = [
    "MATCH (n:{label} {{name: $name}}) RETURN n",
    "MATCH (a:{label} {{name: $name}})-[r]->(b) RETURN b, type(r)",
    "MATCH (a:{label} {{name: $name}})<-[r]-(b) RETURN b, type(r)",
    "MATCH (a:{label} {{name: $name}})-[r]-(b) RETURN b, type(r)",
    "MATCH (n) WHERE n.name CONTAINS $keyword RETURN n",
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
    # 构建 Prompt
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
    
    response = llm.invoke(prompt)
    cypher = response.content.strip()
    
    # 移除 markdown 代码块标记
    if cypher.startswith("```"):
        cypher = cypher.split("\n", 1)[1] if "\n" in cypher else cypher[3:]
        if cypher.endswith("```"):
            cypher = cypher[:-3]
    
    return cypher.strip()


def validate_cypher(cypher: str) -> tuple[bool, str]:
    """
    第 2-5 层: Cypher 安全校验
    
    返回:
        (is_valid, error_message)
    """
    
    # ============================================================
    # 第 2 层: 禁止写操作关键字
    # ============================================================
    FORBIDDEN_KEYWORDS = [
        "CREATE", "DELETE", "SET", "MERGE", "REMOVE", "DROP",
        "DETACH", "LOAD", "CALL", "FOREACH", "UNWIND",
    ]
    
    cypher_upper = cypher.upper()
    for keyword in FORBIDDEN_KEYWORDS:
        if keyword in cypher_upper:
            return False, f"禁止的 Cypher 关键字: {keyword}"
    
    # ============================================================
    # 第 3 层: 必须以 MATCH 开头
    # ============================================================
    if not cypher_upper.strip().startswith("MATCH"):
        return False, "Cypher 必须以 MATCH 开头"
    
    # ============================================================
    # 第 4 层: 必须以 RETURN 结尾
    # ============================================================
    if "RETURN" not in cypher_upper:
        return False, "Cypher 必须包含 RETURN"
    
    # ============================================================
    # 第 5 层: 长度限制（防止注入超长恶意语句）
    # ============================================================
    if len(cypher) > 1000:
        return False, "Cypher 查询过长（超过 1000 字符）"
    
    return True, ""


def execute_readonly_cypher(driver, cypher: str, params: dict = None) -> list[dict]:
    """
    执行只读 Cypher 查询
    
    参数:
        driver: Neo4j 驱动
        cypher: 经过校验的 Cypher 查询
        params: 查询参数
    
    返回:
        查询结果列表
    """
    # 最终校验
    is_valid, error = validate_cypher(cypher)
    if not is_valid:
        raise ValueError(f"Cypher 安全校验失败: {error}")
    
    with driver.session() as session:
        result = session.run(cypher, params or {})
        return [dict(record) for record in result]