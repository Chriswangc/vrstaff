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
import hashlib
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

# 判定层 (System One 段落门控) — 模块级导入, 不用函数内延迟导入
# (约定 #12: 延迟导入会绕过测试的 monkeypatch, 也让替换实现变难)
from app.agents.judgment import rag_gate as judgment_gate
from app.config import settings
from app.kg.queries import get_entity_neighbors_batch, get_neo4j_driver
from app.permissions.retrieval_filter import filter_visible_nodes
from app.retrieval import reranker
from app.retrieval.bm25 import get_bm25
from app.retrieval.chroma_store import get_chroma_store
from app.retrieval.context_index import build_context_text
from app.retrieval.source_names import derive_source_name
from app.retrieval.weknora_client import search_weknora
from app.utils.watchdog import call_with_budget

logger = logging.getLogger(__name__)

# 五路召回的路径名, 顺序必须与 hybrid_retrieve 里的 recall_lists 一致:
# 降级汇总按位置对齐, 改一处忘另一处会把告警指向错误的路径。
RECALL_PATHS = ("vector", "bm25", "weknora", "graph", "extension")

# 未参与重排的候选在**排序比较**时用的哨兵值。
# ⭐ 为什么需要它、为什么不用 0.0:
#   cross-encoder(bge-reranker-v2-m3) 输出的是 **logit, 可以为负**。
#   重排只覆盖 RRF 头部 top_n 条, 其余候选"没被打分" —— 它们没有分数, 而不是
#   得了 0.0 分。之前用 0.0 当默认值, 于是"负分的真候选"排在"没被打分的候选"
#   之后 → 精排把最相关的反而推到了 top_k 之外, 而 reranked 仍对外报 True。
#   用一个**有限负数**而不是 float("-inf"): -inf 进 JSON 会写成 -Infinity,
#   那是**非法 JSON**, 会污染 trace/接口响应。
#   ⭐ 这个值只用于 sort 的比较键, **绝不写进 item** —— 未打分项不带
#   rerank_score 字段(见下面的排序块)。
_UNSCORED_RERANK_SCORE = -1e9

# ============================================================
# ⭐ 每条召回路径的**权限范围策略** —— 声明式, 不是实现细节
# ============================================================
# 为什么需要这张表:
#   permitted_doc_ids 只在向量/BM25/图谱三路的代码里出现过。WeKnora 与扩展源
#   从来不读它, 而调用方读代码时看到的是"五路都参与权限过滤"的印象 ——
#   事实是其中两路**在任何 scope 下都不参与**。这正是 §8.1 守不住的原因:
#   "每个调用点都传 scope"(不变量 1) 与 "每条路径都读 scope"(不变量 2)
#   是两件不同的事, 只测前者, WeKnora 这类漏洞永远测不出来。
#
# 策略取值:
#   "scoped" —— 该路径按 permitted_set 过滤
#   "exempt" —— 该路径**不**按 permitted_set 过滤, 必须在 reason 里写明为什么
#
# ⚠️ exempt 本身不是缺陷, **静默**豁免才是: 读者分不清"这条路有权限模型"
#   和"这条路忘了查"。所以豁免必须声明, 并且 hybrid_retrieve 会在有 scope 时
#   把豁免路径打进返回值的 scope_exempt_paths, 供测试与 trace 断言。
#   新增第 6 路时若忘记在这里登记, tests/test_recall_scope_policy.py 会红。
RECALL_SCOPE_POLICY: dict[str, tuple[str, str]] = {
    "vector": (
        "scoped",
        "documents 集合按 doc_id 下推 + 二次兜底; faqs 见 FAQ_SCOPE_POLICY",
    ),
    "bm25": (
        "scoped",
        "带 _chunk_ 的 id 按所属 doc_id 过滤; faqs 条目见 FAQ_SCOPE_POLICY",
    ),
    "graph": (
        "scoped",
        "按节点 source_doc_ids 与 permitted_set 求交, 命中数变化会记日志",
    ),
    "weknora": (
        "exempt",
        "外部企业知识库, 返回项没有本系统 doc_id, 无从按 permitted_doc_ids 过滤; "
        "单租户部署下视为全员可见的企业内部资料",
    ),
    "extension": (
        "exempt",
        "用户在 UI 里自行配置的 MCP/API 源, 由配置者自己决定可见范围, "
        "不经本系统的文档权限模型",
    ),
}

# 种子 FAQ 的范围策略 (P2): faqs 集合由 seed_data.py 写入, 是全员共享的
# 预置知识, 不属于"用户导入的文档"。以前它是在过滤代码里被**隐式**跳过的,
# 于是 §8.1 那句 "[] = 过滤掉全部" 长期是假的。现在豁免写在这里, 且
# seed_data.py 会给 faqs 元数据写 is_public=True —— 生效与声明终于一致。
FAQ_SCOPE_POLICY = "exempt: 预置 FAQ, 全员共享 (元数据已标 is_public=True)"


# ============================================================
# Query 补全 (错误码/工单号正则补全, 提升 BM25 召回率)
# ============================================================

# 纯数字 4 位 → 可能是错误码尾号 (ERR-SYS5001 → "5001")
_ERROR_CODE_TAIL = re.compile(r'(?<!\w)(\d{4})(?!\w)')
# 纯数字 7 位 → 可能是工单号尾号 (TKT-2024001 → "2024001")
_TICKET_TAIL = re.compile(r'(?<!\w)(\d{7})(?!\w)')

