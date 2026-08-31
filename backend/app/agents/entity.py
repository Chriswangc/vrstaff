"""
================================================================
模块名: entity.py
作用: 实体抽取 Agent — 从用户消息中抽取保险领域关键实体

设计思路:
  1. 实体抽取是 GraphRAG 检索的前置条件
  2. 保险领域核心实体: 保险产品名/保障责任/错误码/条款名/部门/保单号/案件号
  3. Entity Linking 将口语化表达映射到知识图谱规范实体（阈值 0.85）
================================================================
"""

import json
from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.entity_linker import link_entities_batch


ENTITY_SYSTEM_PROMPT = """你是一个保险领域实体抽取专家。从用户消息中抽取关键实体。

## 实体类型
- product: 保险产品名称（如"康宁终身重疾险"、"安心百万医疗"、"安行天下意外险"）
- feature: 保障责任（如"重大疾病保障"、"住院医疗报销"、"意外身故伤残"）
- error_code: 错误码（如"ERR-I1001"、"ERR-C4002"）
- policy: 保险条款/政策（如"犹豫期"、"健康告知"、"免责条款"、"不可抗辩"）
- department: 部门（如"理赔部"、"核保部"、"法务部"）
- claim: 理赔相关（如"理赔材料"、"理赔进度"、"案件号 CLM-xxx"）

## 输出格式
只返回 JSON 数组，不要其他内容：
[{"type": "product", "value": "康宁终身重疾险"}, {"type": "error_code", "value": "ERR-I1001"}]

## 示例
用户: "康宁终身重疾险投保时报 ERR-I1001 怎么办？"
输出: [{"type": "product", "value": "康宁终身重疾险"}, {"type": "error_code", "value": "ERR-I1001"}]

用户: "重疾理赔需要什么材料？"
输出: [{"type": "claim", "value": "重疾理赔材料"}]

用户: "犹豫期内退保能退多少钱？"
输出: [{"type": "policy", "value": "犹豫期"}]

用户: "安心百万医疗的免赔额是多少？"
输出: [{"type": "product", "value": "安心百万医疗险"}, {"type": "policy", "value": "免赔额"}]

## 注意
- 保险产品名通常含"险"字，注意完整抽取（如"康宁终身重大疾病保险"不要截断）
- 错误码格式 ERR-字母+数字，注意大小写
- 如果用户消息中没有明确实体，返回空数组 []
- 理赔相关的关键词（报案/材料/进度/到账/复议）归为 claim 类型"""


class EntityExtractionAgent(BaseAgent):
    """实体抽取 Agent"""

    name = "entity_extraction"
    description = "从用户消息中抽取保险领域关键实体，并链接到知识图谱"

    def __call__(self, state: AgentState) -> dict:
        user_message = ""
        for msg in reversed(state["messages"]):
            if isinstance(msg, HumanMessage):
                user_message = msg.content
                break

        if not user_message:
            return {"entities": []}

        self.log(f"抽取实体: {user_message[:50]}...")

        llm = get_llm(temperature=0.0)
        response = llm.invoke([
            SystemMessage(content=ENTITY_SYSTEM_PROMPT),
            HumanMessage(content=user_message),
        ])

        try:
            raw_entities = json.loads(response.content)
            if not isinstance(raw_entities, list):
                raw_entities = []
        except json.JSONDecodeError:
            self.log("JSON 解析失败")
            raw_entities = []

        self.log(f"原始实体: {raw_entities}")

        # Entity Linking
        linked_entities = link_entities_batch(raw_entities, threshold=0.85)

        self.log(f"链接后实体: {[e.get('canonical', '?') for e in linked_entities]}")

        return {"entities": linked_entities}