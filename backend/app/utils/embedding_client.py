"""
================================================================
模块名: embedding_client.py
作用: 本地向量化/重排客户端 — 进程内加载 bge-m3 + bge-reranker-v2-m3
级别: L0 工业基线 (dev 分支: 模型本地加载, 无 Infinity 容器)

设计思路:
  1. 为什么进程内加载而非 HTTP 服务？
     → dev 分支离线可跑：模型经 ModelScope 下载一次后从 settings.MODELS_DIR 加载
     → 免去 Infinity 容器依赖（requirements: sentence-transformers + FlagEmbedding）
  2. 懒加载单例: SentenceTransformer/FlagReranker (~2GB) 只在首次调用时加载,
     lru_cache 保证进程内单例; 加载失败返回 None → 调用方降级
  3. 嵌入缓存: 文本级 LRU (_EMBED_CACHE, 上限 _EMBED_CACHE_MAX),
     key = sha256(text)[:32] — 重复查询零成本
  4. rerank: FlagReranker.compute_score([[query, doc], ...]) → 按分降序;
     reranker 不可用时返回 score=0.0 的索引序列 (调用方保序降级)
================================================================
"""

import hashlib
import logging
import time
from functools import lru_cache
from pathlib import Path

from app.config import settings
from app.utils.watchdog import call_with_budget

logger = logging.getLogger(__name__)

# 文本级嵌入缓存 (进程内; 上限超出后整体清空 — 简单可靠)
_EMBED_CACHE: dict[str, list[float]] = {}
_EMBED_CACHE_MAX = 2000