# ⚠️⭐ 上下文门控 —— **补全只在问题本身表明"这是错误码/工单"时才做**。
#   这不是优化项, 是修 bug: 旧实现对**任意** 4 位数字无条件补 ERR-SYS 前缀,
#   而 `(?<!\w)(\d{4})(?!\w)` 会命中金额、年份、数量、单号里的一切四位数。
#   可复现的失败链路:
#       问「报销金额 5001 元的审批流程」
#         → BM25 query 被追加 " ERR-SYS5001"
#         → 种子库里真实存在的 ERR-SYS5001 错误码 FAQ 被**强召回**
#         → 无关的错误码语料作为 [n] 依据进 prompt
#         → 模型答非所问, 而且**带着看似有据的引用编号**
#   这不是模型幻觉, 是检索层喂错了证据 —— 而且喂得"很有据", 最难被发现。
#
#   漏补全 vs 误补全, 方向不对称:
#     漏补全 → 用户重打一次 "ERR-SYS5001" 就好, 可恢复, 且只是少召回
#     误补全 → 答案里混入不相干的证据, **用户无从察觉**
#   所以门控宁可收紧。
_ERROR_HINT = re.compile(r'err|code|错误|报错|异常|故障', re.IGNORECASE)
_TICKET_HINT = re.compile(r'tkt[-_]|ticket|工单', re.IGNORECASE)
# 裸编号逃生口: 用户只贴了一个编号本身 ("5001"), 没有上下文可用。
#   此时补全是唯一能让检索命中的办法, 必须放行 —— 否则门控把主场景也堵死了。
_BARE_CODE = re.compile(r'^\d{4}$')
_BARE_TICKET = re.compile(r'^\d{7}$')


def _normalize_query(question: str) -> str:
    """补全用户输入的错误码/工单号前缀, 提升 BM25 精确匹配率

    用户常输入 "5001" 而非完整 "ERR-SYS5001", 此函数补全前缀:
    - 4 位数字 → 尝试补全为 ERR-* 格式 (追加原始 + 补全, 不替换)
    - 7 位数字 → 追加 TKT- 前缀

    **门控 (关键)**: 只在满足下列之一时才补全
      1. 问题里出现错误码语境词 (ERR / code / 错误 / 报错 / 异常 / 故障)
      2. 问题里出现工单语境词 (TKT- / ticket / 工单)
      3. 问题**整体**就是一个裸编号 (逃生口)

    策略: 不替换原始 query, 追加补全版本, 让 BM25 + 向量都能匹配
    """
    enhanced = question
    stripped = question.strip()

    expand_err = bool(_ERROR_HINT.search(question)) or bool(_BARE_CODE.match(stripped))
    expand_tkt = bool(_TICKET_HINT.search(question)) or bool(_BARE_TICKET.match(stripped))

    # 4 位数字 → 可能是错误码
    if expand_err:
        for match in _ERROR_CODE_TAIL.finditer(question):
            num = match.group(1)
            # 不替换, 追加补全版本
            enhanced += f' ERR-SYS{num}'

    # 7 位数字 → 可能是工单号
    if expand_tkt:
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
            #
            # ⭐ 去重键 id 优先 (P9, ai-system-optimization-2026-10-04 §遗留;
            #   2026-11-06 批次 8-AH 实施, 多跳套件当闸):
            #   曾经 key = content[:100] —— 不同事实只要**前 100 字符相同**
            #   就被当成同一条合并, RRF 分数灌进同一个桶, 排名被挤压。
            #   三级键: ① 有 id ⇒ id 是身份; ② 无 id ⇒ **全文摘要**做键
            #   (前缀 100 会把"同前缀不同事实"错误合并; 全文相同才算同一条,
            #   跨路真重复仍被合并); ③ 空 content ⇒ 跳过 (历史行为)。
            #   守卫: tests/retrieval/test_rrf_dedup_key_guard.py
            item_id = item.get("id")
            content = item.get("content") or ""
            if item_id is not None:
                key = str(item_id)
            elif content:
                key = "c:" + hashlib.sha256(content.encode("utf-8")).hexdigest()
            else:
                key = ""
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


def _usable_items(items: list[dict]) -> list[dict]:
    """一路召回里**真正能进 prompt** 的条目: content 非空。

    ⭐ 为什么不能只看"这一路返回了东西"(2026-10-20 修复, 浏览器级回归实测):
      降级汇总原本用 `if lst` 判断某路"存活"还是"无命中"。但**有条目 ≠
      有内容**: Milvus 的 search 不传 output_fields 时只回主键, 于是向量路
      返回 20 个 id、每个 item 的 content 都是空串。
      后果是三重谎报:
        · 融合层: rrf_fuse 把空 content 全部丢弃 → 融合结果为空
        · 汇总层: 向量路被列为"存活" —— 它明明一条都没贡献
        · 用户层: "知识库中没有找到相关系统文档" + 转人工
      而向量路其实"活着", 只是**正文在传输链路上丢了**。这必须报成故障,
      否则"检索恒空"永远查不出来。

    判据: content 去空白后非空。纯空白串与 None 一视同仁。
    """
    return [it for it in items if (it.get("content") or "").strip()]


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



