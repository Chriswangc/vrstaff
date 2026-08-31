"""
================================================================
模块名: schema.py
作用: Neo4j 知识图谱 Schema 定义

设计思路:
  1. 为什么把 Schema 定义集中在一个文件？
     → 单一真相源，建图脚本和查询模块都引用同一份 Schema，
        避免节点类型和关系类型散落各处导致不一致
  2. 为什么用常量类而不是直接写字符串？
     → 类型安全 + IDE 自动补全 + 避免拼写错误
================================================================
"""


class NodeLabel:
    """
    节点类型常量
    
    在 Cypher 查询中使用: MATCH (n:Product) WHERE n.name = '康宁终身重大疾病保险' RETURN n
    在 Python 驱动中使用: NodeLabel.PRODUCT
    """
    PRODUCT = "Product"           # 产品/服务
    FEATURE = "Feature"           # 功能模块
    FAQ = "FAQ"                   # 常见问题
    ERROR_CODE = "ErrorCode"      # 错误码
    POLICY = "Policy"             # 政策条款
    DEPARTMENT = "Department"     # 部门
    RESTRICTION = "Restriction"   # 限制条件
    PRICE_PLAN = "PricePlan"      # 定价方案


class RelationType:
    """
    关系类型常量
    
    命名规范: 动词大写 + 下划线分隔
    方向: (A)-[:RELATION]->(B) 表示 A 到 B 的关系
    """
    HAS_FEATURE = "HAS_FEATURE"           # Product → Feature
    HAS_FAQ = "HAS_FAQ"                   # Product → FAQ
    HAS_RESTRICTION = "HAS_RESTRICTION"   # Product → Restriction
    HAS_PLAN = "HAS_PLAN"                 # Product → PricePlan
    CAUSES_ERROR = "CAUSES_ERROR"         # Feature → ErrorCode
    RESOLVES = "RESOLVES"                 # ErrorCode → FAQ
    RELATES_TO = "RELATES_TO"             # FAQ → FAQ
    GOVERNS = "GOVERNS"                   # Policy → Product
    APPLIES_TO = "APPLIES_TO"             # Policy → Feature
    HANDLES = "HANDLES"                   # Department → FAQ
    RECOMMENDS = "RECOMMENDS"             # FAQ → Department
    REQUIRES = "REQUIRES"                 # Feature → Feature


# 所有节点标签列表（用于建图脚本遍历）
ALL_NODE_LABELS = [
    NodeLabel.PRODUCT,
    NodeLabel.FEATURE,
    NodeLabel.FAQ,
    NodeLabel.ERROR_CODE,
    NodeLabel.POLICY,
    NodeLabel.DEPARTMENT,
    NodeLabel.RESTRICTION,
    NodeLabel.PRICE_PLAN,
]

# 所有关系类型列表
ALL_RELATION_TYPES = [
    RelationType.HAS_FEATURE,
    RelationType.HAS_FAQ,
    RelationType.HAS_RESTRICTION,
    RelationType.HAS_PLAN,
    RelationType.CAUSES_ERROR,
    RelationType.RESOLVES,
    RelationType.RELATES_TO,
    RelationType.GOVERNS,
    RelationType.APPLIES_TO,
    RelationType.HANDLES,
    RelationType.RECOMMENDS,
    RelationType.REQUIRES,
]