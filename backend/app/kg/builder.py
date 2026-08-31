"""
================================================================
模块名: builder.py
作用: 知识图谱构建 — 创建 Schema 约束 + 导入模拟数据

设计思路:
  1. 为什么分两步（建 Schema + 导数据）？
     → 建 Schema 是结构定义（节点类型、关系类型、属性约束），只需执行一次
     → 导数据是内容填充，可反复执行（先清空再导入）
  2. 为什么用约束而不是索引？
     → 约束保证 name 唯一（如 Product.name 不能重复），索引只是加速查询
================================================================
"""

from neo4j import GraphDatabase
from app.config import settings
from app.kg.schema import NodeLabel, RelationType, ALL_NODE_LABELS


class KnowledgeGraphBuilder:
    """
    知识图谱构建器
    
    负责 Neo4j 连接管理、Schema 创建、数据导入
    """
    
    def __init__(self):
        self.driver = GraphDatabase.driver(
            settings.NEO4J_URI,
            auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD),
        )
    
    def close(self):
        """关闭驱动连接"""
        self.driver.close()
    
    # ============================================================
    # Schema 创建
    # ============================================================
    
    def create_schema(self):
        """
        创建知识图谱 Schema
        
        包括：唯一约束（确保 name 属性唯一）和索引（加速查询）
        所有节点类型都创建 name 唯一约束，因为 name 是实体标识
        """
        with self.driver.session() as session:
            for label in ALL_NODE_LABELS:
                # 为每个节点类型创建 name 唯一约束
                session.run(f"""
                    CREATE CONSTRAINT IF NOT EXISTS
                    FOR (n:{label}) REQUIRE n.name IS UNIQUE
                """)
                print(f"[KG] 创建约束: {label}.name UNIQUE")
            
            print("[KG] Schema 创建完成")
    
    # ============================================================
    # 数据导入
    # ============================================================
    
    def clear_all(self):
        """清空所有数据（重新导入前使用）"""
        with self.driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
            print("[KG] 已清空所有数据")
    
    def import_products(self, products: list[dict]):
        """
        导入产品数据
        
        每个产品创建 Product 节点，并关联限制条件和定价
        """
        with self.driver.session() as session:
            for p in products:
                session.run("""
                    MERGE (n:Product {name: $name})
                    SET n.category = $category,
                        n.status = $status,
                        n.description = $description
                """, p)
                print(f"  [KG] Product: {p['name']}")
    
    def import_features(self, features: list[dict]):
        """导入功能模块数据"""
        with self.driver.session() as session:
            for f in features:
                session.run("""
                    MERGE (n:Feature {name: $name})
                    SET n.module = $module,
                        n.description = $description,
                        n.tier = $tier
                """, f)
                print(f"  [KG] Feature: {f['name']}")
    
    def import_faqs(self, faqs: list[dict]):
        """导入 FAQ 数据"""
        with self.driver.session() as session:
            for faq in faqs:
                session.run("""
                    MERGE (n:FAQ {name: $question})
                    SET n.answer = $answer,
                        n.category = $category,
                        n.tags = $tags,
                        n.priority = $priority
                """, faq)
                print(f"  [KG] FAQ: {faq['question'][:30]}...")
    
    def import_error_codes(self, error_codes: list[dict]):
        """导入错误码数据"""
        with self.driver.session() as session:
            for ec in error_codes:
                session.run("""
                    MERGE (n:ErrorCode {name: $code})
                    SET n.message = $message,
                        n.severity = $severity,
                        n.cause = $cause,
                        n.solution = $solution
                """, ec)
                print(f"  [KG] ErrorCode: {ec['code']}")
    
    def import_policies(self, policies: list[dict]):
        """导入政策数据"""
        with self.driver.session() as session:
            for pol in policies:
                session.run("""
                    MERGE (n:Policy {name: $name})
                    SET n.category = $category,
                        n.content = $content,
                        n.effective_date = $effective_date,
                        n.source_url = $source_url
                """, pol)
                print(f"  [KG] Policy: {pol['name']}")
    
    def import_departments(self, departments: list[dict]):
        """导入部门数据"""
        with self.driver.session() as session:
            for dept in departments:
                session.run("""
                    MERGE (n:Department {name: $name})
                    SET n.responsibility = $responsibility,
                        n.contact = $contact
                """, dept)
                print(f"  [KG] Department: {dept['name']}")
    
    def import_restrictions(self, restrictions: list[dict]):
        """导入限制条件数据"""
        with self.driver.session() as session:
            for r in restrictions:
                session.run("""
                    MERGE (n:Restriction {name: $name})
                    SET n.value = $value,
                        n.unit = $unit,
                        n.description = $description
                """, r)
                print(f"  [KG] Restriction: {r['name']}")
    
    def import_price_plans(self, price_plans: list[dict]):
        """导入定价方案数据"""
        with self.driver.session() as session:
            for pp in price_plans:
                session.run("""
                    MERGE (n:PricePlan {name: $name})
                    SET n.price = $price,
                        n.currency = $currency,
                        n.billing_cycle = $billing_cycle,
                        n.user_range = $user_range
                """, pp)
                print(f"  [KG] PricePlan: {pp['name']}")
    
    # ============================================================
    # 关系创建
    # ============================================================
    
    def create_relations(self, relations: list[dict]):
        """
        批量创建关系
        
        参数:
            relations: 关系列表，每条格式:
                {"from": ("Product", "康宁终身重大疾病保险"), "to": ("Feature", "重大疾病保障"), "type": "HAS_FEATURE"}
        """
        with self.driver.session() as session:
            for rel in relations:
                from_label, from_name = rel["from"]
                to_label, to_name = rel["to"]
                rel_type = rel["type"]
                
                session.run(f"""
                    MATCH (a:{from_label} {{name: $from_name}})
                    MATCH (b:{to_label} {{name: $to_name}})
                    MERGE (a)-[:{rel_type}]->(b)
                """, from_name=from_name, to_name=to_name)
                
                print(f"  [KG] Relation: ({from_name})-[{rel_type}]->({to_name})")


def get_kg_builder() -> KnowledgeGraphBuilder:
    """获取 KnowledgeGraphBuilder 实例"""
    return KnowledgeGraphBuilder()