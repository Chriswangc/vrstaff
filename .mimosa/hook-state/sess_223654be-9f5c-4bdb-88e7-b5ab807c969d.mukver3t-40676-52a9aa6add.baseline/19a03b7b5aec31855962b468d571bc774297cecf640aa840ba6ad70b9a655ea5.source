"""
================================================================
模块名: graph_rag.py
作用: 五路混合检索 — 向量 + BM25 + WeKnora + 图谱 + 动态扩展源 → RRF 融合 → 重排

设计思路:
  1. 为什么是多路？
     → 向量路: 理解语义（"网关"≈"gateway"），但错误码/工单号等专有 token 召回差
     → BM25 路: 精确匹配关键词，错误码/系统名/工单号靠它兜底
     → WeKnora 路: 跨项目/跨团队的外部知识库（bug 排查文档、架构图、运维 SOP）
     → 图谱路: 结构化关系扩展（支付网关→HAS_FEATURE→支付回调），补充事实上下文
     → 扩展源路: 用户在 UI 里挂的 MCP 服务器 / 自定义 API, 运行时动态接入
     → 各路互补覆盖更多 query 类型
  2. 检索流水线:
     召回: 各路独立, 失败互不影响
     融合: RRF（Reciprocal Rank Fusion, k=60）合并各路排名 → top-20
     重排: bge-reranker cross-encoder 精排 → top-5
     补充: 图谱邻居去重追加到最终结果（最多 top_k*2）
  3. 优雅降级（任一路异常不中断检索）:
     → 向量服务挂 → 其余路
     → BM25 索引缺 → 其余路
     → WeKnora 服务挂 → 跳过外部知识库
     → 扩展源挂 → 跳过扩展源
     → 重排服务挂 → 保持 RRF 顺序
     → 图谱查询挂 → 跳过图谱补充
  4. ⭐ 降级必须**可观测且区分故障与无命中**（AGENTS.md #14 的另一半）
     → 降级本身是对的; 但曾只有逐路 print, 没有汇总 —— 检索悄悄退化成
       只剩一两路时, 答案质量下降却零信号。
     → 关键区分: **抛异常**(故障) vs **没命中**(正常)。图谱路没有
       linked_entities、扩展源没配置, 都是正常的"无结果", 不该告警;
       向量路挂了却是故障, 必须报出来。
     → failed_paths 记录故障路径, 汇总时与"正常无命中"分开列出。
  5. Neo4j 驱动: 进程级单例（get_neo4j_driver），不 close
================================================================
"""

import asyncio
import logging
import re
from concurrent.futures import ThreadPoolExecutor

# 判定层 (System One 段落门控) — 模块级导入, 不用函数内延迟导入
# (约定 #12: 延迟导入会绕过测试的 monkeypatch, 也让替换实现变难)
from app.agents.judgment import rag_gate as judgment_gate
from app.config import settings
from app.kg.queries import get_entity_neighbors, get_neo4j_driver
from app.retrieval import reranker
from app.retrieval.bm25 import get_bm25
from app.retrieval.chroma_store import get_chroma_store
from app.retrieval.weknora_client import search_weknora

logger = logging.getLogger(__name__)

# 五路召回的路径名, 顺序必须与 hybrid_retrieve 里的 recall_lists 一致:
# 降级汇总按位置对齐, 改一处忘另一处会把告警指向错误的路径。
RECALL_PATHS = ("vector", "bm25", "weknora", "graph", "extension")


# ============================================================
# Query 补全 (错误码/工单号正则补全, 提升 BM25 召回率)
# ============================================================

# 纯数字 4 位 → 可能是错误码尾号 (ERR-SYS5001 → "5001")
_ERROR_CODE_TAIL = re.compile(r'(?<!\w)(\d{4})(?!\w)')
# 纯数字 7 位 → 可能是工单号尾号 (TKT-2024001 → "2024001")
_TICKET_TAIL = re.compile(r'(?<!\w)(\d{7})(?!\w)')