def _embed_cache_key(text: str) -> str:
    """文本 → sha256 hex 前 32 位 (确定性缓存键)"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _local_model_path(model_name: str) -> str:
    """模型名 → 本地路径 (MODELS_DIR/<basename>, 例 BAAI/bge-m3 → .../bge-m3)"""
    return str(Path(settings.MODELS_DIR) / Path(model_name).name)


def local_model_dir(model_name: str) -> Path:
    """模型名 → 本地目录 (Path)。

    ⚠️ 必须**经 `_local_model_path` 派生**: 它是"模型名 → 路径"的唯一实现,
    加载路径、预检与诊断文案都从这里走 —— 否则测试与替身接不上。

    公开给调用方做**诊断文案** —— 报"它到底去哪儿找了"(真实路径),
    而不是报模型名。2026-10-22 实测: 故障消息里只有 "BAAI/bge-reranker-v2-m3"
    这种模型名时, 排查者根本不知道它去找的是哪个目录。
    """
    return Path(_local_model_path(model_name))


#: 权重文件后缀 —— 目录里有 config.json 还**不算**"模型就绪",
#: 还得真的有权重, 否则下游会把它当成"要下载的仓库"而不是"本地模型"。
_WEIGHT_SUFFIXES = (".safetensors", ".bin", ".pt")


def _assert_local_model_ready(model_name: str, what: str) -> Path:
    """加载前预检: 本地模型目录必须**存在且完整**, 否则立即失败。

    ⭐⭐ 为什么不预检就会静默联网 (2026-10-22 实测):
      本地目录不存在时, sentence_transformers / huggingface_hub 会把
      这个**路径字符串当成仓库 ID**, 去 huggingface.co 找对应仓库并下载。
      在离线/受限网络里, 那不是"快速失败", 而是**长时间静默重试**:
      实测重排模型这一路挂掉整整 **42 分钟**, 期间请求全部排队。

    ⇒ 所以这里在**进库之前**就把目录校验掉, 并且错误消息带**真实本地路径**
      (而不是模型名) —— 排查时第一眼就要看到"它到底去哪儿找了"。

    异常: RuntimeError (目录缺失/不完整)
    """
    path = local_model_dir(model_name)
    if not path.is_dir():
        raise RuntimeError(
            f"{what}本地目录不存在: {path} —— 已禁止联网回退"
            f"(离线环境下 HF 会把路径当仓库 ID 去下载, 表现为长时间静默挂起)"
        )
    if not (path / "config.json").is_file():
        raise RuntimeError(f"{what}本地目录不完整(缺 config.json): {path}")
    names = {p.name for p in path.iterdir()}
    if not any(n.endswith(_WEIGHT_SUFFIXES) for n in names):
        raise RuntimeError(
            f"{what}本地目录不完整(缺权重文件 {'/'.join(_WEIGHT_SUFFIXES)}): {path}"
        )
    return path


@lru_cache(maxsize=1)
def _get_embedder():
    """
    懒加载 bge-m3 嵌入模型 (进程内单例)

    ⚠️ 加载有**时间预算**, 且失败有**冷却** —— 两者都不是"优化", 是"止住挂死":

      故障形态 (2026-10-19 外接盘实测): 模型目录在一条不稳定的介质上
      (外接 USB 盘, UASP 链路每 16 秒复位一次), 于是读取 16MB 权重要 16.8 分钟,
      整个卷的元数据访问同时被拖住。这种情况下"加载失败"表现为
      **永不返回**, 不是抛异常 —— 于是:
        · 调用方的 except 降级分支永远不触发
        · 进程里那个卡住的线程**杀不掉**(卡在内核 I/O 里, 连进程都杀不掉)
      表现是: 检索请求整个挂死, 五路召回的线程池 shutdown(wait=True) 跟着一起等。

      所以这里: 加载超预算 → 判定"模型不可用" → 抛 RuntimeError,
      让上层按既有契约降级 (向量路标 failed, BM25/图谱/WeKnora 继续作答)。

    ⚠️ 冷却期: 失败一次就再起一个线程去读 2GB 权重, 卡死的线程不会被回收
      (每个约 1GB 内存)。冷却期内直接快速失败, 不重复起线程。
    """
    _raise_if_in_cooldown("嵌入模型")
    model = call_with_budget(
        _load_embedder,
        settings.MODEL_LOAD_BUDGET_SECONDS,
        "嵌入模型加载",
        default=None,
    )
    if model is None:
        _note_load_failure("嵌入模型")
        raise RuntimeError("嵌入模型加载失败或超时, 已降级 (向量路将不可用)")
    _note_load_success("嵌入模型")
    return model


def _load_embedder():
    """真正干活的加载器 (被看门狗包住, 单独成函数才好测)"""
    from sentence_transformers import SentenceTransformer

    # ⭐ 预检在**进库之前**: 目录不存在时 HF 会把路径当仓库 ID 去联网下载,
    #   离线环境下那是"长时间静默挂起"而不是快速失败 (见 _assert_local_model_ready)。
    path = _assert_local_model_ready(settings.EMBEDDING_MODEL_NAME, "嵌入模型")
    try:
        return SentenceTransformer(
            str(path), device=settings.EMBEDDING_DEVICE, local_files_only=True
        )
    except TypeError:
        # 旧版 sentence-transformers 没有 local_files_only 参数 —— 兜底,
        # 但预检已经保证目录存在, 所以不会退化成联网下载。
        return SentenceTransformer(str(path), device=settings.EMBEDDING_DEVICE)


# 加载失败状态: {模型名: 失败时刻}
_LOAD_FAILURES: dict[str, float] = {}


def _in_cooldown(what: str) -> bool:
    """冷却期内 → True (不再重复起线程去读 2GB 权重)。"""
    failed_at = _LOAD_FAILURES.get(what)
    if failed_at is None:
        return False
    return (time.monotonic() - failed_at) < settings.MODEL_LOAD_RETRY_COOLDOWN_SECONDS


def _raise_if_in_cooldown(what: str) -> None:
    """嵌入模型用: 冷却期内直接快速失败 (契约是抛 RuntimeError)。"""
    if not _in_cooldown(what):
        return
    failed_at = _LOAD_FAILURES[what]
    cooldown = settings.MODEL_LOAD_RETRY_COOLDOWN_SECONDS
    elapsed = time.monotonic() - failed_at
    raise RuntimeError(
        f"{what}此前加载失败, 冷却中 ({cooldown - elapsed:.0f}s 后才重试), 直接降级"
    )


def _note_load_failure(what: str) -> None:
    _LOAD_FAILURES[what] = time.monotonic()


def _note_load_success(what: str) -> None:
    """只清**自己**的失败记录 —— 别的模型失败与否与它无关,
    混在一起清会让"重排失败"被"嵌入成功"顺手抹掉, 于是又去起一个新线程。"""
    _LOAD_FAILURES.pop(what, None)


@lru_cache(maxsize=1)
def _get_reranker():
    """
    懒加载 bge-reranker-v2-m3 重排模型 (进程内单例).

    加载失败返回 None (调用方保序降级) — 重排是增强项, 不是硬依赖.

    ⚠️ 与嵌入模型同样的两个防线:
      1. **时间预算**: 权重同样在模型目录里, 介质不稳时同样是"永不返回"。
         超时 → 返回 None → 调用方保序降级, 而不是把整个检索请求挂死。
      2. **冷却**: 失败后不重复起线程 (卡死的线程杀不掉, 每个约 1GB)。
         冷却期内直接返回 None —— 注意这里**不能抛**:
         本函数的契约就是"失败返回 None", 抛出去会让 rerank() 的降级路径失效。

    ⚠️ 两条加载路径 (按依赖可得性):
      1. FlagEmbedding.FlagReranker — 官方封装, 需要额外装 FlagEmbedding 包
      2. sentence_transformers.CrossEncoder — **零新增依赖** (本项目已有
         sentence-transformers 6.1.0), 同样的 bge-reranker 模型和权重
      原来只走第 1 条, 而本机没装 FlagEmbedding → 重排恒不可用,
      每次都静默降级成"全 0 分保序", 等于整层精排缺失却没有任何报错。
    """
    # ⭐ 能力开关: 关掉就**完全不碰**模型 (不起线程、不读权重、不联网)。
    #   放最前面 —— 它是"显式禁用", 不该留下任何"尝试过加载"的痕迹。
    if not settings.RERANK_ENABLED:
        logger.info(
            "[embedding_client] 重排已通过 RERANK_ENABLED=false 禁用, 不加载重排模型"
        )
        return None

    if _in_cooldown("重排模型"):
        logger.warning(
            "[embedding_client] 重排模型此前加载失败, 冷却期内直接降级保序 (不再重试加载)"
        )
        return None

    reranker = call_with_budget(
        _load_reranker,
        settings.MODEL_LOAD_BUDGET_SECONDS,
        "重排模型加载",
        default=None,
    )
    if reranker is None:
        _note_load_failure("重排模型")
        logger.error(
            "[embedding_client] reranker 加载失败或超时, 降级保序 (整层精排将缺失)"
        )
        return None
    _note_load_success("重排模型")
    return reranker


def _load_reranker():
    """真正干活的重排模型加载器 (被看门狗包住, 单独成函数才好测)"""
    path = _assert_local_model_ready(settings.RERANK_MODEL_NAME, "重排模型")
    try:
        from FlagEmbedding import FlagReranker

        return FlagReranker(str(path), use_fp16=False)
    except ImportError:
        pass  # 没装 FlagEmbedding, 走下面的 CrossEncoder
    except Exception as e:
        logger.warning("[embedding_client] FlagReranker 加载失败, 尝试 CrossEncoder: %s: %s",
                       type(e).__name__, e)

    from sentence_transformers import CrossEncoder

    try:
        return CrossEncoder(
            str(path), device=settings.EMBEDDING_DEVICE, local_files_only=True
        )
    except TypeError:
        # 旧版 sentence-transformers 没有 local_files_only 参数 —— 兜底,
        # 但预检已经保证目录存在, 所以不会退化成联网下载。
        return CrossEncoder(str(path), device=settings.EMBEDDING_DEVICE)


def clear_embed_cache() -> int:
    """清空嵌入缓存, 返回被清除的条目数"""
    n = len(_EMBED_CACHE)
    _EMBED_CACHE.clear()
    return n


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    批量文本嵌入 (bge-m3, 1024 维), 带文本级缓存

    异常:
        RuntimeError — 模型加载失败 (调用方负责降级处理)
    """
    if not texts:
        return []

    if len(_EMBED_CACHE) >= _EMBED_CACHE_MAX:
        _EMBED_CACHE.clear()

    keys = [_embed_cache_key(t) for t in texts]
    missing = [(i, t) for i, (t, k) in enumerate(zip(texts, keys, strict=True)) if k not in _EMBED_CACHE]

    if missing:
        model = _get_embedder()
        import numpy as np

        arr = model.encode([t for _, t in missing])
        vectors = np.atleast_2d(arr).tolist()
        for (idx, _), vec in zip(missing, vectors, strict=True):
            _EMBED_CACHE[keys[idx]] = vec

    return [_EMBED_CACHE[k] for k in keys]


