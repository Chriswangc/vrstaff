"""
================================================================
模块名: app/agent/kernel/knowledge.py
作用: 领域无关的**文档检索**（向量 + BM25 → RRF → 重排 → 结果预算）
================================================================
设计思路:
  1. ⭐ **只有一个文档检索入口**（规约决策 14）：
     检索从"每轮预先检索再作答"改成"模型按需调用"。
     ⇒ 本模块是 `knowledge_search` 工具背后的实现，**没有**第二条文档检索路径。

  2. ⭐ 内部只有两路：**向量 + BM25**。
     图谱是**独立工具**（决策 16），不再融进 RRF ——
     混进 RRF 的后果是"模型想查关系"时拿到的是一堆语义相近的段落，
     而关系事实被稀释掉了。

  3. ⭐ **结果预算恒开**（决策 17）：
     top-5、每条限长 500 字、超长的**折叠成标题清单**、编号稳定。
     这层预算不是开关 —— 上下文预算是 agent 能不能跑长的关键约束。

  4. ⭐ 检索范围在**构造期**用闭包注入（ADR-0001 的精神）：
     模型看不到也填不了 `permitted_doc_ids`。
     且**每条召回路径都读**它 —— 向量路下推 where，BM25 路业务层再校验一次。
================================================================
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.packs.docindex import PACK_DOC_PREFIX
from app.packs.storage import (
    PACK_KNOWLEDGE_COLLECTION_BASE,
    USER_DOCUMENTS_COLLECTION_BASE,
)

logger = logging.getLogger(__name__)

#: RRF 的常数（标准取 60）。
_RRF_K = 60

#: 单条结果的正文长度上限（字）。
MAX_ENTRY_CHARS = 500

#: ⭐ **包自带文档**的 id 前缀（真相源在 `app/packs/docindex.py`）。
#:
#:   包内文档 id = `pkg_{pack_id}_{slug}`，分块 id 仍是 `{doc_id}_chunk_{i}`。
#:
#:   为什么用 id 前缀而不是 metadata 标记：
#:     BM25 索引里只有 id/正文/展示名，**没有 metadata**
#:     ⇒ 靠 metadata 判"这是包的知识"就得为 BM25 另维护一份名单，
#:     两份名单迟早漂，而漂了的后果是"包知识被当成用户文档过滤掉"
#:     （症状：知识库明明有资料却检索不到）。


@dataclass
class SearchEntry:
    """一条检索结果（已编号）。"""

    index: int
    source_id: str
    title: str
    content: str
    score: float = 0.0
    doc_id: str = ""
    truncated: bool = False
    origin: str = ""

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "id": self.source_id,
            "title": self.title,
            "content": self.content,
            "score": round(self.score, 4),
            "doc_id": self.doc_id,
            "truncated": self.truncated,
            "origin": self.origin,
        }


@dataclass
class SearchResult:
    """一次检索的结果 + 降级信息 + 本体语义链接（规则证据编号 / 对齐复核状态）。"""

    entries: list[SearchEntry] = field(default_factory=list)
    failed_paths: list[str] = field(default_factory=list)
    total_candidates: int = 0
    #: ⭐ 本体语义增强：从问题解析出的对象/约束证据编号/对齐映射警示/扩展词
    #:  （由 `app.knowledge.ontology_link` 现算；空 dict = 问题未命中任何本体条目）
    ontology: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "entries": [e.to_dict() for e in self.entries],
            "failed_paths": list(self.failed_paths),
            "total_candidates": self.total_candidates,
            "ontology": dict(self.ontology or {}),
        }


# ============================================================
# 召回
# ============================================================


def _owner_doc_id(source_id: str) -> str:
    """从分块 id 反解归属文档（`{doc_id}_chunk_{i}` → `doc_id`）。

    ⚠️ id 格式是**承重墙**（`app/knowledge/ingestion/ingest.py` 同一约定）：
       权限校验、引用溯源、删除三处都靠它。
    """
    if "_chunk_" in source_id:
        return source_id.rsplit("_chunk_", 1)[0]
    return ""


def _is_pack_knowledge(owner: str) -> bool:
    """这条是不是**当前包自带**的知识。

    ⭐ 包内文档的 id 一律以 `pkg_{pack_id}_` 开头（见 `app/agent/kernel/importer.py`）。
       ⇒ 不依赖 metadata 就能判"这是包的知识"——
       而 BM25 索引里只有 id/正文/名字，**没有 metadata**，
       靠 metadata 判的话 BM25 路就得单独维护一份"哪些是包知识"的名单
       （两份名单迟早漂）。
    """
    if not owner.startswith(PACK_DOC_PREFIX):
        return False
    try:
        from app.packs.runtime import active_pack_id

        return owner.startswith(f"{PACK_DOC_PREFIX}{active_pack_id()}_")
    except Exception:
        return False


def _permitted(owner: str, permitted_set: set[str] | None) -> bool:
    """检索范围判定。

    ⭐ `None` = 显式不过滤（只允许内部无用户上下文的调用）；
      `set()` = 对所有文档都无权 ⇒ 一条都不该返回。

    ⚠️ **包自带知识不在文档权限体系内**（它是随包发布的公开资料）——
       但**别的包**的知识也不在（切包不串味）。
       ⇒ 判定用 id 前缀，不用 permitted_set。

    ⭐⭐ 这条判定**与 permitted_set 无关**（2026-12-06 修）：
       此前"包文档"只判了前缀 `pkg_` 就放行，于是**另一个包**的包文档
       （`pkg_it_support_*` vs 当前包 `hr`）在 `permitted_set=None`
       （显式不过滤）时**会被检索到** ⇒ 切包串味。
       症状：换包后答案里混进上一个垂类的内容，且没有任何报错。
       ⇒ 现在凡是 `pkg_` 开头的文档，一律只认**当前包**的。
    """
    if owner.startswith(PACK_DOC_PREFIX):
        return _is_pack_knowledge(owner)
    if permitted_set is None:
        return True
    if not owner:
        # 没有归属文档的条目（理论上是包内置知识）不受文档白名单约束
        return True
    return owner in permitted_set


def _recall_vector(
    question: str, permitted_set: set[str] | None
) -> tuple[list[dict], bool]:
    """向量召回（包集合 + 用户文档集合）。

    ⭐ 两个集合的**权限口径不同**：
       · 包自带知识 —— 公开可读，**不做** where 过滤；
       · 用户导入文档 —— 受 `permitted_doc_ids` 约束（where 下推 + 业务层二次校验）。

    ⚠️ 零权限用户（`permitted_set == set()`）**仍然能搜到包知识** ——
       把整条向量路因为"用户文档全无权"而掐掉，等于让"零权限用户什么都查不到"，
       那不是权限，是把整个产品关掉。
    """
    from app.packs.runtime import active_pack_id
    from app.knowledge.retrieval.vector_store import get_vector_store

    try:
        store = get_vector_store()
    except Exception as e:
        logger.warning("[kernel.knowledge] 向量库不可用: %s: %s", type(e).__name__, e)
        return [], True

    pack_id = active_pack_id()
    out: list[dict] = []
    failed = False
    for base, filtered in (
        (PACK_KNOWLEDGE_COLLECTION_BASE, False),
        (USER_DOCUMENTS_COLLECTION_BASE, True),
    ):
        where = None
        if filtered and permitted_set is not None:
            if not permitted_set:
                continue  # 用户文档一路无权 ⇒ 直接跳过这一路
            where = {"doc_id": {"$in": sorted(permitted_set)}}
        try:
            rows = store.search(
                pack_id=pack_id,
                collection=base,
                query=question,
                n_results=20,
                where=where,
            )
        except Exception as e:
            logger.warning(
                "[kernel.knowledge] 向量召回失败（%s）: %s: %s", base, type(e).__name__, e
            )
            failed = True
            continue
        out.extend(_rows_to_entries(rows, permitted_set))
    return out, failed


def _rows_to_entries(rows: list[dict], permitted_set: set[str] | None) -> list[dict]:
    """把向量库返回的**行**转成统一形状（并做业务层二次权限校验）。

    ⚠️ 切片 5：返回形状从 Chroma 的**双层列表**（ids/documents/distances/
       metadatas 四个平行数组）改成**行式**（每行一个 dict）——
       双层列表要靠下标对齐，四条数组长度不一致时会静默错位；
       行式没有这个失配面。
    """
    out: list[dict] = []
    for row in rows or []:
        chunk_id = str(row.get("id") or "")
        owner = _owner_doc_id(chunk_id)
        if not _permitted(owner, permitted_set):
            continue
        meta = row.get("metadata") or {}
        distance = float(row.get("distance") or 0.0)
        out.append({
            "id": chunk_id,
            "text": row.get("document") or "",
            # ⭐ 距离是余弦距离（越小越近）⇒ 分数 = 1 - distance（与迁移前一致）
            "score": (1 - distance),
            "doc_id": meta.get("doc_id") or owner,
            "title": meta.get("doc_name") or meta.get("name") or owner or chunk_id,
        })
    return out


def _recall_bm25(
    question: str, permitted_set: set[str] | None
) -> tuple[list[dict], bool]:
    """BM25 召回（包级索引）。"""
    try:
        from app.knowledge.retrieval.bm25 import get_bm25

        bm25 = get_bm25()
    except Exception as e:
        logger.warning("[kernel.knowledge] BM25 索引不可用: %s: %s", type(e).__name__, e)
        return [], True

    try:
        raw = bm25.search(question, top_k=20)
    except Exception as e:
        logger.warning("[kernel.knowledge] BM25 召回失败: %s: %s", type(e).__name__, e)
        return [], True

    out: list[dict] = []
    for item in raw:
        chunk_id = str(item.get("id") or "")
        owner = _owner_doc_id(chunk_id)
        if not _permitted(owner, permitted_set):
            continue
        out.append({
            "id": chunk_id,
            "text": item.get("text") or "",
            "score": float(item.get("score") or 0.0),
            "doc_id": owner,
            "title": (item.get("name") or "").strip() or owner or chunk_id,
        })
    return out, False


def _rrf_fuse(paths: list[list[dict]]) -> list[dict]:
    """RRF 融合（多路 → 一路）。

    ⭐ 编号在**融合之后**才分配：这样"编号"对应的是最终呈现顺序，
       与模型看到的引用编号一致（决策 17「条目编号稳定」）。
    """
    scores: dict[str, float] = {}
    merged: dict[str, dict] = {}
    for path in paths:
        for rank, item in enumerate(path, 1):
            key = item["id"]
            scores[key] = scores.get(key, 0.0) + 1.0 / (_RRF_K + rank)
            if key not in merged:
                merged[key] = dict(item)
            merged[key]["score"] = scores[key]
    return sorted(merged.values(), key=lambda x: x["score"], reverse=True)


def _rerank(question: str, candidates: list[dict], top_k: int) -> list[dict]:
    """重排（不可用则保序降级）。"""
    if not candidates:
        return []
    try:
        from app.knowledge.retrieval.reranker import rerank

        scored = rerank(question, [c.get("text") or "" for c in candidates], top_n=top_k)
    except Exception as e:
        logger.info("[kernel.knowledge] 重排不可用（保序）: %s: %s", type(e).__name__, e)
        return candidates[:top_k]
    out: list[dict] = []
    for row in scored:
        idx = int(row.get("index", -1))
        if 0 <= idx < len(candidates):
            item = dict(candidates[idx])
            item["score"] = float(row.get("relevance_score") or item.get("score") or 0.0)
            out.append(item)
    return out or candidates[:top_k]


# ============================================================
# 对外接口
# ============================================================


def search_documents(
    question: str,
    *,
    permitted_doc_ids: Sequence[str] | None,
    top_k: int = 5,
    max_chars: int = MAX_ENTRY_CHARS,
    ontology_links: bool = True,
) -> SearchResult:
    """检索文档（两路召回 → RRF → 重排 → 预算）。

    :param question: 用户问题
    :param permitted_doc_ids: 检索范围（`None` = 显式不过滤；`[]` = 全无权）
    :param top_k: 返回条数（决策 17：top-5）
    :param max_chars: 单条正文长度上限
    """
    permitted_set = set(permitted_doc_ids) if permitted_doc_ids is not None else None

    # ⭐ 本体语义前置解析：问题 → 本体对象/属性/约束/对齐
    #   · 关键词扩展只喂给**词法路（BM25）**，让口语与规程书面语能对上；
    #   · 向量路仍用原问题（语义空间里不该被人工扩展词污染）；
    #   · 契约不可用时 ontology_link 自己返回带 error 的结果（可见降级，不抛）。
    links = None
    if ontology_links:
        from app.knowledge.ontology_link import resolve_question_links

        links = resolve_question_links(question)
    bm25_query = question
    if links is not None and links.expansion_terms:
        bm25_query = question + " " + " ".join(links.expansion_terms)

    vector_results, vector_failed = _recall_vector(question, permitted_set)
    bm25_results, bm25_failed = _recall_bm25(bm25_query, permitted_set)

    failed_paths: list[str] = []
    if vector_failed:
        failed_paths.append("vector")
    if bm25_failed:
        failed_paths.append("bm25")

    fused = _rrf_fuse([vector_results, bm25_results])
    total = len(fused)
    ranked = _rerank(question, fused, top_k)

    entries: list[SearchEntry] = []
    for i, item in enumerate(ranked, 1):
        content = (item.get("text") or "").strip()
        truncated = len(content) > max_chars
        if truncated:
            content = content[:max_chars]
        entries.append(
            SearchEntry(
                index=i,
                source_id=item["id"],
                title=item.get("title") or "",
                content=content,
                score=float(item.get("score") or 0.0),
                doc_id=item.get("doc_id") or "",
                truncated=truncated,
                origin=item.get("origin") or "",
            )
        )
    return SearchResult(
        entries=entries,
        failed_paths=failed_paths,
        total_candidates=total,
        ontology=links.to_dict() if links is not None else {},
    )


#: ⭐ 降级侧车里**检索**那一档的 stage 码。
#:
#: ⚠️ 这不是随便起的名字 —— 它必须与前端码表
#: (`frontend/src/degradations.ts::DEGRADATION_STAGE_LABELS`) 对齐，
#: 否则界面会显示原始码（不崩，但不好看）。
DEGRADATION_STAGE_RETRIEVAL = "retrieval"


def search_degradations(search_result: object | None) -> list[dict]:
    """⭐⭐ 一次检索结果的**降级记录**（纯函数，判定口径只有这一处）。

    ⭐⭐ 为什么必须**抽出来**、由内核图路与任务路径**共用**:
      · 内核图路（`app/agent/kernel/graph.py`）在 `tools` 节点读 `ctx.last_search`
        的 `failed_paths` ⇒ 写进 state 的 `degradations` 侧车;
      · 任务路径（`app/agent/tasks/harness_run.py`）**不经那张图** ⇒ 它自己那份判定
        若另写一遍，就是**两份真相源**: 两条路径对"什么算降级"的判断迟早漂
        ⇒ 界面上会出现"同一个降级，对话里标了、任务里没标"。

    ⭐ 判定的**形状**纪律（这条踩过坑，代价是"降级永远记不上且无任何报错"）:
      `ctx.last_search` / 工具挂上来的值是**字典**（`SearchResult.to_dict()`），
      **不是** dataclass ⇒ 用 `getattr` 取值会静默拿到空值
      ⇒ 这里**先判 isinstance(dict) 再用 `.get()`**，两种形状都支持。

    :param search_result: `SearchResult` / 它的 `to_dict()` / None
    :returns: 降级记录列表（**空列表 = 没有降级**，不是 None）
    """
    if search_result is None:
        return []
    failed_paths = (
        search_result.get("failed_paths")
        if isinstance(search_result, dict)
        else getattr(search_result, "failed_paths", None)
    ) or []
    if not failed_paths:
        return []
    return [
        {
            "stage": DEGRADATION_STAGE_RETRIEVAL,
            "reason": f"检索路径不可用: {', '.join(str(p) for p in failed_paths)}",
        }
    ]


def read_document_chunks(
    doc_id: str,
    *,
    chunk_offset: int = 0,
    limit: int = 3,
    permitted_doc_ids: Sequence[str] | None = None,
) -> list[dict]:
    """分页读深某个文档的连续块。

    ⭐ 块 id 格式 `{doc_id}_chunk_{i}`（`app/knowledge/ingestion/ingest.py` 的承重墙约定）
       ⇒ 序号内嵌在 id 里，分页可以直接按序号取，不需要额外索引。

    :param doc_id: 归属文档 id
    :param chunk_offset: 起始块号
    :param limit: 读几块
    :param permitted_doc_ids: 检索范围（`None` = 不过滤）
    """
    if not doc_id:
        return []
    permitted_set = set(permitted_doc_ids) if permitted_doc_ids is not None else None
    if permitted_set is not None and doc_id not in permitted_set:
        # ⚠️ 与检索同一条权限边界：读深**不能**绕过检索范围。
        #   例外只有一个：**当前包自带**的知识（它随包发布，公开可读）。
        if not _is_pack_knowledge(doc_id):
            return []

    from app.packs.runtime import active_pack_id
    from app.knowledge.retrieval.vector_store import get_vector_store

    ids = [f"{doc_id}_chunk_{i}" for i in range(chunk_offset, chunk_offset + limit)]
    store = get_vector_store()
    pack_id = active_pack_id()
    rows: list[dict] = []
    # 包知识与用户文档在两个 collection 里 ⇒ 都要试
    for base in (PACK_KNOWLEDGE_COLLECTION_BASE, USER_DOCUMENTS_COLLECTION_BASE):
        try:
            found = store.get_by_ids(pack_id, base, ids)
        except Exception as e:
            logger.warning(
                "[kernel.knowledge] 读深失败（%s）%s: %s: %s", base, doc_id, type(e).__name__, e
            )
            continue
        if found:
            rows = found
            break

    out: list[dict] = []
    for row in rows:
        meta = row.get("metadata") or {}
        out.append({
            "index": int(str(row.get("id", "")).rsplit("_chunk_", 1)[-1])
            if "_chunk_" in str(row.get("id", "")) else 0,
            "id": row.get("id"),
            "title": meta.get("doc_name") or meta.get("name") or doc_id,
            "text": (row.get("document") or "").strip(),
        })
    out.sort(key=lambda c: c["index"])
    return out


def extract_citations(answer: str, retrieval_results: dict | None) -> list[dict]:
    """从答案里抽出**引用来源编号**，并与检索结果对齐。

    ⭐ 引用编号是**模型写出来的**（`[1]`、`[2]`…），所以这里做的是
       "答案里出现了哪些编号 ⇒ 这些编号对应哪条检索结果"。
       找不到对应结果的编号要**如实记下来**（`unknown`）——
       静默丢掉的话，"模型引用了一个不存在的来源"就永远查不出来。

    :param answer: 最终答案正文
    :param retrieval_results: state 里的 `retrieval_results`
    :return: `[{"index", "source", "cited", "known"}]`
    """
    entries = ((retrieval_results or {}).get("entries")) or []
    by_index: dict[int, dict] = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        raw_index = e.get("index")
        if raw_index is None:
            continue
        by_index[int(raw_index)] = e
    found = sorted({int(m) for m in re.findall(r"\[(\d+)\]", answer or "")})
    out: list[dict] = []
    for index in found:
        entry = by_index.get(index)
        out.append({
            "index": index,
            "source": (entry or {}).get("id", ""),
            "title": (entry or {}).get("title", ""),
            "doc_id": (entry or {}).get("doc_id", ""),
            "cited": True,
            "known": entry is not None,
        })
    return out


def format_entries(result: SearchResult) -> str:
    """把检索结果渲染成工具返回文本。

    ⭐ 格式约定（决策 29）：`[来源编号] (标题) 正文`。
       编号是模型在答案里引用时要用的 `[n]` ⇒ 编号必须与 `entries[].index` 一致。

    ⭐ 超长正文**折叠成标题清单**（决策 17）：折叠**不改号** ——
       编号被重新分配的话，模型之前引用的 `[3]` 就会指向另一条内容。
    """
    if not result.entries:
        # ⭐⭐ **失败 ≠ 没找到**（假否定）：检索路径全挂 ⇒ 系统不可用，
        #   不是"资料里没有"。早退成一句 "[KB_EMPTY] 知识库未命中"会把
        #   **系统故障说成知识缺失** ⇒ 模型会据此编一个"没有相关资料"的答案，
        #   而真相是"一条都没查到，因为检索挂了"。
        #   ⇒ 这一分支**不许**出现 `[KB_EMPTY]`（那是"检索跑了、真的没有"的信号）；
        #     改成显式的不可用说明。
        if result.failed_paths:
            return (
                "[降级] 检索路径不可用: " + ", ".join(result.failed_paths)
                + " —— 本轮没有取得任何知识库内容（不可用 ≠ 未命中）"
            )
        return "[KB_EMPTY] 知识库未命中相关内容"

    lines: list[str] = []
    folded: list[str] = []
    for entry in result.entries:
        lines.append(f"[{entry.index}] ({entry.title}) {entry.content}")
        if entry.truncated:
            folded.append(f"[{entry.index}] {entry.title}")
    if folded:
        lines.append("")
        lines.append("以下来源正文较长，已折叠（可用 document_read 读深）：")
        lines.extend(folded)
    if result.failed_paths:
        lines.append("")
        lines.append(f"[降级] 检索路径不可用: {', '.join(result.failed_paths)}")
    block = _format_ontology_block(result.ontology)
    if block:
        lines.append("")
        lines.append(block)
    return "\n".join(lines)


def _format_ontology_block(ontology_payload: dict | None) -> str:
    """把本体语义链接渲染成确定性文本块（规则证据编号 / 对齐复核警示）。"""
    if not isinstance(ontology_payload, dict) or not ontology_payload:
        return ""
    from app.knowledge.ontology_link import AlignmentHint, ConstraintHint, OntologyLinks

    try:
        links = OntologyLinks(
            constraints=tuple(
                ConstraintHint(**c) for c in ontology_payload.get("constraints") or [] if isinstance(c, dict)
            ),
            alignments=tuple(
                AlignmentHint(**a) for a in ontology_payload.get("alignments") or [] if isinstance(a, dict)
            ),
            evidence=tuple(str(x) for x in (ontology_payload.get("evidence") or [])),
            mechanism_refs=tuple(str(x) for x in (ontology_payload.get("mechanism_refs") or [])),
            error=str(ontology_payload.get("error") or ""),
        )
    except Exception:  # noqa: BLE001 - 形状不符只影响附加证据块，不影响答案
        return ""
    return links.render()