# ============================================================
# 五路召回 worker (并发化 2026-10-01)
# ============================================================
# 五路原本是 hybrid_retrieve 里五个顺序 try 块, 总耗时 = 各路之和, 任一路
# 变慢 (Neo4j 卡 24-30s / WeKnora 慢) 都全额计入 TTFT。各路互不依赖
# (只吃入参, 唯一汇合点是 RRF 融合), 因此抽成独立 worker 交给线程池并发。
#
# ⚠️ 语义约束 (守卫: tests/test_graph_rag_parallel.py + test_recall_scope_policy.py):
#   1. 每个 worker **自吞异常**并返回 failed 标记 —— 降级登记语义逐字保留
#   2. permitted_set 仍由每个本地路 worker 自行读取 (召回范围不变量 2)
#   3. worker 内只引用**模块级**名字 (get_chroma_store/get_bm25/...),
#      测试的 monkeypatch 才能照常拦截
# ============================================================

def _recall_vector(question: str, permitted_set: set[str] | None) -> dict:
    """路径 1: 向量召回（双集合：faqs 内置 + documents 用户导入, top-20）"""
    results: list[dict] = []
    failed_collections: set[str] = set()
    ok_collections: set[str] = set()
    failed = False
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
                    ok_collections.add(collection)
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
                        # ⭐ 透传 metadata: 引用溯源要靠它拿到 doc_id/doc_name,
                        #   否则下游只能拿到 "{doc_id}_chunk_{i}" 这种分块 id,
                        #   既显示不出文档名, 也无法跳转到知识库的对应行。
                        #   ⚠️ metadatas 长度不一定与 ids 对齐 (降级写入时可能缺失),
                        #   所以逐条防御性取值, 不能直接按下标硬取。
                        metas = vector_raw.get("metadatas") or []
                        meta = metas[0][i] if metas and i < len(metas[0]) else None
                        meta = meta if isinstance(meta, dict) else {}
                        results.append({
                            "source": source_tag,
                            "id": doc_id,
                            "content": doc,
                            "score": round(score, 4),
                            "metadata": meta,
                            # 预先解析出归属文档: 导入文档的块 id 带 "_chunk_",
                            # faqs 集合的 id 本身就是 "faq-N", 不属于文档库。
                            "doc_id": meta.get("doc_id") or (
                                doc_id.rsplit("_chunk_", 1)[0]
                                if "_chunk_" in doc_id else ""
                            ),
                            # ⭐ 展示名走共享派生（与 BM25 构建期同一个函数）,
                            #   避免同一条记录因"哪一路赢了 RRF"显示两个标题。
                            #   FAQ 没有 doc_name, 会落到 question —— 见 source_names.py。
                            "doc_name": derive_source_name(meta),
                        })
            except Exception as e:
                # documents 集合可能不存在（尚未导入过文档），单独降级不影响 faqs。
                # ⚠️ 但集合级失败**也要登记**: 原本只有外层 except 会登记,
                # 于是"两个集合全挂"(向量路彻底不可用) 只留下两行 print,
                # 汇总却报"正常无命中" —— 检索退化成纯 BM25 无人知晓。
                logger.warning("[graph_rag] %s 集合检索失败（跳过）: %s",
                               collection, type(e).__name__)
                # ⚠️ 只登记**集合名**, 不登记 "vector":
                #   faqs 成功、documents 失败时, 向量路其实还活着(有 faqs 结果),
                #   直接 add("vector") 会让汇总把同一路径同时列进"故障"和"存活",
                #   读日志的人反而不知道该信哪一列。
                #   真正整条向量路死掉的情况, 由 hybrid_retrieve 里的
                #   vector_all_dead 判定, 它看的是**两个集合是否一个都没成功**。
                failed_collections.add(collection)
    except Exception as e:
        logger.warning("[graph_rag] 向量召回失败，降级为纯 BM25: %s", type(e).__name__)
        failed = True
    return {
        "results": results,
        "failed_collections": failed_collections,
        "ok_collections": ok_collections,
        "failed": failed,
    }


def _recall_bm25(enhanced_question: str, permitted_set: set[str] | None) -> dict:
    """路径 2: BM25 召回（rank_bm25 + jieba）"""
    results: list[dict] = []
    failed = False
    try:
        # ⚠️ 索引加载要预算: 索引文件在 D: 上, 外接盘链路复位时读它会
        #   **永不返回**而不是抛异常 → 整个检索请求挂死(见 watchdog.py 头注释)。
        #   超时 → 这一路按故障处理, 其余路继续作答。
        bm25 = call_with_budget(
            get_bm25,
            settings.BM25_INDEX_LOAD_BUDGET,
            "BM25 索引加载",
            default=None,
        )
        if bm25 is None:
            raise RuntimeError(
                f"BM25 索引加载失败或超过 {settings.BM25_INDEX_LOAD_BUDGET}s 预算"
            )
        bm25_raw = bm25.search(enhanced_question, top_k=20)  # BM25 用补全后的 query
        # ⭐ 索引**存在但为空**时, get_bm25() 不会报错 (文件读到了), 也不会
        # 打任何日志, 于是这路表现为"正常无命中"。但空索引 = 关键词路彻底
        # 失效 (错误码/工单号全靠它), 属于故障 —— 必须在这里识别。
        if not getattr(bm25, "ids", None):
            logger.error(
                "[graph_rag] BM25 索引为空, 关键词路已完全失效 "
                "(错误码/工单号将无法召回)。请运行 seed 重建索引。")
            failed = True
        for item in bm25_raw:
            bm25_id = item["id"]
            # 二次兜底: BM25 索引不直接支持 metadata, 业务层过滤
            if permitted_set is not None and "_chunk_" in bm25_id:
                owner = bm25_id.rsplit("_chunk_", 1)[0]
                if owner not in permitted_set:
                    continue
            results.append({
                "source": "bm25",
                "id": bm25_id,
                "content": item["text"],
                "score": item["score"],
                # 与向量路同口径: 从分块 id 反解归属文档, 供引用溯源跳转。
                # faqs 的 id 是 "faq-N"(无 "_chunk_"), 不属于文档库, doc_id 留空。
                "doc_id": (
                    bm25_id.rsplit("_chunk_", 1)[0] if "_chunk_" in bm25_id else ""
                ),
                # ⭐ 展示名**在索引构建期就存好了**(format 3 的 names 字段),
                #   由与向量路同一个 derive_source_name 从同一份 metadata 派生。
                #   `(item.get("name") or "")`: format 2 旧索引没有这个键,
                #   且值可能是 None —— get 的默认值对 None 不生效(约定 #11.2)。
                #   ⚠️ doc_id 为空的 FAQ 这条链救不了它(chat.py 会先按空 doc_id
                #   查 documents 表, 查不到), 所以 FAQ 的标题只能靠这里。
                "doc_name": (item.get("name") or "").strip(),
            })
    except Exception as e:
        logger.warning("[graph_rag] BM25 召回失败: %s", type(e).__name__)
        failed = True
    return {"results": results, "failed": failed}


