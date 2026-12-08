"""
================================================================
模块名: learn/l5_typed_judgment/_impl/decision_client.py
作用: System One 决策模型客户端 — 一次前向返回 带概率的判定, 不生成文本
级别: L5 结构化判定 (判定层自足副本 · 传输层)

对应 SPEC: 判定层 (意图分类 / RAG 段落门控 / 注入护栏 / 评估 Judge / 工具调度)
归属: 判定层**整体搬进教学包** —— 本文件就是教学包自己的传输层,
     配置来自 _impl/config.py (判定层自足副本), 不依赖产品侧 app.config

Provider: 阿里云百炼 decision-model-preview (华北2-北京)
  POST {endpoint}  Authorization: Bearer $DASHSCOPE_API_KEY
  请求: {model, state, questions: {qid: {type, instructions, criteria}}}
  响应: {model, request_id, answers: {qid: {choice|noul|score, probabilities,
        confidence, legend}}, usage: {input_tokens}, latency_ms}

设计思路:
  1. 为什么手写 httpx 而不用官方 typesafe-sdk?
     → 与 retrieval/reranker.py / weknora_client.py 保持同构, 零新增依赖;
       且 SDK 带 TypeSafe 品牌而我们用的是阿里云服务, 引入会造成依赖语义混乱。
       协议完全一致 (System One), 手写成本极低。
  2. 为什么 ask() 永远返回 None 而不是抛异常?
     → AGENTS.md 约定 #14: 部分失败静默降级, 整体不抛。判定模型是"增强",
       不是单点依赖 —— 它挂了管线必须照常跑, 只是退回 DeepSeek / 规则引擎。
       半截答案比失败更危险, 所以契约校验不过一律整条判失败。
  3. 为什么要有 fixture 录制/回放?
     → 让 L5 教学层与全部单测在无 key 环境下可跑 (验收标准 A: 零网络请求)。
       也让 A/B 基准的对照组结果可复现。
  4. 为什么强调限流而不是成本?
     → 该模型当前限时免费, 真正的硬约束是 1200 RPM 配额。段落门控 8 段
       = 8 次请求, 并发对话下很容易打满, 所以挂 TokenBucket + CircuitBreaker。

⭐ 两个必须记住的边界 (勿在下游误用):
  a) 判定结果**不是安全边界**。noul 护栏是过滤器 —— 分数低于阈值的段落仍会进
     prompt。主防线是 agents/safety.py 的规则 + permissions/retrieval_filter.py
     的权限过滤。
  b) 模型名是 preview 别名, **无版本号可钉**。官方升级后已调好的阈值可能失效,
     换版本只改 JUDGMENT_MODEL 配置项, 之后必须重跑 evaluation/judgment_bench.py。

LangChain/LangGraph 抽象映射:
  - 与 get_llm() 并列的另一个"模型出口", 但返回判定而非文本
  - 单例 + httpx 连接池: 仿 kg/queries.py 的 get_neo4j_driver() 单例约定
  - 限流/熔断: utils/resilience.py (TokenBucket / CircuitBreaker)

运行方式:
  python -m app.learn.l5_typed_judgment._impl.decision_client   # 健康检查 + 配置自检
================================================================
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.learn.l5_typed_judgment._impl.config import settings
from app.utils.resilience import CircuitBreaker, TokenBucket

logger = logging.getLogger(__name__)

# backend/data/decision_fixtures/{purpose}/{sha1}.json
# _impl/ → l5_typed_judgment/ → learn/ → app/ → backend/
_FIXTURE_ROOT = Path(__file__).resolve().parents[4] / "data" / "decision_fixtures"

# 只对这两类退避重试; 400/422 是我们自己构造错了请求, 重试没有意义
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


def _parse_retry_after(response) -> float | None:
    """
    解析 Retry-After 响应头 (秒数形式)。

    ⚠️ 只认**整数秒**形式。HTTP-date 形式(Retry-After: Wed, 21 Oct 2026
    07:28:00 GMT)在实际限流响应里极少出现, 且解析需要依赖服务器时钟
    与本地时钟一致 —— 时钟不同步时算出来的等待时长可能完全错误。
    解析不了就返回 None, 退回指数退避: 猜一个 1~8 秒的等待, 好过照着
    一个可能算错的日期睡过去。

    非数字 / 负数一律视为无效。
    """
    try:
        raw = response.headers.get("Retry-After")
    except Exception:  # pragma: no cover - 替身可能没有 headers
        return None
    if not raw:
        return None
    try:
        seconds = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if seconds < 0:
        return None
    return seconds


class DecisionResult(BaseModel):
    """System One 响应。answers 的 value 是原样 dict —— 三种原语字段并集。"""

    model: str = ""
    request_id: str | None = None
    answers: dict[str, dict] = Field(default_factory=dict)
    input_tokens: int = 0
    latency_ms: float | None = None

    def answer(self, qid: str) -> dict | None:
        """按 qid 取答案; 缺失返回 None (调用方须防御)"""
        return self.answers.get(qid)

    def choice(self, qid: str) -> str | None:
        a = self.answers.get(qid) or {}
        value = a.get("choice")
        return value if isinstance(value, str) else None

    def noul(self, qid: str) -> float | None:
        a = self.answers.get(qid) or {}
        value = a.get("noul")
        return float(value) if isinstance(value, (int, float)) else None

    def score(self, qid: str) -> float | None:
        a = self.answers.get(qid) or {}
        value = a.get("score")
        return float(value) if isinstance(value, (int, float)) else None

    def confidence(self, qid: str) -> float | None:
        """choice / score 有 confidence; noul 没有 (只有 noul 概率本身)"""
        a = self.answers.get(qid) or {}
        value = a.get("confidence")
        return float(value) if isinstance(value, (int, float)) else None

    def probabilities(self, qid: str) -> dict[str, float]:
        a = self.answers.get(qid) or {}
        raw = a.get("probabilities")
        if not isinstance(raw, dict):
            return {}
        return {str(k): float(v) for k, v in raw.items() if isinstance(v, (int, float))}


def _fixture_key(payload: dict) -> str:
    """fixture 文件名 = 请求内容的 sha1(稳定序列化)。改 questions 就会换 key。"""
    canonical = json.dumps(
        {"model": payload.get("model"), "state": payload.get("state"),
         "questions": payload.get("questions")},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    )
    return hashlib.sha1(canonical.encode("utf-8")).hexdigest()


class DecisionClient:
    """
    System One 判定模型客户端

    公开 seam 只有两个: ask() 与 is_available。
    内部: 熔断 → 限流 → fixture 回放 → HTTP → 退避重试 → 契约校验。
    """

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        offline: bool | None = None,
        record: bool | None = None,
        max_retries: int | None = None,
        bucket: TokenBucket | None = None,
        breaker: CircuitBreaker | None = None,
    ):
        self.endpoint = endpoint or settings.JUDGMENT_ENDPOINT
        self.api_key = api_key if api_key is not None else settings.DASHSCOPE_API_KEY
        self.model = model or settings.JUDGMENT_MODEL
        self.timeout = timeout if timeout is not None else settings.JUDGMENT_TIMEOUT
        self.offline = offline if offline is not None else settings.JUDGMENT_OFFLINE
        self.record = record if record is not None else settings.JUDGMENT_RECORD
        self.max_retries = (
            max_retries if max_retries is not None else settings.JUDGMENT_MAX_RETRIES
        )
        self.max_questions = settings.JUDGMENT_MAX_QUESTIONS_PER_CALL
        # Retry-After 的采纳上限: 服务端说等 10 分钟时, 我们不能真等 ——
        # 那会让整条判定链路卡死。封顶后照常退避, 并打日志便于发现异常 header。
        self._max_retry_after = 30.0

        # 1200 RPM = 20 req/s, 留一档余量
        self._bucket = bucket or TokenBucket(capacity=10, refill_rate=15)
        self._breaker = breaker or CircuitBreaker(failure_threshold=5, recovery_timeout=30.0)

        self._client = httpx.Client(timeout=self.timeout)
        # 认证/契约类错误只告警一次, 不每次刷屏
        self._auth_warned = False
        self._contract_warned = False

    # ---------- 可用性 ----------

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    def is_available(self) -> bool:
        """是否具备发起真实调用的条件。总开关关闭时调用方根本不该走到这里。"""
        return bool(settings.JUDGMENT_ENABLED and self.api_key and self.endpoint)

    def health_check(self) -> bool:
        """轻量探活: 只验证 key 非空且熔断器未熔断, 不发网络请求"""
        return self.has_key and self._breaker.state != "OPEN"

    def close(self) -> None:
        """关闭连接池 (仅测试/进程退出需要)"""
        try:
            self._client.close()
        except Exception:  # pragma: no cover - 关闭失败无可补救
            pass

    # ---------- 主 seam ----------

    def ask(
        self,
        state: str | dict | list,
        questions: dict[str, dict],
        *,
        purpose: str,
    ) -> DecisionResult | None:
        """
        一次请求并行评估全部 questions。

        参数:
            state: 被判定的业务状态 (文本 / 结构化对象)
            questions: {qid: {"type": "choice"|"noul"|"score", "instructions", "criteria"}}
            purpose: fixture 目录名与可观测性打标 ("intent" / "rag_gate" / ...)

        返回:
            DecisionResult, 或 None (任何不可用/失败路径)。

        ⚠️ 绝不抛异常 — 调用方据 None 静默降级 (AGENTS.md 约定 #14)。
        """
        if not questions:
            return None
        if len(questions) > self.max_questions:
            # 官方建议单请求 <= 16; 超了应拆批, 而不是硬发一个超大请求
            logger.warning(
                "decision[%s]: 单请求 %d 问超过上限 %d, 拒绝发送", purpose,
                len(questions), self.max_questions,
            )
            return None

        payload = {"model": self.model, "state": state, "questions": questions}
        key = _fixture_key(payload)

        # 1) 离线 / 无 key → 优先回放 fixture (零网络)
        if self.offline or not self.has_key:
            replayed = self._replay(purpose, key)
            if replayed is not None:
                return replayed
            if not self.has_key:
                # 无 key 且无存档: 诚实返回 None, 不静默假装成功
                logger.warning(
                    "decision[%s]: 无 key 且无 fixture (%s/%s.json), 返回 None",
                    purpose, purpose, key[:12],
                )
                return None
            # 有 key 但离线且 fixture 缺失 → 继续走真实调用 (offline 只是缺 key 时的兜底)

        # 2) 熔断: 连续失败后快速失败, 不做无效请求
        if not self._breaker.allow_request():
            logger.info("decision[%s]: 熔断器 OPEN, 跳过调用", purpose)
            return None

        # 3) 限流: 1200 RPM 是硬约束, 段落门控 8 段 = 8 次请求最容易打满
        if not self._bucket.allow():
            logger.info("decision[%s]: 令牌桶限流, 返回 None", purpose)
            return None

        # 4) 真实调用
        result = self._post_with_retry(payload, purpose)
        if result is None:
            self._breaker.record_failure()
            return None
        self._breaker.record_success()

        # 4) 录制
        if self.record and self.has_key:
            self._record(purpose, key, payload, result)
        return result

    # ---------- 内部实现 ----------

    def _post_with_retry(self, payload: dict, purpose: str) -> DecisionResult | None:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_reason = "unknown"
        # 上一次响应给出的 Retry-After(秒)。有它就该听它的 ——
        # 限流服务的 Retry-After 才是真实的服务端节奏, 自己按 1s/2s 猜
        # 只会持续撞墙, 把本可用于其他调用的配额白白烧掉。
        retry_after: float | None = None

        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                # 指数退避; 服务端给了 Retry-After 则优先采用
                delay = retry_after if retry_after is not None else self._retry_delay(attempt)
                time.sleep(delay)
                retry_after = None  # 只对紧接着的那次重试生效

            try:
                response = self._client.post(self.endpoint, json=payload, headers=headers)
            except httpx.HTTPError as e:
                last_reason = f"{type(e).__name__}: {e}"
                continue  # 网络层错误可重试

            status = response.status_code
            if status == 200:
                return self._parse(response, payload, purpose)

            body = ""
            try:
                body = response.text[:300]
            except Exception:  # pragma: no cover
                pass

            if status in (401, 403):
                if not self._auth_warned:
                    logger.error(
                        "decision[%s]: 认证失败 %d, 该实例后续不再重复告警。body=%s",
                        purpose, status, body,
                    )
                    self._auth_warned = True
                return None  # 认证问题重试无意义

            if status in (400, 422):
                # 这是我们构造请求错了 —— 属于代码 bug, 必须有人看见, 但不阻断业务
                if not self._contract_warned:
                    logger.error(
                        "decision[%s]: 请求被拒 %d, 判定层 questions 构造有问题。body=%s",
                        purpose, status, body,
                    )
                    self._contract_warned = True
                return None

            if status in _RETRYABLE_STATUS:
                last_reason = f"HTTP {status}: {body}"
                retry_after = _parse_retry_after(response)
                if retry_after is not None:
                    # 服务端明确说了等多久 —— 听它的, 但封顶避免被
                    # 一个畸形 header 卡死整条链路 (并留日志便于发现)
                    capped = min(retry_after, self._max_retry_after)
                    if capped != retry_after:
                        logger.warning(
                            "decision[%s]: Retry-After=%.1fs 超过上限 %.1fs, 已截断",
                            purpose, retry_after, self._max_retry_after,
                        )
                    retry_after = capped
                continue

            logger.warning("decision[%s]: 未预期的状态 %d, body=%s", purpose, status, body)
            return None

        logger.warning("decision[%s]: 重试耗尽, 返回 None (%s)", purpose, last_reason)
        return None

    def _retry_delay(self, attempt: int) -> float:
        return min(2.0 ** (attempt - 1), 8.0)

    def _parse(self, response: httpx.Response, payload: dict, purpose: str) -> DecisionResult | None:
        try:
            data = response.json()
        except Exception as e:
            logger.warning("decision[%s]: 响应非 JSON, 判失败: %s", purpose, e)
            return None

        answers = data.get("answers")
        if not isinstance(answers, dict):
            logger.warning("decision[%s]: 响应缺 answers, 判失败", purpose)
            return None

        # 契约校验: 必须覆盖全部请求 qid。半截答案比失败危险。
        missing = [q for q in payload["questions"] if q not in answers]
        if missing:
            logger.warning(
                "decision[%s]: 响应缺 %d 个 qid (%s), 整条判失败", purpose,
                len(missing), ", ".join(missing[:5]),
            )
            return None

        usage = data.get("usage") or {}
        return DecisionResult(
            model=str(data.get("model") or self.model),
            request_id=data.get("request_id"),
            answers=answers,
            input_tokens=int(usage.get("input_tokens") or 0) if isinstance(usage, dict) else 0,
            latency_ms=float(data["latency_ms"]) if isinstance(
                data.get("latency_ms"), (int, float)
            ) else None,
        )

    # ---------- fixture ----------

    def _fixture_path(self, purpose: str, key: str) -> Path:
        return _FIXTURE_ROOT / purpose / f"{key}.json"

    def _replay(self, purpose: str, key: str) -> DecisionResult | None:
        path = self._fixture_path(purpose, key)
        if not path.exists():
            return None
        try:
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("decision[%s]: fixture 读取失败 %s, 忽略: %s", purpose, path.name, e)
            return None
        return self._result_from_raw(data)

    def _record(self, purpose: str, key: str, payload: dict, result: DecisionResult) -> None:
        path = self._fixture_path(purpose, key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            record = {
                "_note": "System One 决策模型响应存档。无凭证, 可安全提交。",
                "_captured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "_model_at_capture": result.model,
                "_purpose": purpose,
                "_questions": payload["questions"],
                "model": result.model,
                "request_id": result.request_id,
                "answers": result.answers,
                "usage": {"input_tokens": result.input_tokens},
                "latency_ms": result.latency_ms,
            }
            path.write_text(
                json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as e:  # pragma: no cover - 录制失败不应影响业务
            logger.warning("decision[%s]: fixture 写入失败 %s: %s", purpose, path.name, e)

    def _result_from_raw(self, data: dict) -> DecisionResult | None:
        answers = data.get("answers")
        if not isinstance(answers, dict):
            return None
        usage = data.get("usage") or {}
        return DecisionResult(
            model=str(data.get("model") or self.model),
            request_id=data.get("request_id"),
            answers=answers,
            input_tokens=int(usage.get("input_tokens") or 0) if isinstance(usage, dict) else 0,
            latency_ms=float(data["latency_ms"]) if isinstance(
                data.get("latency_ms"), (int, float)
            ) else None,
        )


# ============================================================
# 模块级单例 — 仿 kg/queries.py 的 get_neo4j_driver()
# ============================================================

_client: DecisionClient | None = None


def get_decision_client() -> DecisionClient:
    """
    获取判定模型客户端单例。

    复用单个 httpx.Client 的连接池。⚠️ 不可 close() —— 检索路径会反复调用它。
    测试请直接构造 DecisionClient 实例, 不要污染单例。
    """
    global _client
    if _client is None:
        _client = DecisionClient()
    return _client


def reset_decision_client() -> None:
    """仅测试用: 丢弃单例, 让下一次 get_decision_client() 重建"""
    global _client
    if _client is not None:
        _client.close()
    _client = None


def health_check() -> bool:
    """判定模型是否可用 (不开网络请求)"""
    return get_decision_client().health_check()


if __name__ == "__main__":
    print("=" * 64)
    print("System One 决策模型客户端 自检")
    print("=" * 64)
    c = get_decision_client()
    print(f"  endpoint     : {c.endpoint}")
    print(f"  model        : {c.model}")
    print(f"  has_key      : {c.has_key}")
    print(f"  offline      : {c.offline}")
    print(f"  record       : {c.record}")
    print(f"  max_questions: {c.max_questions}")
    print(f"  熔断器状态    : {c._breaker.state}")
    print(f"  总开关        : {settings.JUDGMENT_ENABLED}")
    print(f"  health_check : {c.health_check()}")
    if not c.has_key:
        print("\n  未配置 DASHSCOPE_API_KEY — 走 fixture 回放, 断言零网络请求。")