def _normalize_query(question: str) -> str:
    """补全用户输入的错误码/工单号前缀, 提升 BM25 精确匹配率

    用户常输入 "5001" 而非完整 "ERR-SYS5001", 此函数补全前缀:
    - 4 位数字 → 尝试补全为 ERR-* 格式 (追加原始 + 补全, 不替换)
    - 7 位数字 → 追加 TKT- 前缀

    策略: 不替换原始 query, 追加补全版本, 让 BM25 + 向量都能匹配
    """
    enhanced = question

    # 4 位数字 → 可能是错误码
    for match in _ERROR_CODE_TAIL.finditer(question):
        num = match.group(1)
        # 不替换, 追加补全版本
        enhanced += f' ERR-SYS{num}'

    # 7 位数字 → 可能是工单号
    for match in _TICKET_TAIL.finditer(question):
        num = match.group(1)
        enhanced += f' TKT-{num}'

    return enhanced


# ============================================================
# RRF 融合函数（纯函数，可单测）
# ============================================================

def rrf_fuse(
    ranked_lists: list[list[dict]],
    k: int = 60,
) -> list[dict]:
    """
    Reciprocal Rank Fusion — 多路排名融合

    对每个文档: score = Σ 1/(k + rank_i)
    rank_i 是该文档在第 i 路结果中的排名（从 0 开始）

    参数:
        ranked_lists: 多路检索结果，每路是 list[dict]，dict 必须有唯一 "content" 字段
        k: 平滑常数（标准值 60），越大则各路权重越均衡

    返回:
        融合后按 RRF 分数降序排列的 list[dict]，每项含 "content"/"source"/"rrf_score"
    """
    scores: dict[str, float] = {}
    docs: dict[str, dict] = {}

    for ranked in ranked_lists:
        for rank, item in enumerate(ranked):
            # ⚠️ 必须 `(item.get("content") or "")`: dict.get 的默认值只在
            # **键不存在**时生效, 键存在但值为 None 时照样返回 None,
            # 紧接着 [:100] 就抛 TypeError。
            # 任何一路的 content 为 None 都会让整条检索崩掉 —— 而这正是
            # "数据终于灌进来"之后才暴露的一类 bug (之前全是空结果, 走不到这行)。
            key = (item.get("content") or "")[:100]  # 用前 100 字符做去重 key
            if not key:
                continue
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            # 保留首次出现的完整 item
            if key not in docs:
                docs[key] = dict(item)

    # 按 RRF 分数降序
    sorted_keys = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
    result = []
    for key in sorted_keys:
        item = docs[key]
        item["rrf_score"] = round(scores[key], 6)
        result.append(item)
    return result


# ============================================================
# 三路混合检索
# ============================================================

def _run_async_extension_safe(coro, timeout: float = 30.0) -> list[dict]:
    """
    在可能已有 running event loop 的上下文中安全执行扩展源协程 (P0-08).

    - 无运行中 loop (同步 RAG 流程) → asyncio.run 直接执行
    - 已有 running loop (LangGraph astream 内) → ThreadPoolExecutor 里
      跑独立事件循环, 规避 "asyncio.run() cannot be called from a running loop"
    - 协程异常/超时 → 返回 [] (优雅降级, 与五路召回降级哲学一致)
    """
    async def _guarded():
        return await asyncio.wait_for(coro, timeout=timeout)

    try:
        try:
            asyncio.get_running_loop()
            with ThreadPoolExecutor(max_workers=1) as ex:
                return ex.submit(asyncio.run, _guarded()).result(timeout=timeout + 10)
        except RuntimeError:
            return asyncio.run(_guarded())
    except Exception as e:
        logger.warning("[graph_rag] 扩展源协程整体失败 (降级为空): %s: %s",
                       type(e).__name__, e)
        return []