def _recall_weknora(enhanced_question: str) -> dict:
    """路径 3: WeKnora 外部知识库（REST hybrid_search）"""
    # 跨项目/跨团队的企业知识：bug 排查文档、架构图、运维 SOP
    # 失败时返回空列表，不中断整个检索管线（优雅降级）
    results: list[dict] = []
    failed = False
    try:
        results = search_weknora(enhanced_question)  # WeKnora 用补全后的 query
    except Exception as e:
        logger.warning("[graph_rag] WeKnora 召回失败: %s", type(e).__name__)
        failed = True
    return {"results": results, "failed": failed}


def _recall_graph(linked_entities: list[dict], permitted_set: set[str] | None,
                  user_id: str | None) -> dict:
    """路径 4: 图谱召回（Neo4j 邻居关系, 参与RRF融合）"""
    results: list[dict] = []
    failed = False
    # ⚠️ 必须做权限二次校验。图谱路的节点属性里带 source_doc_ids(来自用户导入
    #   的文档), 而这些节点的富文本字段(描述/答案/解决方案)会进 context_text
    #   → prompt。向量路与 BM25 路都有 permitted_set 过滤, 图谱路原本**没有** ——
    #   同一个 permitted_doc_ids 下, 机密文档的实体描述照样能被 LLM 读到。
    #   规则实现在 permissions/retrieval_filter.py, 不在这里内联(AGENTS.md #9)。
    graph_nodes_filtered = 0
    try:
        driver = get_neo4j_driver()  # 单例，不 close
        # ⭐ 批量邻居查询: 按 label 分组 UNWIND, N 实体 → label 数次往返
        #   (返回形状与逐个调 get_entity_neighbors 一致, 消费方零改动)
        #
        # ⚠️ 必须有预算: neo4j 驱动的 `session.run` **没有默认执行超时**
        #   (connection_timeout 只管建连, acquisition_timeout 只管取连接)。
        #   Neo4j "连得上但不返回"时这一行会永远阻塞 → 五路召回的线程池
        #   shutdown(wait=True) 跟着一起等 → 检索请求整个挂死,
        #   而 except 降级分支成了死代码(见 watchdog.py 头注释)。
        neighbors_by_entity = call_with_budget(
            lambda: get_entity_neighbors_batch(
                driver,
                [
                    {
                        "label": entity.get("label") or entity.get("type") or "Product",
                        "canonical": entity["canonical"],
                        "linked": entity.get("linked"),
                    }
                    for entity in linked_entities
                ],
                limit=10,
                # ⭐ Cypher 下推 (2026-12-05 评审修复 P0): 两端都按权限裁。
                #   · 邻居: 减少召回量; 下面 filter_visible_nodes 再校验一次 (两层)
                #   · 起点: **只有这一层** —— 二次校验只作用于邻居, 起点若是从
                #     私密文档抽出的实体, "它和哪些公开节点有关系"本身就是泄露
                permitted_doc_ids=(
                    list(permitted_set) if permitted_set is not None else None
                ),
                user_id=user_id,
            ),
            settings.NEO4J_QUERY_BUDGET,
            "Neo4j 图谱召回",
            default=None,
        )
        if neighbors_by_entity is None:
            raise RuntimeError(
                f"Neo4j 图谱召回失败或超过 {settings.NEO4J_QUERY_BUDGET}s 预算"
            )
        for entity in linked_entities:
            if not entity.get("linked"):
                continue
            canonical_name = entity["canonical"]

            neighbors = neighbors_by_entity.get(canonical_name, [])

            # 先按权限裁掉无权节点, 再取内容 —— 顺序不能反:
            # 反了就是"先把无权内容读进内存再判断要不要用", 一旦后续
            # 有人给这段加日志/埋点, 无权内容就泄出去了。
            raw_nodes = [n["node"] for n in neighbors]
            visible = filter_visible_nodes(
                raw_nodes,
                list(permitted_set) if permitted_set is not None else None,
                user_id or "",
            )
            graph_nodes_filtered += len(raw_nodes) - len(visible)
            allowed_ids = {id(n) for n in visible}

            for neighbor in neighbors:
                if id(neighbor["node"]) not in allowed_ids:
                    continue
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
                results.append({
                    "source": "graph",
                    "entity": canonical_name,
                    "related_entity": node.get("name", ""),
                    "relationship": rel,
                    "content": content,
                })
        if graph_nodes_filtered:
            # 过滤条数必须报出来: 否则"图谱召回结果突然变少"无法区分是
            # 权限裁剪(正常)还是查询本身召回变少(故障)
            logger.info(
                "[graph_rag] 图谱权限过滤: 隐藏 %d 个无权节点", graph_nodes_filtered)
    except Exception as e:
        logger.warning("[graph_rag] 图谱召回失败: %s", type(e).__name__)
        failed = True
    return {"results": results, "failed": failed}


