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
  5. ⭐⭐ 加载闸门 (2026-10-23, 批次 7-I): **请求路径不再加载模型**。
     → 加载只发生在启动期预加载(warmup_models); 请求路径只**取**已加载好的模型。
     → 预加载失败即"粘住": 请求路径快速降级, 不再重试加载(重试 = 重复起
       线程读 2GB 权重 = 线程泄漏; 且在坏介质上是"永不返回"而不是抛异常)。
     → 逃生舱: MODEL_LOAD_ON_REQUEST=true 显式允许按需加载(测试/E2E/诊断脚本)。
================================================================
"""

import hashlib
import logging
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import settings
from app.utils.watchdog import call_with_budget

logger = logging.getLogger(__name__)

# 文本级嵌入缓存 (进程内; 上限超出后整体清空 — 简单可靠)
_EMBED_CACHE: dict[str, list[float]] = {}
_EMBED_CACHE_MAX = 2000


# ============================================================
# 加载闸门: 预加载状态机 (2026-10-23, 批次 7-I)
# ============================================================
# ⭐ 为什么要有状态机, 而不是"加载成功就缓存、失败就抛" (原形状):
#   原形状下, **请求路径**才是加载的触发点 ⇒ 首请求 TTFT +25s(两次加载串联);
#   预加载失败时, 请求路径会在冷却期结束后**再次**去加载 ⇒ 坏介质上
#   "永不返回"的加载线程反复堆积(每个约 1GB, 收不回来)。
#   ⇒ 加载必须只有**一个**触发点(启动期预加载), 请求路径只取结果。

#: 预加载状态取值
PRELOAD_NOT_STARTED = "not_started"  # 没人触发过预加载(裸脚本/单测直调)
PRELOAD_PENDING = "pending"  # 预加载进行中
PRELOAD_READY = "ready"  # 加载成功
PRELOAD_FAILED = "failed"  # 加载失败(**粘住**: 请求路径不再重试)
PRELOAD_SKIPPED = "skipped"  # 被显式跳过(测试进程/配置关闭/环境变量)

_PRELOAD_LOCK = threading.Lock()
_PRELOAD_STATE: dict[str, str] = {
    "embedder": PRELOAD_NOT_STARTED,
    "reranker": PRELOAD_NOT_STARTED,
}
#: 每个模型的状态**原因**(失败原因/跳过原因) —— 错误文案要用, 不要让排查者猜
_PRELOAD_REASON: dict[str, str] = {}
#: 预加载**结束**(成功或失败)时置位 —— 请求路径据此判断"还有没有希望"
_PRELOAD_DONE = threading.Event()
#: 预加载线程自己(绕开闸门): 加载只允许在这里发生
_PRELOAD_TLS = threading.local()


def preload_state() -> dict:
    """预加载状态的快照(只读)。

    返回 {"embedder": 状态, "reranker": 状态, "reason": {...}, "done": bool}
    —— 健康检查与 /api/traces 用它把"模型到底有没有就绪"**暴露出来**,
    而不是让"向量路静默降级"变成无人知晓的事实。
    """
    with _PRELOAD_LOCK:
        return {
            "embedder": _PRELOAD_STATE["embedder"],
            "reranker": _PRELOAD_STATE["reranker"],
            "reason": dict(_PRELOAD_REASON),
            "done": _PRELOAD_DONE.is_set(),
        }


def wait_for_preload(timeout: float | None = None) -> dict:
    """等待启动期预加载**给出结论**(ready / failed / skipped), 返回状态快照。

    ⚠️ 为什么需要: 启动流程里的后台任务(如包文档向量导入)必须在模型预加载
       有结论之后再调嵌入接口 —— 否则会在状态还是 not_started 时撞上闸门
       (请求路径不许自己加载模型) ⇒ 启动期向量导入**恒失败**, 检索静默
       退化成只有 BM25。
    有界: 默认最多等一个加载预算(MODEL_LOAD_BUDGET_SECONDS)。
    """
    budget = float(settings.MODEL_LOAD_BUDGET_SECONDS) if timeout is None else float(timeout)
    _PRELOAD_DONE.wait(timeout=max(0.0, budget))
    return preload_state()


def mark_preload_skipped(reason: str, models: tuple[str, ...] = ("embedder", "reranker")) -> None:
    """把指定模型标记为"预加载被跳过", 并给出原因。

    ⚠️ 只在**还没开始**预加载时生效 —— 已经 ready/failed 的状态不会被
      覆盖(否则一次迟到的"跳过"通知会把真实状态抹掉)。
    """
    with _PRELOAD_LOCK:
        for key in models:
            if _PRELOAD_STATE[key] == PRELOAD_NOT_STARTED:
                _PRELOAD_STATE[key] = PRELOAD_SKIPPED
                _PRELOAD_REASON[key] = reason
    _PRELOAD_DONE.set()


def _set_preload_state(key: str, state: str, reason: str = "") -> None:
    with _PRELOAD_LOCK:
        _PRELOAD_STATE[key] = state
        if reason:
            _PRELOAD_REASON[key] = reason
        else:
            _PRELOAD_REASON.pop(key, None)


def load_policy() -> dict:
    """模型加载闸门的**当前策略**(纯读配置)。

    返回 {"preload_enabled", "load_on_request", "any_path"}:
      · preload_enabled   = 启动期是否预加载
      · load_on_request   = 请求路径是否被显式允许按需加载
      · any_path          = 是否**还有任何一条路径**能加载模型
        (两个开关都关 ⇒ 向量检索永久不可用 ⇒ 启动期必须 fail-fast, 见 main.py)
    """
    return {
        "preload_enabled": bool(settings.MODEL_PRELOAD_ENABLED),
        "load_on_request": bool(settings.MODEL_LOAD_ON_REQUEST),
        "any_path": bool(settings.MODEL_PRELOAD_ENABLED or settings.MODEL_LOAD_ON_REQUEST),
    }


def _rerank_disabled() -> bool:
    """重排是否被**显式禁用** (唯一真相源: settings.RERANK_ENABLED)。

    ⭐ 单点定义: 裸加载器与请求路径入口都要看它, 两处各写一遍
      `not settings.RERANK_ENABLED` 就是"两份真相源" —— 改配置名时
      必然漏改一处, 而漏改的那处会表现为"明明禁用了却还在加载"。
    """
    return not settings.RERANK_ENABLED


def _gate_message(what: str, key: str, state: str, reason: str) -> str:
    """闸门拒绝时的错误文案 —— 必须说清"为什么"和"怎么办"。"""
    path = local_model_dir(
        settings.EMBEDDING_MODEL_NAME if key == "embedder" else settings.RERANK_MODEL_NAME
    )
    detail = f"(原因: {reason})" if reason else ""
    if state == PRELOAD_FAILED:
        return (
            f"{what}预加载失败{detail}, 请求路径不再重试加载 —— "
            f"本地模型目录 {path}; 修好目录后重启服务即可恢复"
        )
    if state == PRELOAD_PENDING:
        return (
            f"{what}预加载仍未完成{detail}, 本次降级(向量路不可用) —— "
            f"本地模型目录 {path}"
        )
    return (
        f"{what}未预加载({state}){detail}, 请求路径不再加载模型 —— "
        f"本地模型目录 {path}; "
        f"如需允许按需加载请显式设置 MODEL_LOAD_ON_REQUEST=true"
    )


def _assert_may_use(what: str, key: str, wait: bool = False) -> None:
    """请求路径取模型前的闸门 —— **不通过就不许加载**。

    参数:
        what: 模型的中文名(错误文案用)
        key:  "embedder" / "reranker"
        wait: 是否允许等待"预加载进行中"的结论
          ⭐ 嵌入**等**, 重排**不等**:
            嵌入是向量路的命脉 —— 早到的请求等它就绪, 好过一次检索少一路;
            重排只是**增强**(保序降级即可), 让它等 = 为了锦上添花把请求挂住。
    """
    # 预加载线程自己: 加载只允许发生在那里
    if getattr(_PRELOAD_TLS, "preloading", False):
        return
    # 显式逃生舱: 允许按需加载(测试/E2E/诊断脚本)
    if settings.MODEL_LOAD_ON_REQUEST:
        return

    state = _PRELOAD_STATE.get(key, PRELOAD_NOT_STARTED)
    if state == PRELOAD_PENDING and wait:
        # 等预加载给出结论(有界: 一个加载预算) —— 宁可等, 也不重复加载
        _PRELOAD_DONE.wait(timeout=max(0.0, float(settings.MODEL_LOAD_BUDGET_SECONDS)))
        state = _PRELOAD_STATE.get(key, PRELOAD_NOT_STARTED)

    if state == PRELOAD_READY:
        return

    reason = _PRELOAD_REASON.get(key, "")
    raise RuntimeError(_gate_message(what, key, state, reason))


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
    # ⭐ 把**根因**捞出来: watchdog 的 call_with_budget 只返回 default,
    #   原始异常只进日志 ⇒ 状态机里记下的会是"加载失败"这种空话,
    #   而"目录不存在 / 权重读不出来"才是排查要用的信息。
    #   (超时没有异常 ⇒ captured 为空 ⇒ 消息里不出现假的原因。)
    captured: dict[str, BaseException] = {}

    def _load_and_capture():
        try:
            return _load_embedder()
        except BaseException as exc:  # noqa: BLE001 - 原样转抛, 只为留根因
            captured["exc"] = exc
            raise

    model = call_with_budget(
        _load_and_capture,
        settings.MODEL_LOAD_BUDGET_SECONDS,
        "嵌入模型加载",
        default=None,
    )
    if model is None:
        _note_load_failure("嵌入模型")
        cause = captured.get("exc")
        detail = f" ({type(cause).__name__}: {cause})" if cause is not None else ""
        raise RuntimeError(f"嵌入模型加载失败或超时{detail}, 已降级 (向量路将不可用)")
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

    ⚠️ 这是**裸加载器** —— 它不知道"现在允不允许加载"。
      请求路径**必须**走 request_reranker() (带闸门), 否则闸门形同虚设。
      守卫: tests/test_model_preload_gate_guard.py::test_no_request_path_bypasses_the_gate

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
    if _rerank_disabled():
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


# ============================================================
# 请求路径入口 (带闸门) —— **唯一**允许被业务代码调用的取模型方式
# ============================================================


def request_embedder():
    """请求路径取嵌入模型 —— 闸门在**外层**, 单例缓存在**内层**。

    ⭐⭐ 为什么闸门必须在外层 (而不是塞进 _get_embedder 里):
      闸门在内层时, 预加载成功后 lru_cache 直接命中, 闸门**根本不会执行**
      —— 那倒也没事(模型已经加载好了); 但"预加载进行中"时, 请求会**穿过**
      lru_cache 尚未命中 → 进入函数体 → 闸门放行 → **再加载一次**。
      两次加载 = 两个 ~1GB 的模型实例 + 两条卡死的线程。
      ⇒ 闸门在外层: 先判"能不能用", 再取缓存(命中即返回, 不重复加载)。

    异常: RuntimeError —— 预加载失败/未执行且不允许按需加载(向量路降级)
    """
    _assert_may_use("嵌入模型", "embedder", wait=True)
    return _get_embedder()


def request_reranker():
    """请求路径取重排模型 —— 闸门在外层 (同 request_embedder 的理由)。

    ⚠️ 重排不可用时返回 **None**(不是抛): 它的契约就是"失败就保序降级",
      抛出去会让 rerank() 的降级路径失效(见 app/knowledge/retrieval/reranker.py)。

    ⚠️ 显式禁用(RERANK_ENABLED=false)时返回 None 且**不碰闸门** ——
      "被显式禁用"与"没预加载"是两种完全不同的处置, 不能混成一句话。
    """
    if _rerank_disabled():
        return None
    try:
        _assert_may_use("重排模型", "reranker", wait=False)
    except RuntimeError as exc:
        # 重排是**增强**: 不可用就保序降级, 不把整个检索请求带崩
        logger.warning("[embedding_client] 重排不可用, 保序降级: %s", exc)
        return None
    return _get_reranker()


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
        # ⚠️ 走**带闸门**的入口: 请求路径不许自己加载模型(见模块头设计思路 5)
        model = request_embedder()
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

    reranker = request_reranker()
    if reranker is None:
        # ⭐ 与下方主路径同名 —— 早退分支同样标注 Any (545 行的 no-redef 由此来)
        items: list[dict[str, Any]] = [{"index": i, "score": 0.0, "text": d} for i, d in enumerate(documents)]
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

    # (类型沿用早退分支的 items: list[dict[str, Any]] —— 不重复标注, no-redef)
    items = [
        {"index": i, "score": float(s), "text": d}
        # strict=True: scores 与 documents 数量必须一致。CrossEncoder.predict
        # 若因 batch 截断少返回几个, 少了 strict 会静默少几条而不是报错。
        for i, (s, d) in enumerate(zip(scores, documents, strict=True))
    ]
    items.sort(key=lambda x: x["score"], reverse=True)
    return items[:top_n] if top_n else items


def health_check() -> bool:
    """检查本地嵌入模型是否可用（用于健康检查/启动等待）

    ⭐ 2026-10-23(批次 7-I): **不再触发加载** —— 它只报告预加载状态。
      原形状是"调 _get_embedder() 试试": 那意味着**健康检查会把模型加载起来**
      ⇒ ① 健康检查变慢(冷加载 ~25s); ② 在坏介质上它会**挂住**
      (实测: 加载线程卡在内核 I/O 里, 永不返回) —— 而健康检查存在的意义
      恰恰是回答"我还能用吗", 让它自己被拖住是本末倒置。
      ⇒ 现在它读状态机: 预加载成功 ⇒ True; 其余 ⇒ False。
    """
    return preload_state()["embedder"] == PRELOAD_READY


def warmup_models() -> dict:
    """
    预热嵌入 + 重排两个本地大模型 (供启动期后台线程调用, 不在请求路径上加载)

    为什么存在: 两个模型 ~4GB、懒加载首触发在用户对话请求内 → 首请求 TTFT
    ~25s+(两次加载串联)。启动时在后台线程各跑一次哑调用, 把加载成本移出
    首请求; 对已加载后的请求零影响。

    约定 #14: 预热是增强不是硬依赖 —— 任一模型失败记状态返回, **永不抛**,
    嵌入失败也不阻断重排预热 (两模型独立, 部分可用优于整体不可用)。

    ⭐⭐ 2026-10-23(批次 7-I): 本函数是**唯一**允许加载模型的地方。
      它同时负责**状态机**的推进:
        not_started → pending → ready / failed(粘住)
      状态机是请求路径闸门的判据 —— 预加载失败之后, 请求路径**不再重试加载**,
      直接快速降级(向量路 failed, 其余路继续作答)。

    返回: {"embed_ok": bool, "rerank_ok": bool, "embed_ms": int|None, "rerank_ms": int|None}
    """
    import time as _time

    status: dict = {"embed_ok": False, "rerank_ok": False, "embed_ms": None, "rerank_ms": None}

    with _PRELOAD_LOCK:
        _PRELOAD_STATE["embedder"] = PRELOAD_PENDING
        _PRELOAD_STATE["reranker"] = PRELOAD_PENDING
    _PRELOAD_DONE.clear()

    # ⚠️ 本线程是**唯一**被允许加载模型的线程(闸门对它放行)
    _PRELOAD_TLS.preloading = True
    try:
        t0 = _time.perf_counter()
        try:
            embed_texts(["模型预热"])  # 触发 bge-m3 加载 + 一次真实前向
            status["embed_ok"] = True
            _set_preload_state("embedder", PRELOAD_READY)
        except Exception as e:
            status["embed_ok"] = False
            _set_preload_state("embedder", PRELOAD_FAILED, f"{type(e).__name__}: {e}")
            logger.error("[embedding_client] 嵌入模型预热失败: %s: %s", type(e).__name__, e)
        finally:
            status["embed_ms"] = int((_time.perf_counter() - t0) * 1000)

        t0 = _time.perf_counter()
        if not settings.RERANK_ENABLED:
            # ⚠️ 被显式禁用时**不能**报 rerank_ok=True: rerank() 在模型不可用时
            # 返回全 0 分保序, 不抛异常 —— 不区分的话, 预热报告会谎称"重排可用"。
            status["rerank_ok"] = False
            _set_preload_state("reranker", PRELOAD_SKIPPED, "RERANK_ENABLED=false")
            logger.info("[embedding_client] 重排已禁用 (RERANK_ENABLED=false), 跳过重排预热")
        else:
            try:
                rerank("预热查询", ["预热文档"], top_n=1)  # 触发 reranker 加载 + 一次打分
                status["rerank_ok"] = True
                _set_preload_state("reranker", PRELOAD_READY)
            except Exception as e:
                # rerank() 内部对加载失败已保序降级, 走到这说明异常在别处 —— 照实记录
                status["rerank_ok"] = False
                _set_preload_state("reranker", PRELOAD_FAILED, f"{type(e).__name__}: {e}")
                logger.warning("[embedding_client] 重排模型预热失败: %s: %s", type(e).__name__, e)
            finally:
                status["rerank_ms"] = int((_time.perf_counter() - t0) * 1000)
    finally:
        _PRELOAD_TLS.preloading = False
        # ⚠️ 无论成败都要置位: 否则等待中的请求会一直等下去
        _PRELOAD_DONE.set()

    logger.info(
        "[embedding_client] 模型预热完成: embed_ok=%s (%dms), rerank_ok=%s (%dms)",
        status["embed_ok"], status["embed_ms"] or 0,
        status["rerank_ok"], status["rerank_ms"] or 0,
    )
    return status