def hybrid_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
    permitted_doc_ids: list[str] | None = None,
    user_id: str | None = None,
    user_roles: list[str] | None = None,
) -> dict:
    """
    四路混合检索 + RRF 融合 + 重排 (含文档权限过滤)

    流程:
      1. 召回: 向量路 top-20 + BM25 路 top-20 + WeKnora 路 top-15 + 图谱路 top-10
      2. 融合: RRF 合并四路 → top-20
      3. 重排: bge-reranker 精排 → top-5
      4. 图谱邻居去重追加到最终结果（最多 top_k*2）
      5. 构建上下文字符串

    权限过滤 (⭐ SPEC 2.3 节):
      permitted_doc_ids: 当前用户可访问的 doc_id 白名单. None 表示不过滤 (admin/系统路径).
      - ChromaDB `documents` 集合 where 下推: doc_id IN permitted_doc_ids
      - BM25: 二次兜底过滤 (BM25 索引不直接支持 metadata 查询)

    返回:
        {
            "vector_results": [...],
            "bm25_results": [...],
            "graph_results": [...],
            "weknora_results": [...],
            "merged": [...],         # 最终结果（重排+图谱补充后）
            "context_text": "...",   # LLM 上下文
            "reranked": bool,        # 是否经过重排
        }
    """
    vector_results = []
    bm25_results = []
    graph_results = []
    weknora_results = []
    # ⭐ 记录"哪一路**抛异常**了" —— 空结果既可能是"这路没命中"(正常),
    # 也可能是"这路挂了"(故障)。只统计空列表区分不了两者, 降级汇总就会把
    # 故障说成"正常无命中", 检索质量下降就成了无声故障。
    failed_paths: set[str] = set()

    # ⭐ Query 补全: 用户输入 "5001" → 补全为 "5001 ERR-SYS5001"
    enhanced_question = _normalize_query(question)

    # None = 未启用权限过滤 (内部调用/公开 FAQ); set = 启用, 空 set = 谁都看不到
    permitted_set = set(permitted_doc_ids) if permitted_doc_ids is not None else None

    # --- 路径 1: 向量召回（双集合：faqs 内置 + documents 用户导入, top-20）---
    try:
        store = get_chroma_store()
        for collection, source_tag in (("faqs", "vector"), ("documents", "doc")):
            try:
                where_filter = None
                if source_tag == "doc" and permitted_set is not None:
                    if not permitted_set:
                        continue
                    where_filter = {"doc_id": {"$in": list(permitted_set)}}
                # 向量检索用原始 question (语义检索不需要补全)
                vector_raw = store.search(
                    collection_name=collection,
                    query=question,
                    n_results=20,  # 召回量 10→20
                    where=where_filter,
                )
                if vector_raw["ids"] and vector_raw["ids"][0]:
                    for i, doc_id in enumerate(vector_raw["ids"][0]):
                        score = 1 - vector_raw["distances"][0][i]
                        doc = vector_raw["documents"][0][i] if vector_raw["documents"] else ""
                        # 二次兜底: 即使 where 失败, 业务层再校验 doc_id
                        if permitted_set is not None:
                            # doc_id 格式: "{doc_id}_chunk_{i}", 提取 doc_id
                            if "_chunk_" in doc_id:
                                owner = doc_id.rsplit("_chunk_", 1)[0]
                                if owner not in permitted_set:
                                    continue
                        vector_results.append({
                            "source": source_tag,
                            "id": doc_id,
                            "content": doc,
                            "score": round(score, 4),
                        })
            except Exception as e:
                # documents 集合可能不存在（尚未导入过文档），单独降级不影响 faqs。
                # ⚠️ 但集合级失败**也要登记**: 原本只有外层 except 会登记,
                # 于是"两个集合全挂"(向量路彻底不可用) 只留下两行 print,
                # 汇总却报"正常无命中" —— 检索退化成纯 BM25 无人知晓。
                logger.warning("[graph_rag] %s 集合检索失败（跳过）: %s",
                               collection, type(e).__name__)
                failed_paths.add("vector")
    except Exception as e:
        logger.warning("[graph_rag] 向量召回失败，降级为纯 BM25: %s", type(e).__name__)
        failed_paths.add("vector")

    # --- 路径 2: BM25 召回（rank_bm25 + jieba）---
    try:
        bm25 = get_bm25()
        bm25_raw = bm25.search(enhanced_question, top_k=20)  # BM25 用补全后的 query
        # ⭐ 索引**存在但为空**时, get_bm25() 不会报错 (文件读到了), 也不会
        # 打任何日志, 于是这路表现为"正常无命中"。但空索引 = 关键词路彻底
        # 失效 (错误码/工单号全靠它), 属于故障 —— 必须在这里识别。
        if not getattr(bm25, "ids", None):
            logger.error(
                "[graph_rag] BM25 索引为空, 关键词路已完全失效 "
                "(错误码/工单号将无法召回)。请运行 seed 重建索引。")
            failed_paths.add("bm25")
        for item in bm25_raw:
            bm25_id = item["id"]
            # 二次兜底: BM25 索引不直接支持 metadata, 业务层过滤
            if permitted_set is not None and "_chunk_" in bm25_id:
                owner = bm25_id.rsplit("_chunk_", 1)[0]
                if owner not in permitted_set:
                    continue
            bm25_results.append({
                "source": "bm25",
                "id": bm25_id,
                "content": item["text"],
                "score": item["score"],
            })
    except Exception as e:
        logger.warning("[graph_rag] BM25 召回失败: %s", type(e).__name__)
        failed_paths.add("bm25")

    # --- 路径 3: WeKnora 外部知识库（REST hybrid_search）---
    # 跨项目/跨团队的企业知识：bug 排查文档、架构图、运维 SOP
    # 失败时返回空列表，不中断整个检索管线（优雅降级）
    try:
        weknora_results = search_weknora(enhanced_question)  # WeKnora 用补全后的 query
    except Exception as e:
        logger.warning("[graph_rag] WeKnora 召回失败: %s", type(e).__name__)
        failed_paths.add("weknora")

    # --- 路径 4: 图谱召回（Neo4j 邻居关系, 参与RRF融合）---
    try:
        driver = get_neo4j_driver()  # 单例，不 close
        for entity in linked_entities:
            if not entity.get("linked"):
                continue
            canonical_name = entity["canonical"]
            entity_label = entity.get("label") or entity.get("type") or "Product"

            neighbors = get_entity_neighbors(
                driver,
                label=entity_label,
                name=canonical_name,
                limit=10,
            )

            for neighbor in neighbors:
                node = neighbor["node"]
                rel = neighbor["relationship"]
                # 覆盖所有节点类型的富文本字段
                content = (
                    node.get("description")
                    or node.get("answer")
                    or node.get("content")
                    or node.get("message")
                    or node.get("solution")
                    or node.get("responsibility")
                    or node.get("value")
                    or node.get("name", "")
                )
                graph_results.append({
                    "source": "graph",
                    "entity": canonical_name,
                    "related_entity": node.get("name", ""),
                    "relationship": rel,
                    "content": content,
                })
    except Exception as e:
        logger.warning("[graph_rag] 图谱召回失败: %s", type(e).__name__)
        failed_paths.add("graph")

    # --- 路径 5: 动态扩展源召回 (MCP / 自定义 API / 已启用扩展源) ---
    # 用户在 UI 中添加的 MCP 服务器或自定义 API, 动态加载并参与 RRF 融合
    extension_results: list[dict] = []
    # 必须先初始化: 未配置任何扩展源时 if ext_list 分支整个不执行,
    # 后面的读取会撞 UnboundLocalError
    extension_failed = False
    try:
        import asyncio

        from app.api.extensions import dispatch_query, list_enabled
        ext_list = list_enabled()
        if ext_list:
            # 串行执行 (避免并发 + 限流); 单源超时 10s
            async def _run_all():
                # ⚠️ 必须 nonlocal: 闭包里裸赋值会创建**局部**变量, 外层的
                # extension_failed 永远是 False, 故障统计静默失效 ——
                # 这类"看起来对但其实没生效"的 bug 最难发现。
                nonlocal extension_failed
                results = []
                for ext in ext_list:
                    # ⚠️ list_enabled() 返回的是 Extension (pydantic 模型), 不是 dict。
                    # 这里曾写成 ext['id'], 一旦走到异常分支就抛 TypeError,
                    # **把真正的 inner_e 盖掉** —— 排障时看到的是一个与根因
                    # 毫无关系的报错, 而真实的扩展源失败原因彻底丢失。
                    ext_id = getattr(ext, "id", "?")
                    try:
                        r = await asyncio.wait_for(
                            dispatch_query(ext, enhanced_question),
                            timeout=10.0,
                        )
                        results.extend(r)
                    except Exception as inner_e:
                        extension_failed = True
                        logger.warning(
                            "[graph_rag] 扩展源 %s 召回失败: %s: %s",
                            ext_id, type(inner_e).__name__, inner_e,
                        )
                return results

            extension_results = _run_async_extension_safe(_run_all(), timeout=30.0)
            # 空结果也可能是没配置任何扩展源 —— 那属正常, 不标故障。
            # 只有"配了却至少一个失败"才是故障。
            if extension_failed and ext_list:
                failed_paths.add("extension")
    except Exception as e:
        logger.warning("[graph_rag] 扩展源召回整体失败: %s: %s", type(e).__name__, e)
        failed_paths.add("extension")

    # --- 融合: RRF (五路: 向量 + BM25 + WeKnora + 图谱 + 扩展源) ---
    recall_lists = [vector_results, bm25_results, weknora_results, graph_results, extension_results]
    # 只用非空路融合
    non_empty = [lst for lst in recall_lists if lst]
    fused = rrf_fuse(non_empty, k=60)[:20] if non_empty else []  # RRF top-10→20

    # ⭐ 逐路 print 只留下零散日志, 没人看得出"五路里有几路已经死了"。
    # 必须区分两种空: **抛异常**(故障, 检索质量已降级) vs **没命中**(正常)。
    # 只按空列表统计会把故障报成"正常无命中", 那比不报更糟 —— 检索悄悄
    # 退化成只剩一两路, 答案质量下降却没有任何信号。
    # ⚠️ strict=True: 两者靠**位置**对应。加/减一路却忘了同步 RECALL_PATHS 时
    # 立刻 ValueError, 而不是静默把告警指向错误的路径 —— 后者更坏, 因为
    # 它会让排障沿着错误的线索跑很久。
    _live = [n for n, lst in zip(RECALL_PATHS, recall_lists, strict=True) if lst]
    _empty = [n for n, lst in zip(RECALL_PATHS, recall_lists, strict=True) if not lst]
    if _empty:
        logger.warning(
            "[graph_rag] 召回路径 %d/%d 路无结果: 故障=%s 正常无命中=%s 存活=%s",
            len(_empty), len(RECALL_PATHS),
            sorted(failed_paths) or "无", sorted(set(_empty) - failed_paths) or "无", _live,
        )
    if not non_empty:
        logger.error(
            "[graph_rag] 全部 %d 路召回均为空, 检索已完全降级 (故障路径: %s)",
            len(RECALL_PATHS), sorted(failed_paths) or "无 (正常无命中)",
        )

    # --- 重排: bge-reranker cross-encoder ---
    reranked = False
    if fused:
        try:
            # 提取文档文本用于重排
            doc_texts = [item.get("content", "") for item in fused]
            rerank_result = reranker.rerank(question, doc_texts, top_n=len(fused))
            # 按重排分数重新排序
            index_map = {r["index"]: r["relevance_score"] for r in rerank_result}
            for i, item in enumerate(fused):
                item["rerank_score"] = index_map.get(i, 0.0)
            fused.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
            reranked = True
        except Exception as e:
            # ⚠️ 重排降级**不在**五路召回汇总里, 但同样静默降低答案质量
            # (少了精排, 拿 RRF 原始顺序直接生成)。所以必须单独报出来。
            logger.warning("[graph_rag] 重排服务不可用, 保持 RRF 顺序 (答案质量降级): %s: %s",
                           type(e).__name__, e)
            # 降级: 不重排，fused 已经是 RRF 顺序

    # --- 判定模型段落门控 (System One, 可选) ---
    # ⭐ 位置在**权限过滤之后**、重排之后。权限过滤(permitted_doc_ids 下推
    #   Chroma/BM25/Neo4j)已在上面的各路召回里完成, 门控只对**已授权**段落
    #   做判定 —— 门控绝不能成为绕过权限的通道, 所以这个顺序不能挪。
    # 门控是过滤器不是安全边界: 分数低于阈值的段落仍会进 prompt。
    gate_stats: dict = {}
    if settings.JUDGMENT_ENABLED and settings.JUDGMENT_RAG_GATE_ENABLED and fused:
        gated = judgment_gate.gate_passages(question, fused)
        if gated is not None:
            # include 优先, 冲突块紧随其后, 其余丢弃
            order = {
                judgment_gate.ROUTE_INCLUDE: 0,
                judgment_gate.ROUTE_CONFLICT: 1,
            }
            fused = sorted(
                gated,
                key=lambda item: order.get(item.get("judgment_route"), 2),
            )
            gate_stats = judgment_gate.gate_stats(fused)
            # 判定门控是**正常状态**输出 (不是降级), 用 info 而非 warning
            logger.info("[graph_rag] 判定段落门控: %s", gate_stats)
        else:
            gate_stats = {"unavailable": 1}
            logger.info("[graph_rag] 判定段落门控不可用，保持 RRF+重排顺序")

    # 截断到 top_k
    merged = fused[:top_k]

    # 图谱结果去重追加（作为额外上下文补充, 不超过 top_k*2）
    seen = {(item.get("content") or "")[:100] for item in merged}
    for item in graph_results:
        key = (item.get("content") or "")[:100]
        if not key:
            continue
        if key not in seen and len(merged) < top_k * 2:
            seen.add(key)
            merged.append(item)

    context_text = _build_context_text(merged)

    return {
        "vector_results": vector_results,
        "bm25_results": bm25_results,
        "graph_results": graph_results,
        "weknora_results": weknora_results,
        "merged": merged,
        "context_text": context_text,
        "reranked": reranked,
        # 门控统计 (仅判定接入开启时有内容) — 供 /api/traces 观测
        "judgment_gate_stats": gate_stats,
    }


