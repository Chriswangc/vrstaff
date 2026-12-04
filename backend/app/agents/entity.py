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
        「必须调用 ExtractedEntities 工具」——few-shot 只讲判定依据。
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

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agents.base import BaseAgent, message_text
from app.domain.loader import get_profile
from app.graph.state import AgentState
from app.retrieval.entity_linker import link_entities_batch
from app.utils.llm import chat_invoke, get_llm, structured_output_kwargs


class ExtractedEntity(BaseModel):
    # ⚠️ 与 IntentResult 同样的理由: 6 类实体不再是编译期常量, 而是
    #   DomainProfile 的运行时数据。Literal 写死 = 把领域配置钉回源码。
    #   代价是丢掉编译期保护, 由 _normalize_entity_type() 在运行期补回。
    type: str = Field(description="实体类型（取值须在当前 domain profile 声明的闭集内）")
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


_PROFILE = get_profile()

# 运行期闭集（Literal 降级为 str 后, 由 profile 负责收敛）
VALID_ENTITY_TYPES: frozenset[str] = frozenset(
    et.type for et in _PROFILE.entity_types
)


def _normalize_entity_type(value: str) -> str | None:
    """把模型返回的 type 收敛到 profile 声明的闭集内（越界即 None）

    ⚠️ 越界的 type 不是"分类错了扣点分": entity_linker 会拿它去查图谱标签,
       查不到就静默退化成"不链接", 而实体抽取结果照样返回给 LLM ——
       表现为"抽到了实体但 GraphRAG 好像没起作用", 没有任何报错。
    """
    return value if value in VALID_ENTITY_TYPES else None


def _build_entity_prompt() -> str:
    """由 DomainProfile 拼装实体抽取 prompt（脚手架中立 + 类型清单来自 profile）"""
    lines = [
        "你是一个企业内部技术领域的实体抽取专家。从用户消息中抽取关键实体。",
        "",
        "## 实体类型",
    ]
    for et in _PROFILE.entity_types:
        lines.append(f"- {et.type}: {et.description}")

    if _PROFILE.entity_instructions:
        lines += ["", _PROFILE.entity_instructions]

    lines += [
        "",
        "## 输出",
        "必须调用系统提供的实体抽取工具（ExtractedEntities）上报抽取结果，"
        "不要直接输出文本。",
        f"每个实体给出 type（{'、'.join(VALID_ENTITY_TYPES)} 之一）与 value"
        "（原文照抄，不要改写或翻译）。",
        "",
        "## 抽取示例（体现判定依据）",
    ]
    for et in _PROFILE.entity_types:
        if not et.examples:
            continue
        sample = "、".join(et.examples[:2])
        lines.append(f"- 提到\"{sample}\"之类 → 抽出 {et.type}")
    lines += [
        "",
        "## 注意",
        "- 错误码格式 ERR-字母+数字，注意大小写完整抽取",
        "- 系统名通常是\"XX中心/XX系统/XX网关/XX平台\"",
        "- 没有明确实体时返回空数组 []",
    ]
    return "\n".join(lines)


ENTITY_SYSTEM_PROMPT = _build_entity_prompt()


class EntityExtractionAgent(BaseAgent):
    """实体抽取 Agent"""

    name = "entity_extraction"
    description = "从用户消息中抽取内部技术领域实体，并链接到知识图谱"

    def __call__(self, state: AgentState) -> dict:
        user_message = ""
        for msg in reversed(state["messages"]):
            if isinstance(msg, HumanMessage):
                user_message = message_text(msg.content)
                break

        if not user_message:
            return {"entities": [], "entities_from_intent": False}

        # ⭐ 合并调用透传 (2026-10-01): intent 节点的结构化调用已顺带抽出实体
        #   (entities_from_intent=True) 时, 这里**跳过 LLM 抽取** —— 但归一化
        #   与链接照做, 因为下游 (graph_rag/subagent) 消费的是链接后的实体。
        #   标记处理完立即复位: 防止状态残留让后续轮次误跳过抽取。
        if state.get("entities_from_intent"):
            self.log("实体来自意图节点合并调用, 跳过 LLM 抽取 (链接照常)")
            linked = self._normalize_and_link(state.get("entities") or [])
            return {"entities": linked, "entities_from_intent": False}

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
        # 所以 prompt 改成显式要求「必须调用 ExtractedEntities 工具」。
        try:
            # method 由 structured_output_kwargs() 统一给 (见 intent.py 同处说明)
            #
            # ⚠️ include_raw=True (2026-10-21): 结构化后的 Pydantic 对象上没有
            #   usage_metadata → token 取不到。raw 层才有。
            #   语义不变: 没发 tool_call 时 parsed 仍是 None。
            structured_llm = get_llm(temperature=0.0).with_structured_output(
                ExtractedEntities, include_raw=True, **structured_output_kwargs()
            )
            raw_result = chat_invoke(
                structured_llm, messages, node="entity_extraction"
            )
            # ⚠️ include_raw=True 会返回 {"raw":…, "parsed":…, "parsing_error":…},
            #   但不是所有 with_structured_output 实现都包这一层(老版本 langchain
            #   与测试替身直接给解析结果)。两种形状都要认 ——
            #   认错成"没解析出来" → 掉进 json.loads 降级 → 实体抽取静默失效,
            #   而日志里看不出异常。
            if isinstance(raw_result, dict) and "parsed" in raw_result:
                result = raw_result.get("parsed")
            else:
                result = raw_result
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
            # ⚠️ 经 chat_invoke (唯一出口): 熔断 + 限流 + llm span。
            response = chat_invoke(
                get_llm(temperature=0.0), messages, node="entity_extraction"
            )
            # (raw_entities 与外层同名变量类型不同: 这里是 list[dict] | None)
            parsed_entities = parse_entity_json(response.content)
            raw_entities = parsed_entities or []
            if raw_entities is None:
                self.log(f"JSON 解析失败, 降级为空实体: {response.content[:100]}")
                raw_entities = []

        self.log(f"原始实体: {raw_entities}")
        linked_entities = self._normalize_and_link(raw_entities)

        return {"entities": linked_entities, "entities_from_intent": False}

    def _normalize_and_link(self, raw_entities: list[dict]) -> list[dict]:
        """类型收敛 + 图谱链接 (合并透传路径与自身 LLM 路径共用)"""
        # ⚠️ 越界收敛必须在**链接之前**: entity_linker 拿 type 去查图谱标签,
        #   查不到就静默退化成"不链接", 而实体照样返回给 LLM ——
        #   表现是"抽到了实体但 GraphRAG 好像没起作用", 全程无报错。
        filtered = []
        for ent in raw_entities:
            norm = _normalize_entity_type((ent or {}).get("type", ""))
            if norm is None:
                self.log(f"丢弃越界实体类型 {(ent or {}).get('type')!r} "
                         f"(合法值: {sorted(VALID_ENTITY_TYPES)})")
                continue
            filtered.append({"type": norm, "value": (ent or {}).get("value", "")})
        if len(filtered) != len(raw_entities):
            self.log(f"实体类型收敛: {len(raw_entities)} → {len(filtered)}")

        # ⚠️ 不再传 threshold: 实体链接已删掉向量那一步(entities 集合从无写入方),
        #   阈值只对向量相似度有意义, 留着是空转。
        linked_entities = link_entities_batch(filtered)

        self.log(f"链接后实体: {[e.get('canonical', '?') for e in linked_entities]}")
        return linked_entities