def embed_single(text: str) -> list[float]:
    """单条文本嵌入"""
    return embed_texts([text])[0]


def rerank(
    query: str,
    documents: list[str],
    top_n: int | None = None,
) -> list[dict]:
    """
    重排: cross-encoder 对 (query, doc) 逐对打分, 按分数降序.

    返回: [{"index": int, "score": float, "text": str}, ...] (score 降序)
      - reranker 不可用 → score 全 0.0, 保持原序 (调用方降级)
      - top_n 缺省返回全部
    """
    if not documents:
        return []

    reranker = _get_reranker()
    if reranker is None:
        items = [{"index": i, "score": 0.0, "text": d} for i, d in enumerate(documents)]
        return items[:top_n] if top_n else items

    pairs = [[query, d] for d in documents]
    # ⚠️ 两条加载路径的调用接口不同:
    #   FlagReranker.compute_score(pairs) -> list[float]
    #   CrossEncoder.predict(pairs)       -> ndarray
    # 统一在这里抹平, 让 rerank() 对两种后端表现一致。
    if hasattr(reranker, "compute_score"):
        scores = reranker.compute_score(pairs)
    else:
        scores = list(reranker.predict(pairs))
    if isinstance(scores, (int, float)):
        scores = [scores]

    items = [
        {"index": i, "score": float(s), "text": d}
        # strict=True: scores 与 documents 数量必须一致。CrossEncoder.predict
        # 若因 batch 截断少返回几个, 少了 strict 会静默少几条而不是报错。
        for i, (s, d) in enumerate(zip(scores, documents, strict=True))
    ]
    items.sort(key=lambda x: x["score"], reverse=True)
    return items[:top_n] if top_n else items