def _build_context_text(results: list[dict]) -> str:
    """
    将检索结果拼接为 LLM 可用的上下文字符串

    每个结果以编号和来源标注，便于 LLM 理解
    """
    if not results:
        return "未找到相关上下文信息。"

    parts = []
    for i, r in enumerate(results):
        source = r.get("source", "")
        if source == "vector":
            source_label = "向量检索"
        elif source == "doc":
            source_label = "导入文档"
        elif source == "bm25":
            source_label = "关键词检索"
        elif source == "graph":
            source_label = "知识图谱"
        elif source == "weknora":
            source_label = "外部知识库"
        else:
            source_label = source
        content = r.get("content", "")
        if content:
            parts.append(f"[{i+1}] ({source_label}) {content}")

    return "\n\n".join(parts)


def grounded_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
    permitted_doc_ids: list[str] | None = None,
    user_id: str | None = None,
    user_roles: list[str] | None = None,
) -> dict:
    """
    Grounded-ReAct 检索策略 (支持文档权限过滤)

    与 hybrid_retrieve 的区别:
    - 强制检索基线（不可跳过）
    - 检索结果为空时标记为高风险
    - 返回富上下文供 LLM 判断是否需要 ReAct 多跳

    返回:
        {
            ...hybrid_retrieve 的字段,
            "has_results": bool,
            "is_high_risk": bool,
        }
    """
    results = hybrid_retrieve(
        question, linked_entities, top_k,
        permitted_doc_ids=permitted_doc_ids,
        user_id=user_id,
        user_roles=user_roles,
    )

    has_results = len(results["merged"]) > 0
    is_high_risk = not has_results

    return {
        **results,
        "has_results": has_results,
        "is_high_risk": is_high_risk,
    }
