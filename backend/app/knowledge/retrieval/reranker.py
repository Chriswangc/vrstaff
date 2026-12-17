"""
================================================================
模块名: reranker.py
作用: 重排 (Rerank) — 进程内 bge-reranker-v2-m3 cross-encoder
级别: L0 工业基线 (dev 分支: 模型本地加载, 无 Infinity 容器)
================================================================

设计思路:
  1. 为什么要重排（Rerank）？
     → 召回阶段（向量+BM25）追求"快而全"，粗排 top-20
     → 重排阶段用 cross-encoder 精确计算 query-doc 相关性，"慢而准"
     → 两阶段架构是工业界 RAG 标准做法
  2. bge-reranker-v2-m3:
     → 开源免费，与 bge-m3 同族，中文效果好
     → cross-encoder：query 和 doc 拼接后联合编码，精度高于 bi-encoder
  3. ⭐ 为什么这里只剩一层薄壳？
     → 原实现是 HTTP 客户端, 打 `settings.RERANK_API_URL`(Infinity 容器, 7997)。
        但 docker-compose 里**早已没有 Infinity 服务**, 嵌入也已迁到进程内
        bge-m3 —— 于是每次重排都连不上, 被 graph_rag 的降级分支吞掉,
        结果是拿 RRF 原始顺序直接生成答案 (少了一层精排), 界面看不出任何异常。
     → 更糟的是 `RERANK_API_URL` 这个字段**在 config 里根本不存在**,
        抛的是 AttributeError 而不是连接错误, 排障方向会被带偏到"配置写错了"。
     → 真正的实现在 app/utils/embedding_client.py (与嵌入同进程同模型族),
        本模块保留是为了**不改动 graph_rag 的调用面**, 职责只剩"重排"这一件事。
  4. 优雅降级:
     → 重排模型不可用时保持 RRF 融合顺序, 不中断检索 (重排是增强, 不是硬依赖)
================================================================
"""

from app.config import settings
from app.utils import embedding_client


def rerank(
    query: str,
    documents: list[str],
    top_n: int | None = None,
) -> list[dict]:
    """
    对候选文档按与 query 的相关性重排

    参数:
        query: 用户查询
        documents: 候选文档文本列表
        top_n: 返回前 N 条（None 表示全部）

    返回:
        [{"index": 原始位置, "relevance_score": 分数}, ...] 按分数降序

    异常:
        RuntimeError — 重排后端不可用时抛出。
        ⚠️ 这里必须**抛**而不是返回全 0 分: 上游 graph_rag 用
           `reranked = True` + 无告警地接受全 0 分, 表现是"精排层整个缺失,
           却对外宣称重排成功, 日志里一行都没有"。静默降级是对的,
           但静默到"连降级都没人知道"就是故障伪装成正常。
           让调用方走 except 分支, 它才有办法打 warning。
    """
    if not documents:
        return []

    # ⚠️ 先探一次后端: embedding_client.rerank 在模型缺失时返回全 0 分
    #   (它服务的是 embedding 这种"尽量给个数"的场景), 但重排是**排序**,
    #   全 0 分排序 = 原序, 精排层名存实亡。这里显式区分。
    #   ⚠️ 走**带闸门**的入口(request_reranker): 请求路径不许自己加载模型。
    if embedding_client.request_reranker() is None:
        # ⭐ 报错必须给出**真实的本地目录**与**真实原因**:
        #   · 这里原来只报模型名("BAAI/bge-reranker-v2-m3"), 排查者根本不知道
        #     它到底去哪儿找了 —— 2026-10-22 那次 42 分钟的挂死就是这么难定位的。
        #   · "被显式禁用"与"加载失败"是两种完全不同的处置, 不能混成一句话。
        #   · (批次 7-I)第三种: "预加载没就绪" —— 请求路径不再加载模型,
        #     它是**配置/时序**问题, 处置是"修好预加载再重启", 不是"重试"。
        if embedding_client._rerank_disabled():
            raise RuntimeError(
                "重排后端不可用: 已通过 RERANK_ENABLED=false 显式禁用 "
                "(检索按 RRF 原始顺序保序作答)"
            )
        if not settings.MODEL_LOAD_ON_REQUEST:
            # 只有"闸门把它拦下了"才是预加载状态问题; 放行了还拿到 None
            # 才是"加载本身失败"(那是下面那条消息)。
            state = embedding_client.preload_state()
            if state.get("reranker") != embedding_client.PRELOAD_READY:
                reason = state.get("reason", {}).get("reranker") or "无"
                raise RuntimeError(
                    f"重排后端不可用: 重排模型预加载状态={state.get('reranker')}({reason}) —— "
                    "请求路径不再加载模型(重试 = 再起一个线程读 2GB 权重); "
                    f"本地模型目录 {embedding_client.local_model_dir(settings.RERANK_MODEL_NAME)}"
                )
        raise RuntimeError(
            "重排后端不可用: FlagEmbedding 与 CrossEncoder 均无法加载 "
            f"(本地模型目录 {embedding_client.local_model_dir(settings.RERANK_MODEL_NAME)})"
        )

    # ⚠️ 键名归一: embedding_client.rerank 返回的键是 "score",
    # 而 graph_rag 读的是 r["relevance_score"]。两边不一致时
    # graph_rag 会 KeyError 或读到 0.0, 重排"看起来没生效"。
    # 薄壳的职责之一就是把下游契约固定住, 不让上游改。
    return [
        {"index": r["index"], "relevance_score": r["score"]}
        for r in embedding_client.rerank(query, documents, top_n=top_n)
    ]


def health_check() -> bool:
    """检查重排能力是否可用（用于 /api/health 与启动等待）"""
    try:
        return embedding_client.request_reranker() is not None
    except Exception:
        return False