def health_check() -> bool:
    """检查本地嵌入模型是否可用（用于健康检查/启动等待）"""
    try:
        _get_embedder()
        return True
    except Exception:
        return False


def warmup_models() -> dict:
    """
    预热嵌入 + 重排两个本地大模型 (供启动期后台线程调用, 不在请求路径上加载)

    为什么存在: 两个模型 ~4GB、懒加载首触发在用户对话请求内 → 首请求 TTFT
    ~25s+(两次加载串联)。启动时在后台线程各跑一次哑调用, 把加载成本移出
    首请求; 对已加载后的请求零影响。

    约定 #14: 预热是增强不是硬依赖 —— 任一模型失败记状态返回, **永不抛**,
    嵌入失败也不阻断重排预热 (两模型独立, 部分可用优于整体不可用)。

    返回: {"embed_ok": bool, "rerank_ok": bool, "embed_ms": int|None, "rerank_ms": int|None}
    """
    import time as _time

    status: dict = {"embed_ok": False, "rerank_ok": False, "embed_ms": None, "rerank_ms": None}

    t0 = _time.perf_counter()
    try:
        embed_texts(["模型预热"])  # 触发 bge-m3 加载 + 一次真实前向
        status["embed_ok"] = True
    except Exception as e:
        logger.error("[embedding_client] 嵌入模型预热失败: %s: %s", type(e).__name__, e)
    finally:
        status["embed_ms"] = int((_time.perf_counter() - t0) * 1000)

    t0 = _time.perf_counter()
    if not settings.RERANK_ENABLED:
        # ⚠️ 被显式禁用时**不能**报 rerank_ok=True: rerank() 在模型不可用时
        # 返回全 0 分保序, 不抛异常 —— 不区分的话, 预热报告会谎称"重排可用"。
        status["rerank_ok"] = False
        logger.info("[embedding_client] 重排已禁用 (RERANK_ENABLED=false), 跳过重排预热")
    else:
        try:
            rerank("预热查询", ["预热文档"], top_n=1)  # 触发 reranker 加载 + 一次打分
            status["rerank_ok"] = True
        except Exception as e:
            # rerank() 内部对加载失败已保序降级, 走到这说明异常在别处 —— 照实记录
            logger.warning("[embedding_client] 重排模型预热失败: %s: %s", type(e).__name__, e)
        finally:
            status["rerank_ms"] = int((_time.perf_counter() - t0) * 1000)

    logger.info(
        "[embedding_client] 模型预热完成: embed_ok=%s (%dms), rerank_ok=%s (%dms)",
        status["embed_ok"], status["embed_ms"] or 0,
        status["rerank_ok"], status["rerank_ms"] or 0,
    )
    return status
