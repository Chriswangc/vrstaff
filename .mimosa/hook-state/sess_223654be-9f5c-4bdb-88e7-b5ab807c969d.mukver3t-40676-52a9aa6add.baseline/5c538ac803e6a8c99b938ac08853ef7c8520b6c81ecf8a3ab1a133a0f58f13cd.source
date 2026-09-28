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
  5. ⭐ prompt 措辞与 tool-calling 互斥（本模块与 intent.py 同病）
     → prompt 写"只返回 JSON 数组"+JSON few-shot → 模型照做直接写正文、
        **不发 tool_call** → with_structured_output 返回 None → 结构化路径
        变死代码，白烧一次降级 LLM 调用。所以本 prompt 显式要求
        "必须调用 report_entities 工具"，few-shot 只讲判定依据。
     → 降级走 parse_entity_json()（剥 ```json 围栏）。注意本模块期望
        **顶层是数组**（实体 value 里可能带花括号），所以截取兜底用
        `[` 到 `]`，不能像 intent.py 那样用 `{` 到 `}`。

LangChain/LangGraph 抽象映射:
  - BaseAgent: Agent 基类
  - link_entities_batch(): 与 Neo4j 节点 fuzzy 匹配，输出 {canonical, label, linked, score}
  - 抽取结果直接喂给 grounded_retrieve() 的 linked_entities 参数
  - 注: 此处未使用 LCEL 链式（与 L0 工业代码风格保持一致；L1+ 才升级到 LCEL）
================================================================
"""

import json
import re
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.retrieval.entity_linker import link_entities_batch
from app.utils.llm import get_llm, structured_output_kwargs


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


class _StructuredOutputMissing(RuntimeError):
    """with_structured_output 返回 None —— 模型没发 tool_call, 不是解析异常"""


def parse_entity_json(content: str) -> list[dict] | None:
    """
    从模型正文里抠出 JSON **数组**。剥 markdown 围栏 (同 intent.parse_intent_json)。

    ⚠️ 与 intent 的区别: 这里期望顶层是数组而非对象, 所以不能用"截首个 { 到末个 }"
    兜底 —— 实体里的 value 本身可能带花括号。围栏是唯一需要额外处理的包装。
    """
    if not content:
        return None
    text = content.strip()

    for candidate in _json_candidates(text):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        return parsed if isinstance(parsed, list) else None
    return None


def _json_candidates(text: str) -> list[str]:
    """按从严到宽的顺序给出待解析的候选串 (原串 → 剥围栏)"""
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*(.+?)\s*```", text, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    start, end = text.find("["), text.rfind("]")
    if 0 <= start < end:
        candidates.append(text[start:end + 1])
    return candidates


ENTITY_SYSTEM_PROMPT = """你是一个企业内部技术领域的实体抽取专家。从用户消息中抽取关键实体。

## 实体类型
- system: 内部系统/服务名称（如"订单中心"、"支付网关"、"用户中心"、"数据平台"）
- feature: 系统功能模块（如"支付回调"、"订单状态机"、"权限校验"、"灰度发布"）
- error_code: 错误码（如"ERR-SYS5001"、"ERR-DB3002"、"ERR-AUTH1001"）
- policy: 运维制度/流程（如"发布管理制度"、"值班制度"、"权限申请流程"）
- department: 技术团队（如"研发部"、"运维部"、"DBA 组"）
- ticket: 工单相关（如"工单"、"TKT-2024001"、"工单进度"）

## 输出
必须调用 report_entities 工具上报抽取结果，不要直接输出文本。
每个实体给出 type（六类之一）与 value（原文照抄，不要改写或翻译）。

## 抽取示例（体现判定依据）
- "支付网关报 ERR-SYS5001 怎么处理？" → 抽出 system=支付网关, error_code=ERR-SYS5001
- "订单系统的支付流程是怎样的？" → 抽出 system=订单中心, feature=支付流程
- "工单 TKT-2024001 处理到哪了？" → 抽出 ticket=TKT-2024001
- "灰度发布怎么做？" → 抽出 feature=灰度发布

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
        #
        # ⚠️ 同 intent.py: prompt 里的 "只返回 JSON" 会跟 tool-calling 抢话语权,
        # 模型照做直接写正文 → with_structured_output 返回 None → 走降级。
        # 所以 prompt 改成显式要求"必须调用 report_entities 工具"。
        try:
            # method 由 structured_output_kwargs() 统一给 (见 intent.py 同处说明)
            structured_llm = get_llm(temperature=0.0).with_structured_output(
                ExtractedEntities, **structured_output_kwargs()
            )
            result = structured_llm.invoke(messages)
            if result is None:
                # 返回 None 不是异常, 是模型没发 tool_call。宽 except 会把它
                # 误记成 AttributeError, 排障会被带偏到 pydantic/解析上去。
                self.log("结构化输出返回 None (模型未发 tool_call), 降级 json.loads")
                raise _StructuredOutputMissing()
            raw_entities = [
                {"type": e.type, "value": e.value} for e in result.entities
            ]
        except Exception as e:
            self.log(f"结构化输出未生效, 降级 json.loads: {type(e).__name__}")
            response = get_llm(temperature=0.0).invoke(messages)
            raw_entities = parse_entity_json(response.content)
            if raw_entities is None:
                self.log(f"JSON 解析失败, 降级为空实体: {response.content[:100]}")
                raw_entities = []

        self.log(f"原始实体: {raw_entities}")

        linked_entities = link_entities_batch(raw_entities, threshold=0.85)

        self.log(f"链接后实体: {[e.get('canonical', '?') for e in linked_entities]}")

        return {"entities": linked_entities}
