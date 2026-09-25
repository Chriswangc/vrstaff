"""
================================================================
模块名: entity.py
作用: 实体抽取 Agent — 从用户消息中抽取内部技术领域关键实体
级别: L0 工业基线（已生产可用）
对应 SPEC: US-01~05 各意图的实体识别
对应面试题: Q4 Agentic RAG 与传统 RAG 差异 / Q2.4 Document 对象的设计意义
对比课程: L1.03 Pydantic 结构化输出 / L2.06 EnsembleRetriever 混合检索

实体类型:
  system(内部系统名) / feature(功能模块) / error_code(错误码)
  / policy(运维制度) / department(团队) / ticket(工单)

设计思路:
  1. 6 种实体类型覆盖企业知识库场景的所有关键对象
  2. LLM 抽取 + link_entities_batch() 与 Neo4j 知识图谱对齐（fuzzy matching）
  3. linked_entities 进入 GraphRAG 检索（图谱邻居扩展的核心数据源）
  4. JSON 数组输出 + json.loads() 解析（生产代码；L1.03 会升级到 PydanticOutputParser）

LangChain/LangGraph 抽象映射:
  - BaseAgent: Agent 基类
  - link_entities_batch(): 与 Neo4j 节点 fuzzy 匹配，输出 {canonical, label, linked, score}
  - 抽取结果直接喂给 grounded_retrieve() 的 linked_entities 参数
  - 注: 此处未使用 LCEL 链式（与 L0 工业代码风格保持一致；L1+ 才升级到 LCEL）
================================================================
"""

import json
from typing import Literal

from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.entity_linker import link_entities_batch


class ExtractedEntity(BaseModel):
    type: Literal[
        "system", "feature", "error_code", "policy", "department", "ticket"
    ] = Field(description="实体类型")
    value: str = Field(description="实体名称原文")


class ExtractedEntities(BaseModel):
    """实体抽取结构化输出 (Phase 1: json.loads -> with_structured_output)"""

    entities: list[ExtractedEntity] = Field(
        default_factory=list, description="抽取的实体列表"
    )


ENTITY_SYSTEM_PROMPT = """你是一个企业内部技术领域的实体抽取专家。从用户消息中抽取关键实体。

## 实体类型
- system: 内部系统/服务名称（如"订单中心"、"支付网关"、"用户中心"、"数据平台"）
- feature: 系统功能模块（如"支付回调"、"订单状态机"、"权限校验"、"灰度发布"）
- error_code: 错误码（如"ERR-SYS5001"、"ERR-DB3002"、"ERR-AUTH1001"）
- policy: 运维制度/流程（如"发布管理制度"、"值班制度"、"权限申请流程"）
- department: 技术团队（如"研发部"、"运维部"、"DBA 组"）
- ticket: 工单相关（如"工单"、"TKT-2024001"、"工单进度"）

## 输出格式
只返回 JSON 数组，不要其他内容：
[{"type": "system", "value": "支付网关"}, {"type": "error_code", "value": "ERR-SYS5001"}]

## 示例
用户: "支付网关报 ERR-SYS5001 怎么处理？"
输出: [{"type": "system", "value": "支付网关"}, {"type": "error_code", "value": "ERR-SYS5001"}]

用户: "订单系统的支付流程是怎样的？"
输出: [{"type": "system", "value": "订单中心"}, {"type": "feature", "value": "支付流程"}]

用户: "工单 TKT-2024001 处理到哪了？"
输出: [{"type": "ticket", "value": "TKT-2024001"}]

用户: "灰度发布怎么做？"
输出: [{"type": "feature", "value": "灰度发布"}]

## 注意
- 错误码格式 ERR-字母+数字，注意大小写完整抽取
- 系统名通常是"XX中心/XX系统/XX网关/XX平台"
- 没有明确实体时返回空数组 []"""


class EntityExtractionAgent(BaseAgent):
    """实体抽取 Agent"""

    name = "entity_extraction"
    description = "从用户消息中抽取内部技术领域实体，并链接到知识图谱"

    def __call__(self, state: AgentState) -> dict:
        user_message = ""
        for msg in reversed(state["messages"]):
            if isinstance(msg, HumanMessage):
                user_message = msg.content
                break

        if not user_message:
            return {"entities": []}

        self.log(f"抽取实体: {user_message[:50]}...")

        messages = [
            SystemMessage(content=ENTITY_SYSTEM_PROMPT),
            HumanMessage(content=user_message),
        ]

        # Phase 1 结构化输出: 枚举类型 + list 结构由 pydantic 校验,
        # LLM 无法输出"类型拼写错误/缺字段"的实体; 失败降级回 json.loads.
        try:
            structured_llm = get_llm(temperature=0.0).with_structured_output(
                ExtractedEntities
            )
            raw_entities = [
                {"type": e.type, "value": e.value} for e in
                structured_llm.invoke(messages).entities
            ]
        except Exception as e:
            self.log(f"结构化输出失败, 降级 json.loads: {type(e).__name__}: {e}")
            response = get_llm(temperature=0.0).invoke(messages)
            try:
                raw_entities = json.loads(response.content)
                if not isinstance(raw_entities, list):
                    raw_entities = []
            except json.JSONDecodeError:
                self.log("JSON 解析失败")
                raw_entities = []

        self.log(f"原始实体: {raw_entities}")

        linked_entities = link_entities_batch(raw_entities, threshold=0.85)

        self.log(f"链接后实体: {[e.get('canonical', '?') for e in linked_entities]}")

        return {"entities": linked_entities}