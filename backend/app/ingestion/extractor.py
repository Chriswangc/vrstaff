"""
================================================================
模块名: extractor.py
作用: LLM 实体关系抽取 — 从文本分块提取知识图谱三元组

设计思路:
  1. 为什么用 LLM 抽取而非规则？
     → 非结构化文档（运维手册/架构文档）没有固定格式，
       规则覆盖不了；LLM 对自由文本的实体识别泛化能力强
     → 这正是原项目（黑马文章）"Crawler + LLM extraction"的经典场景
  2. Schema 约束:
     → 实体标签限制在 8 种已有类型 + 文档场景常见类型
     → 关系类型限制在 12 种已有关系 + RELATES_TO 兜底
     → 代码层校验 LLM 输出：未知标签丢弃、未知关系降级为 RELATES_TO
  3. 成本控制:
     → 每个分块一次 LLM 调用（temperature=0 保证稳定）
     → 单块失败跳过，不中断整个导入流程
================================================================
"""

import json
import logging

from langchain_core.messages import HumanMessage, SystemMessage

from app.kg.schema import (
    ALL_NODE_LABELS,
    ALL_RELATION_TYPES,
    RelationType,
)
from app.utils.llm import chat_invoke, get_llm

logger = logging.getLogger(__name__)


# 抽取 Prompt：Schema 约束 + few-shot 示例
EXTRACT_SYSTEM_PROMPT = """你是知识图谱构建专家。从给定的文本中抽取实体和关系，用于构建企业知识图谱。

## 实体类型（只能用这些）
- Product: 内部系统/服务（如 订单中心、支付网关）
- Feature: 系统功能模块（如 支付回调、灰度发布）
- ErrorCode: 错误码（如 ERR-SYS5001）
- Policy: 制度/流程/规范（如 发布管理制度、权限申请流程）
- Department: 团队/部门（如 运维部、DBA 组）
- Restriction: 限制/阈值（如 API 限流 1000 次/秒）
- FAQ: 常见问题（文本中明确的问题条目）

## 关系类型（只能用这些）
- HAS_FEATURE: Product→Feature（系统包含功能）
- CAUSES_ERROR: Feature→ErrorCode（功能可能产生错误码）
- RESOLVES: ErrorCode→FAQ（错误码对应解决方案）
- GOVERNS: Policy→Product（制度约束系统）
- HANDLES: Department→FAQ（部门负责处理）
- REQUIRES: Feature→Feature（功能依赖）
- RELATES_TO: 通用关联（以上都不适用时）

## 输出格式（只返回 JSON，不要其他内容）
{
  "entities": [
    {"name": "支付网关", "label": "Product", "description": "处理支付请求的核心服务"},
    {"name": "ERR-SYS5001", "label": "ErrorCode", "description": "服务超时"}
  ],
  "relations": [
    {"from": "支付网关", "to": "ERR-SYS5001", "type": "RELATES_TO"}
  ]
}

## 注意
- 实体名保持原文表述（错误码注意大小写完整）
- 没有实体时返回 {"entities": [], "relations": []}
- 不要编造文本中未提及的实体"""


def extract_from_chunk(chunk: str) -> dict:
    """
    从单个文本分块抽取实体和关系

    参数:
        chunk: 文本分块

    返回:
        {"entities": [{"name", "label", "description"}],
         "relations": [{"from", "to", "type"}]}
        失败时返回空结构（不抛异常，调用方继续处理其他块）
    """
    llm = get_llm(temperature=0.0)

    try:
        response = chat_invoke(
            llm,
            [
                SystemMessage(content=EXTRACT_SYSTEM_PROMPT),
                HumanMessage(content=f"## 待抽取文本\n\n{chunk}"),
            ],
            node="ingestion_extractor",
        )
        raw = response.content.strip()

        # 剥离 markdown 代码围栏（部分模型/中转会把 JSON 包在 ```json ... ``` 里）
        if raw.startswith("```"):
            first_nl = raw.find("\n")
            raw = raw[first_nl + 1:] if first_nl != -1 else raw[3:]
            if raw.rstrip().endswith("```"):
                raw = raw.rstrip()[:-3]
            raw = raw.strip()

        result = json.loads(raw)
        if not isinstance(result, dict):
            return {"entities": [], "relations": []}
        return _validate(result)
    except Exception as e:
        # 单块抽取失败降级为空是**对的设计**(不中断整篇导入), 但必须留日志:
        # 否则"文档导入成功却一条实体都没进图谱"完全无法追溯 ——
        # 界面只显示导入成功, 没有任何异常可查。
        logger.warning("[extractor] 单块抽取失败（跳过）: %s: %s",
                       type(e).__name__, str(e)[:100])
        return {"entities": [], "relations": []}


def extract_from_chunks(
    chunks: list[str],
    max_chunks: int = 8,
    progress_cb=None,
) -> dict:
    """
    从多个分块批量抽取并合并结果

    参数:
        chunks: 分块列表
        max_chunks: 最多处理的分块数（控制 LLM 成本，默认前 8 块）
        progress_cb: 进度回调 (done_count, total) —— 供前端进度条展示

    返回:
        合并去重后的 {"entities": [...], "relations": [...]}
    """
    valid_labels = set(ALL_NODE_LABELS)
    valid_relations = set(ALL_RELATION_TYPES)

    all_entities = {}  # (name, label) → entity dict，按 key 去重
    all_relations = {}  # (from, to, type) → relation dict

    targets = chunks[:max_chunks]
    total = len(targets)

    for idx, chunk in enumerate(targets):
        if progress_cb:
            try:
                progress_cb(idx + 1, total)
            except Exception:
                pass  # 进度回调失败不影响抽取

        result = extract_from_chunk(chunk)

        for ent in result.get("entities") or []:
            name = str(ent.get("name", "")).strip()
            label = str(ent.get("label", "")).strip()
            if not name or label not in valid_labels:
                continue
            key = (name, label)
            if key not in all_entities:
                all_entities[key] = {
                    "name": name,
                    "label": label,
                    "description": str(ent.get("description", ""))[:200],
                }

        for rel in result.get("relations") or []:
            src = str(rel.get("from", "")).strip()
            dst = str(rel.get("to", "")).strip()
            rtype = str(rel.get("type", "")).strip()
            if not src or not dst:
                continue
            # 未知关系类型降级为 RELATES_TO
            if rtype not in valid_relations:
                rtype = RelationType.RELATES_TO
            key = (src, dst, rtype)
            if key not in all_relations:
                all_relations[key] = {"from": src, "to": dst, "type": rtype}

    return {
        "entities": list(all_entities.values()),
        "relations": list(all_relations.values()),
    }


def _validate(result: dict) -> dict:
    """校验 LLM 单次输出结构（标签/关系白名单过滤）"""
    valid_labels = set(ALL_NODE_LABELS)
    valid_relations = set(ALL_RELATION_TYPES)

    entities = []
    for ent in result.get("entities") or []:
        if isinstance(ent, dict) and ent.get("label") in valid_labels:
            entities.append(ent)

    relations = []
    for rel in result.get("relations") or []:
        if not isinstance(rel, dict):
            continue
        if rel.get("type") not in valid_relations:
            rel["type"] = RelationType.RELATES_TO
        relations.append(rel)

    return {"entities": entities, "relations": relations}