def _recall_extensions(enhanced_question: str) -> dict:
    """路径 5: 动态扩展源召回 (MCP / 自定义 API / 已启用扩展源)"""
    results: list[dict] = []
    failed = False
    # 用户在 UI 中添加的 MCP 服务器或自定义 API, 动态加载并参与 RRF 融合
    try:
        from app.api.extensions import dispatch_query, list_enabled
        ext_list = list_enabled()
        # ⭐ WeKnora **不重复查**: 它已经有专属的第 3 路(_recall_weknora)。
        #   扩展表里那条 weknora 行是内置种子(enabled=1), 于是路径 5 会
        #   再查一遍 —— 同一份网络请求打两次(实测日志里每轮出现两次
        #   "[weknora] 全部 3 个知识库均检索失败"), 纯属浪费。
        #   ⚠️ ext 可能是 dict 也可能是 Extension 对象 —— 用 getattr 判 type
        #   对 dict 恒为 None, 过滤会**静默失效**(重复查还在发生)。
        ext_list = [
            e for e in ext_list
            if (e.get("type") if isinstance(e, dict) else getattr(e, "type", None))
            != "weknora"
        ]
        if ext_list:
            # 串行执行 (避免并发 + 限流); 单源超时 10s
            async def _run_all():
                # ⭐ 混装 _EXTENSION_FAILED_SENTINEL 哨兵 → list[Any] (消费方按身份判)
                results_inner: list[Any] = []
                inner_failed = False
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
                        results_inner.extend(r)
                    except Exception as inner_e:
                        inner_failed = True
                        logger.warning(
                            "[graph_rag] 扩展源 %s 召回失败: %s: %s",
                            ext_id, type(inner_e).__name__, inner_e,
                        )
                if inner_failed:
                    # 用哨兵把"至少一个源失败"带回调用方 —— 比闭包 nonlocal
                    # 更直白: worker 的返回值本身就是跨线程边界。
                    # (哨兵对象与 dict 混装 —— results_inner 的消费方按身份判哨兵;
                    #  mypy: results_inner 标注见函数头)
                    results_inner.append(_EXTENSION_FAILED_SENTINEL)
                return results_inner

            ext_results = _run_async_extension_safe(_run_all(), timeout=30.0)
            # 分离哨兵与真实结果 (未配置任何扩展源 → 空列表, 正常不标故障)
            results = [r for r in ext_results if r is not _EXTENSION_FAILED_SENTINEL]
            if _EXTENSION_FAILED_SENTINEL in ext_results:
                # 只有"配了却至少一个失败"才是故障。
                failed = True
    except Exception as e:
        logger.warning("[graph_rag] 扩展源召回整体失败: %s: %s", type(e).__name__, e)
        failed = True
    return {"results": results, "failed": failed}


class _ExtensionFailed:
    """扩展源"至少一源失败"的哨兵 (不进召回结果)"""


_EXTENSION_FAILED_SENTINEL = _ExtensionFailed()


