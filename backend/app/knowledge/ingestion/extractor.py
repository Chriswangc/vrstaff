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

from app.knowledge.kg.schema import (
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


class ExtractionFailed(RuntimeError):
    """**全部**分块的抽取都失败 —— 抽取链路等于没跑成。

    ⭐ 为什么需要这个异常（2026-10-22）：
    单块失败"跳过"是**对的设计**（不中断整篇导入），但当**每一块**都失败时，
    "全部跳过"与"文档确实没有实体"在结果上完全一样 —— 都给出 0 实体 0 关系。
    而 `ingest.py` 只在**整块抽取抛异常**时才把 status 降级为 `partial`
    （那里既有的注释写着"抽取失败 → status=partial"，
    且 `tests/test_ingestion_ingest.py::test_run_ingest_extract_failure_partial_status`
    已经守住了这条），于是出现了**状态字段在撒谎**：
    `status=ok` + `entity_count=0` + `relation_count=0`
    → 对外表现是"摄取成功，但图谱是空的"，且没有任何地方说这是降级。

    抛这个异常就是让**已有的**降级路径接管：status=partial + 降级日志，
    向量仍然写入（合法降级），但状态不再说谎。
    """


def _extract_one(chunk: str) -> tuple[dict, bool]:
    """抽取单个分块，返回 `(结果, 是否成功)`。

    ⭐ 为什么要"成功与否"这个信号：
    `extract_from_chunk` 的**公共契约**是「失败返回空结构、不抛异常」
    （有 4 条既有测试依赖它：`tests/test_extractor.py`），
    而 `extract_from_chunks` 必须能区分「这块没有实体」与「这块抽取失败」——
    否则"全失败"与"真的没实体"无法分辨，也就没法决定要不要降级。
    契约不动，信号走这个**内部**函数。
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
            # ⚠️ 返回的不是对象 = **协议违规**（不是"这块没有实体"）→ 算失败
            logger.warning("[extractor] 单块抽取失败（跳过）: 返回的不是 JSON 对象")
            return {"entities": [], "relations": []}, False
        return _validate(result), True
    except Exception as e:
        # 单块抽取失败降级为空是**对的设计**(不中断整篇导入), 但必须留日志:
        # 否则"文档导入成功却一条实体都没进图谱"完全无法追溯 ——
        # 界面只显示导入成功, 没有任何异常可查。
        logger.warning("[extractor] 单块抽取失败（跳过）: %s: %s",
                       type(e).__name__, str(e)[:100])
        return {"entities": [], "relations": []}, False


def extract_from_chunk(chunk: str) -> dict:
    """
    从单个文本分块抽取实体和关系

    参数:
        chunk: 文本分块

    返回:
        {"entities": [{"name", "label", "description"}],
         "relations": [{"from", "to", "type"}]}
        失败时返回空结构（不抛异常，调用方继续处理其他块）

    ⚠️ **契约不变**：失败返回空结构、不抛异常
    （`tests/test_extractor.py` 有 4 条测试依赖它）。
    需要"成功与否"信号的调用方（`extract_from_chunks`）走内部的 `_extract_one`。
    """
    result, _ok = _extract_one(chunk)
    return result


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

    ⭐ **全部块都失败时抛 `ExtractionFailed`**（2026-10-22）：
    "每块都跳过"与"文档真的没有实体"在结果上无法分辨（都是 0/0），
    而下游 `ingest.py` 正是靠"抛异常"来把 status 降级为 partial ——
    不抛，状态就会在"图谱其实没建成"时仍然说 `ok`。
    部分块失败**不抛**（合法降级：其余块的产出仍然有效），只记一条汇总 warning。
    """
    valid_labels = set(ALL_NODE_LABELS)
    valid_relations = set(ALL_RELATION_TYPES)

    all_entities = {}  # (name, label) → entity dict，按 key 去重
    all_relations = {}  # (from, to, type) → relation dict

    targets = chunks[:max_chunks]
    total = len(targets)
    ok_count = 0
    failed_count = 0

    for idx, chunk in enumerate(targets):
        if progress_cb:
            try:
                progress_cb(idx + 1, total)
            except Exception:
                pass  # 进度回调失败不影响抽取

        result, ok = _extract_one(chunk)
        if ok:
            ok_count += 1
        else:
            failed_count += 1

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
            rel_key = (src, dst, str(rtype))
            if rel_key not in all_relations:
                all_relations[rel_key] = {"from": src, "to": dst, "type": str(rtype)}

    if total and ok_count == 0:
        # ⭐ 全部块都失败 → 抽取等于没跑成 → 抛出去让下游降级为 partial。
        # 不抛的话, ingest 会写 status=ok + entity_count=0, 状态在撒谎。
        raise ExtractionFailed(
            f"{failed_count}/{total} 块抽取全部失败（LLM 调用失败或返回不可解析）"
        )
    if failed_count:
        logger.warning(
            "[extractor] %d/%d 块抽取失败（已跳过；其余块的产出仍然有效）",
            failed_count, total,
        )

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