def hybrid_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
    *,
    permitted_doc_ids: list[str] | None,
    user_id: str | None = None,
    user_roles: list[str] | None = None,
) -> dict:
    """
    五路混合检索 + RRF 融合 + 重排 (含文档权限过滤)

    流程:
      1. 召回: 向量路 top-20 + BM25 路 top-20 + WeKnora 路 top-15 + 图谱路 top-10
      2. 融合: RRF 合并五路 → top-20
      3. 重排: bge-reranker 精排 → top-5
      4. 图谱邻居去重追加到最终结果（最多 top_k*2）
      5. 构建上下文字符串

    权限过滤 (⭐ SPEC 2.3 节):
      permitted_doc_ids: 当前用户可访问的 doc_id 白名单, **无默认值, 必填**。
      - None 表示"调用方显式声明本次不过滤"(仅限无用户上下文的内部调用)
      - []   表示用户对所有文档都无权 → 过滤掉全部用户文档
      - [..] 白名单
      - faqs 与 weknora/extension 的豁免见 RECALL_SCOPE_POLICY / FAQ_SCOPE_POLICY

    ⚠️ 为什么 permitted_doc_ids 是**必填**而不是可选:
      它的缺省值是**宽松**的那一态(None = 不过滤), 于是"忘了传"与"显式要全量"
      在代码里长得一模一样, 读代码的人无法分辨。仓库里真实发生过一次:
      diagnostic_tools.py 的 search_kb_tool 漏传, 零权限用户因此拿到全量语料,
      而 AGENTS.md §8.1 声称该参数的唯一合法来源是 registry.py —— 两处对同一条
      不变量的陈述互相矛盾, 谁也没发现。改成关键字必填后, 漏传是 TypeError,
      "忘记收紧权限"与"故意不过滤"在 diff 里一眼可辨。
      守卫测试见 tests/test_permissions_semantics.py::TestNoCallSiteOmitsScope。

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
    # 集合级故障单独登记: faqs/documents 任一失败都要能报出来,
    # 但不能因此判定整条"vector"路已死(见下面 failed_collections.add 处)
    failed_collections: set[str] = set()
    # 本次向量路真正成功过的集合 —— 用于判定"整条路是否已死"
    vector_ok_collections: set[str] = set()

    # ⭐ Query 补全: 用户输入 "5001" → 补全为 "5001 ERR-SYS5001"
    enhanced_question = _normalize_query(question)

    # None = 未启用权限过滤 (内部调用/公开 FAQ); set = 启用, 空 set = 谁都看不到
    permitted_set = set(permitted_doc_ids) if permitted_doc_ids is not None else None

    # ⭐ 范围豁免必须**可观测**, 不能只是代码里"恰好没查"。
    #    有 scope 时把豁免路径写进返回值: 测试据此断言"每条路要么受控、要么已声明",
    #    /api/traces 也能显示"这次检索有 N 路不受文档权限约束"。
    #    静默豁免是这次修复的真正对象 —— 加权过滤前后的差别就在这里。
    scope_exempt_paths: list[str] = []
    if permitted_set is not None:
        scope_exempt_paths = [
            name for name in RECALL_PATHS if RECALL_SCOPE_POLICY.get(name, ("", ""))[0] == "exempt"
        ]
        if scope_exempt_paths:
            logger.info(
                "[graph_rag] 权限范围豁免: %s 不按 permitted_doc_ids 过滤 (%s)。"
                "豁免原因见 RECALL_SCOPE_POLICY, 新增召回路径须在 tests/test_recall_scope_policy.py 登记。",
                scope_exempt_paths,
                [RECALL_SCOPE_POLICY[n][1] for n in scope_exempt_paths],
            )

    # --- 五路并发召回 ---
    # ⭐ 各路只吃入参互不依赖, 汇合点是下面的 RRF 融合 —— 并发后总耗时
    #   ≈ 最慢单路, 而不是各路之和 (任一路变慢不再全额计入 TTFT)。
    #   每个 worker 自吞异常并返回 failed 标记, 降级登记语义与串行版逐字一致;
    #   集合级故障/存活集合由向量路 worker 带回, "整条向量路已死"的判定
    #   仍在融合段统一做 (与串行版同一处代码)。
    with ThreadPoolExecutor(max_workers=len(RECALL_PATHS), thread_name_prefix="recall") as _pool:
        _futures = {
            "vector": _pool.submit(_recall_vector, question, permitted_set),
            "bm25": _pool.submit(_recall_bm25, enhanced_question, permitted_set),
            "weknora": _pool.submit(_recall_weknora, enhanced_question),
            "graph": _pool.submit(_recall_graph, linked_entities, permitted_set, user_id),
            "extension": _pool.submit(_recall_extensions, enhanced_question),
        }
        vector_out = _futures["vector"].result()
        bm25_out = _futures["bm25"].result()
        weknora_out = _futures["weknora"].result()
        graph_out = _futures["graph"].result()
        extension_out = _futures["extension"].result()

    vector_results = vector_out["results"]
    bm25_results = bm25_out["results"]
    weknora_results = weknora_out["results"]
    graph_results = graph_out["results"]
    extension_results = extension_out["results"]

    if vector_out["failed"]:
        failed_paths.add("vector")
    if bm25_out["failed"]:
        failed_paths.add("bm25")
    if weknora_out["failed"]:
        failed_paths.add("weknora")
    if graph_out["failed"]:
        failed_paths.add("graph")
    if extension_out["failed"]:
        failed_paths.add("extension")

    failed_collections = vector_out["failed_collections"]
    vector_ok_collections = vector_out["ok_collections"]

    # --- 融合: RRF (五路: 向量 + BM25 + WeKnora + 图谱 + 扩展源) ---
    recall_lists = [vector_results, bm25_results, weknora_results, graph_results, extension_results]
    # 只用**有可用条目**的路融合。rrf_fuse 本身也会丢弃空 content,
    # 这里先过一遍是为了让"这一路能不能贡献"与后面的降级汇总用**同一判据**
    # (否则会出现"融合里没它、汇总里说它存活"的自相矛盾)。
    non_empty = [lst for lst in recall_lists if _usable_items(lst)]
    fused = rrf_fuse(non_empty, k=60)[:20] if non_empty else []  # RRF top-10→20

    # ⭐ 逐路 print 只留下零散日志, 没人看得出"五路里有几路已经死了"。
    # 必须区分两种空: **抛异常**(故障, 检索质量已降级) vs **没命中**(正常)。
    # 只按空列表统计会把故障报成"正常无命中", 那比不报更糟 —— 检索悄悄
    # 退化成只剩一两路, 答案质量下降却没有任何信号。
    #
    # ⚠️ zip(strict=True): 两者靠**位置**对应。加/减一路却忘了同步 RECALL_PATHS
    #   时立刻报错, 而不是静默把告警指向错误的路径 —— 后者更坏, 因为它会让
    #   排障沿着错误的线索跑很久。
    #   但这个 ValueError 必须**就地捕获**: 它是代码维护层面的错误, 不该
    #   让整个 hybrid_retrieve 抛出去 —— 一次加错路径常量就变成检索全站中断。
    #   退化行为: 按位置配对(丢掉 strict 的保护), 同时打 error 把问题喊出来。
    try:
        _pairs = list(zip(RECALL_PATHS, recall_lists, strict=True))
    except ValueError as e:
        logger.error(
            "[graph_rag] RECALL_PATHS 与实际召回路数不匹配 (%s), "
            "告警将按位置配对 —— 请检查新增召回路径时是否同步了 RECALL_PATHS",
            e,
        )
        # 退化路径: 按位置配对。strict=False 是**有意的** —— 走到这里说明
        # 两边长度已经不一致(那正是上面捕获的 ValueError),
        # 此时 strict=True 只会再抛一次, 把已经打好的告警盖掉。
        _pairs = list(zip(RECALL_PATHS, recall_lists, strict=False))

    # 向量路"整条已死"的判定: 两个集合**一个都没成功**, 而不是"有过异常"。
    # faqs 成功 + documents 失败时向量路仍然有结果, 此时把它报成故障是错的。
    if failed_collections and not vector_ok_collections:
        failed_paths.add("vector")

    _live = [n for n, lst in _pairs if _usable_items(lst)]
    _empty = [n for n, lst in _pairs if not _usable_items(lst)]

    # ⭐⭐ "召回到条目但正文全空" = **故障**, 不是"正常无命中"。
    #   这是向量路最典型的失效形态: Milvus search 忘了传 output_fields →
    #   服务端只回主键 → 每个 item 的 content 都是空串 → 一条都进不了 prompt。
    #   它的欺骗性在于"有条目": 列表非空, 看起来这路活得好好的。
    #   若按"无命中"上报, 运维会去查"是不是没有相关文档", 而真因在
    #   检索层的字段传递上 —— 查错方向, 永远查不出来。
    _blank_content_paths = [
        n for n, lst in _pairs if lst and not _usable_items(lst)
    ]
    for _name in _blank_content_paths:
        failed_paths.add(_name)
        logger.error(
            "[graph_rag] 召回路径 %s 命中 %d 条但正文全空 —— 检索层字段丢失"
            "(向量路: Milvus search 必须显式传 output_fields), 该路按**故障**处理",
            _name, len(dict(_pairs)[_name]),
        )
    # 集合级故障: 即使 faqs 命中、vector 这条路整体"存活", documents 挂了
    # 也必须单独报出来 —— 否则用户导入的文档检索不到, 却没有任何线索。
    if failed_collections:
        logger.warning(
            "[graph_rag] 向量集合级故障: %s (其余集合正常: %s)",
            sorted(failed_collections), sorted(vector_ok_collections) or "无",
        )
    if _empty or failed_paths:
        # ⚠️ 只报"既空又确实是故障"的那几路。半活路径(有结果但某个集合挂了)
        # 已经在上一条单独报过, 混在这里会让故障列表与存活列表互相矛盾 ——
        # 同一路同时出现在两列里, 读日志的人反而不知道该信哪一列。
        _faulty_empty = sorted(set(_empty) & failed_paths)
        logger.warning(
            "[graph_rag] 召回路径 %d/%d 路无结果: 故障=%s 正常无命中=%s 存活=%s",
            len(_empty), len(RECALL_PATHS),
            _faulty_empty or "无",
            sorted(set(_empty) - failed_paths) or "无",
            _live,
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
            # ⚠️ `(item.get(...) or "")`: 键存在但值为 None 时 get 的默认值不生效,
            #   reranker 拿到 None 会在 encode 时炸, 降级成"精排缺失"这种无关报错
            doc_texts = [(item.get("content") or "") for item in fused]
            # ⭐ top_n 来自 settings.RERANK_TOP_N (默认 10): CPU 重排 20 对
            #   典型 1-4s 全在答案开始前; 精排只对进入 prompt 的头部候选有意义
            rerank_result = reranker.rerank(question, doc_texts, top_n=settings.RERANK_TOP_N)
            # 按重排分数重新排序
            index_map = {r["index"]: r["relevance_score"] for r in rerank_result}
            # ⚠️ 全零检测: 后端退化时会返回一份全 0 分(排序 = 原序)。
            #   此时 index_map 全零 → sort 是稳定空操作 → 我们却会把
            #   reranked 置 True, 对外宣称"精排已生效", 而实际一点没排。
            #   这是比"重排缺失"更坏的故障: 它连"降级"这个事实都抹掉了。
            #   ⚠️ 判据是"全为 0"(无区分度), **不是**"全为负" ——
            #   全负分说明模型在工作且判定"都不相关", 那是**有效判断**,
            #   应当照常参与排序; 只有"全是 0"才是后端没给出任何信号。
            if not any(index_map.values()):
                raise RuntimeError(
                    "重排后端返回全 0 分(精排未生效), 保持 RRF 顺序"
                )
            # ⭐ 未参与重排的候选**不能**拿 0.0 当默认分(2026-10-21 修复):
            #   cross-encoder 输出是 logit(可为负), 负分 < 0.0 → "被打过分的
            #   真候选"被"从没被打分的候选"反超 → 精排把最相关的排到 top_k 之外,
            #   而 reranked 仍报 True(对外谎报"精排已生效")。
            #   处置: 未打分项**不带** rerank_score, 排序时用哨兵值兜底 ——
            #   哨兵只进 sort 的比较键, 不进 item, 也就不会流到 JSON/前端。
            for i, item in enumerate(fused):
                score = index_map.get(i)
                if score is None:
                    item.pop("rerank_score", None)
                else:
                    item["rerank_score"] = score
            # sort 是稳定排序 → 同分项保持原有相对顺序(RRF 序)
            fused.sort(
                key=lambda x: x.get("rerank_score", _UNSCORED_RERANK_SCORE),
                reverse=True,
            )
            reranked = True
        except Exception as e:
            # ⚠️ 重排降级**不在**五路召回汇总里, 但同样静默降低答案质量
            # (少了精排, 拿 RRF 原始顺序直接生成)。所以必须单独报出来。
            logger.warning("[graph_rag] 重排服务不可用, 保持 RRF 顺序 (答案质量降级): %s: %s",
                           type(e).__name__, e)
            # 降级: 不重排，fused 已经是 RRF 顺序; reranked 保持 False,
            # 让下游 /api/traces 能看到"这一次没有精排"
            for item in fused:
                item.pop("rerank_score", None)

    # --- 判定模型段落门控 (System One, 可选) ---
    # ⭐ 位置在**权限过滤之后**、重排之后, 这个顺序不能挪: 门控绝不能成为
    #   绕过权限的通道, 所以它只能对**已授权**段落做判定。
    #
    # ⚠️⚠️ 关于"权限过滤已完成"的准确口径 —— 三路本地源都已过滤, 两路外部源没有:
    #   · 向量路: permitted_doc_ids 下推 where + 业务层二次校验 ✅
    #   · BM25 路: 业务层按 "{doc_id}_chunk_{i}" 校验 ✅
    #   · 图谱路 (2026-12-05 评审修复后): Cypher 下推 (起点实体 + 邻居, 与图谱页
    #     同一个 _visibility_clause) + filter_visible_nodes 业务层二次校验 ✅
    #   · WeKnora / 扩展源: 外部知识源, 无本项目 doc 概念, 按其自身权限 ❌
    #
    #   此前这里写的是"permitted_doc_ids 下推 Chroma/BM25/**Neo4j** 已在各路
    #   召回里完成" —— 与代码相反: 图谱路的 get_entity_neighbors 不接受任何权限
    #   参数, 来自机密文档的实体描述会经 merged → context_text 直接进 prompt。
    #   注释写反比不写更危险: 后来的维护者会信它, 把门控往前挪, 而
    #   "门控在权限过滤之前 = 越权数据进 prompt" 这条不变式就悄悄破了。
    #   (2026-12-05: 下推补上了, 但这句话留着 —— 修复前它在这个位置错了很久。)
    #
    #   外部源那两路是**已知且被接受**的缺口: 它们返回的是第三方知识库内容,
    #   不属于本项目的文档权限体系。真要收紧需要在扩展源配置里加租户/密钥级
    #   隔离, 属于独立需求 —— 在此显式记录, 而不是留一句含糊的"已完成"。
    # 门控是过滤器不是安全边界: 分数低于阈值的段落仍会进 prompt。
    gate_stats: dict = {}
    # ============================================================
    # 判定段落门控 (System One) — 只对重排后前 N 段打分
    # ⭐ 判定层未上线: 门控阈值是官方示例占位值, 未在本项目金标上校准,
    #    故 config 构造期硬拒绝打开任何判定开关 (config.py::
    #    _guard_judgment_not_backfilled)。阈值回填后本标注必须撤掉。
    # ⚠️ 门控是过滤器不是安全边界: 分数低于阈值的段落仍会进 prompt。
    # ============================================================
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
                key=lambda item: order.get(item.get("judgment_route") or "", 2),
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
        # ⭐ 哪几路**抛异常**了 (故障), 区别于"这一路没命中"(正常)。
        #   此前只在日志里报, state 里拿不到 → 大盘/侧车看不到"这次检索
        #   是半残的"。降级必须**可观测**, 否则用户拿到的是降级答案却
        #   以为那是正常答案 (AGENTS.md #14)。
        "failed_paths": sorted(failed_paths),
        # 本次检索中**不受 permitted_doc_ids 约束**的路径(已声明豁免)。
        # 无 scope 时为空列表 —— 那时全链路都不过滤, 单独列出来没有意义。
        "scope_exempt_paths": scope_exempt_paths,
        # 门控统计 (仅判定接入开启时有内容) — 供 /api/traces 观测
        "judgment_gate_stats": gate_stats,
    }


def _build_context_text(results: list[dict]) -> str:
    """
    将检索结果拼接为 LLM 可用的上下文字符串

    每个结果以编号和来源标注，便于 LLM 理解

    ⭐ 2026-10-22 (缺陷 A-4): 实现已**下沉**到 app/retrieval/context_index.py。
       编号规则此前只存在于本函数这一个 for 循环里，而"把编号展示给用户"的
       那段代码 (app/api/chat.py 的 sources 事件) 另写了一套 —— 两套规则各算
       各的，答案里的 [7] 在来源面板上永远找不到 (面板只显示 [1]..[5])。

       根因不是某一处写错，而是**编号规则没有唯一真相源**。现在规则只有一份
       (context_index.numbered_entries)，写侧(这里)与读侧(api/chat.py)同源。
       本函数保留为薄封装 —— 调用点与既有测试都不必改。
    """
    return build_context_text(results)


def grounded_retrieve(
    question: str,
    linked_entities: list[dict],
    top_k: int = 5,
    *,
    permitted_doc_ids: list[str] | None,
    user_id: str | None = None,
    user_roles: list[str] | None = None,
) -> dict:
    """
    Grounded-ReAct 检索策略 (支持文档权限过滤)

    与 hybrid_retrieve 的区别:
    - 强制检索基线（不可跳过）
    - 检索结果为空时标记为高风险
    - 返回富上下文供 LLM 判断是否需要 ReAct 多跳

    ⚠️ permitted_doc_ids 同样**必填**: 它是纯转发层, 自己再给一个默认值就等于
      把 hybrid_retrieve 刚收紧的缺省值原样漏回来 —— 收紧只做一半等于没做。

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
