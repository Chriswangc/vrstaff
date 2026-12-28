"""
================================================================
模块名: app/evaluation/review/client.py
作用: 独立评审的**模型出口** —— 只读 REVIEW_LLM_*，永不回落执行侧密钥
级别: 评估层（读配置；构造 chat model 走 app/utils/llm.py 的 build_chat_model）

对应 SPEC: specs/agent-quality-loop-spec.md §4.4（决策 D5 / D7）
设计思路:
  1. 为什么评审侧要**单独一套**配置而不是复用 get_llm():
       get_llm() 读的是执行侧的 LLM_*，而且带实例缓存 —— 复用它等于
       「被评的模型给自己打分」，还会把评审实例混进执行侧的缓存键。
       ⇒ 这里只读 REVIEW_LLM_*；密钥**只认 REVIEW_LLM_API_KEY**。
  2. 为什么缺 key 时 fail-fast、且文案点名要补哪个变量:
       与 get_llm() 同一条纪律 —— SDK 的 "set OPENAI_API_KEY" 会把排障带偏。
  3. 为什么结构化输出要带 include_raw 并自己做文本兜底:
       function_calling 下模型偶尔不回 tool_calls 而直接回 JSON 正文；
       此时 LangChain 的解析结果是 None（不抛错）⇒ 不兜底就会被当成"评审失败"。
       离线档假 LLM 走的正是这条文本路径。
================================================================
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.config import settings
from app.evaluation.review.rubric import ReviewVerdict
from app.utils.llm import (
    LLM_PROVIDERS,
    ProviderSpec,
    ResolvedLLM,
    build_chat_model,
    chat_invoke,
    resolve_llm_config,
    structured_output_kwargs,
)

logger = logging.getLogger(__name__)

#: independence 三态：离线档没有真评审员 ⇒ 不适用（不许写成 independent）
INDEPENDENT = "independent"
SAME_MODEL = "same_model"
NOT_APPLICABLE = "not_applicable"

#: 评审输出不可解析时的错误码（显式错误，不是结论）
REVIEW_ERROR_UNPARSEABLE = "unparseable"
REVIEW_ERROR_CALL_FAILED = "call_failed"


class ReviewConfig(ResolvedLLM):
    """评审模型**实际生效**的配置（在执行侧 ResolvedLLM 上多两个溯源字段）。"""

    def __init__(
        self,
        provider,
        protocol,
        base_url,
        api_key,
        model,
        max_tokens,
        temperature,
        independence: str = NOT_APPLICABLE,
        executor_model: str = "",
    ):
        super().__init__(provider, protocol, base_url, api_key, model, max_tokens, temperature)
        self.independence = independence
        self.executor_model = executor_model


def review_independence(
    review_provider: str,
    review_model: str,
    executor_provider: str,
    executor_model: str,
    *,
    review_base_url: str = "",
    executor_base_url: str = "",
) -> str:
    """评审员与执行侧是不是「同一个模型」。**纯函数**。

    判据 = 模型名相同 **且**（厂商相同 **或** 端点相同）——
    同一个模型挂在一个自定义厂商名/别名端点下也算相同，不能靠换个名字洗白。
    """
    rp, rm = review_provider.strip().lower(), review_model.strip().lower()
    ep, em = executor_provider.strip().lower(), executor_model.strip().lower()
    if rm and rm == em:
        same_vendor = rp == ep
        same_endpoint = bool(review_base_url) and review_base_url.rstrip("/") == (
            executor_base_url.rstrip("/")
        )
        if same_vendor or same_endpoint:
            return SAME_MODEL
    return INDEPENDENT


def resolve_review_llm_config(executor: Any = None) -> ReviewConfig | None:
    """把 REVIEW_LLM_* 合成一份评审配置；未配置 provider ⇒ None。

    优先级（高 → 低）：REVIEW_LLM_* 逐项覆盖 > provider 预设 > 厂商旧配置（仅端点/模型名）。

    ⚠️ **密钥只认 REVIEW_LLM_API_KEY**：不回落 LLM_API_KEY，也不回落 DEEPSEEK_API_KEY。
      端点/模型名可以沿用厂商旧配置（DEEPSEEK_BASE_URL / DEEPSEEK_MODEL），那不是机密。
    ⚠️ 与执行侧同一个模型 ⇒ independence=same_model 并 warning：照常运行（有人就是想
      先用同一个模型把链路跑通），但产物上写得清清楚楚，不许冒充独立评审。
    """
    provider_name = (settings.REVIEW_LLM_PROVIDER or "").strip().lower()
    if not provider_name:
        return None
    spec = LLM_PROVIDERS.get(provider_name)
    if spec is None:
        logger.warning(
            "未登记的 REVIEW_LLM_PROVIDER=%r, 按 openai 协议处理。可选: %s",
            provider_name,
            ", ".join(sorted(LLM_PROVIDERS)),
        )
        spec = ProviderSpec(name=provider_name, protocol="openai")

    legacy = provider_name == "deepseek"
    base_url = settings.REVIEW_LLM_BASE_URL or spec.base_url
    if not base_url and legacy:
        base_url = settings.DEEPSEEK_BASE_URL
    model = settings.REVIEW_LLM_MODEL or spec.model
    if not model and legacy:
        model = settings.DEEPSEEK_MODEL

    lo, hi = spec.temperature_range
    temperature = max(lo, min(float(settings.REVIEW_LLM_TEMPERATURE), hi))
    protocol = (spec.protocol or "openai").strip().lower()

    if executor is None:
        executor = resolve_llm_config()
    executor_provider = str(getattr(executor, "provider", "") or "")
    executor_model = str(getattr(executor, "model", "") or "")
    executor_base_url = str(getattr(executor, "base_url", "") or "")
    independence = review_independence(
        provider_name,
        model or "",
        executor_provider,
        executor_model,
        review_base_url=base_url or "",
        executor_base_url=executor_base_url,
    )
    if independence == SAME_MODEL:
        logger.warning(
            "独立评审套件：评审员与执行侧是同一个模型（%s/%s）⇒ 不是独立评审，"
            "产物 meta.independence=same_model。换厂商或模型: REVIEW_LLM_PROVIDER / REVIEW_LLM_MODEL",
            provider_name,
            model,
        )

    return ReviewConfig(
        provider=provider_name,
        protocol=protocol,
        base_url=base_url,
        # ⚠️ 这里就是「永不回落」的全部实现：只读这一个变量
        api_key=settings.REVIEW_LLM_API_KEY,
        model=model,
        max_tokens=int(spec.max_tokens or settings.LLM_MAX_TOKENS),
        temperature=temperature,
        independence=independence,
        executor_model=executor_model,
    )


def get_review_llm(cfg: ReviewConfig) -> BaseChatModel:
    """按评审配置构造 chat model（不走执行侧缓存、不请求 usage）。"""
    if not cfg.has_key:
        raise RuntimeError(
            "独立评审模型未配置 api_key。\n"
            f"  评审 provider = {cfg.provider} (protocol={cfg.protocol}, model={cfg.model})\n"
            "  请在 backend/.env 配置:\n"
            f"    REVIEW_LLM_PROVIDER={cfg.provider}\n"
            "    REVIEW_LLM_API_KEY=<评审模型的 API Key>\n"
            "  ⚠️ 只认 REVIEW_LLM_API_KEY，不会拿 LLM_API_KEY / DEEPSEEK_API_KEY 来用 ——\n"
            "  那样「独立评审」就变成了被评的模型给自己打分。"
        )
    return build_chat_model(cfg, include_usage=False)


class ReviewUnparseable(RuntimeError):
    """评审输出不可解析 / 结构不合法 —— 显式错误，不是结论。"""


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def _extract_json(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        return None
    for candidate in (text, *(m.group(1) for m in _FENCE.finditer(text))):
        try:
            return json.loads(candidate.strip())
        except json.JSONDecodeError:
            continue
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    return None


def verdict_from_text(text: str) -> ReviewVerdict | None:
    """模型直接回 JSON 正文时的兜底解析；解析不了或结构不合法 ⇒ None（调用方显式报错）。"""
    data = _extract_json(text)
    if not isinstance(data, dict):
        return None
    try:
        return ReviewVerdict.model_validate(data)
    except ValueError:
        return None


def _raw_text(raw: Any) -> str:
    content = getattr(raw, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content or "")


def invoke_review(llm: BaseChatModel, messages: list[BaseMessage]) -> ReviewVerdict:
    """调一次评审并返回结构化结论；不可解析 ⇒ ReviewUnparseable（不填默认结论）。

    ⚠️ 走 `chat_invoke`（业务 LLM 调用的唯一出口）：评审也是真模型调用，
      计量 / 熔断 / 限流一样不能少 —— 守卫 `test_llm_resilience_guard` 扫着。
      method 取集中配置 `structured_output_kwargs()`（MiniMax 只支持 function_calling）。
    """
    structured = llm.with_structured_output(
        ReviewVerdict, include_raw=True, **structured_output_kwargs()
    )
    out = chat_invoke(structured, messages, node="review_judge")
    parsed = out.get("parsed") if isinstance(out, dict) else out
    if isinstance(parsed, ReviewVerdict):
        return parsed
    raw = out.get("raw") if isinstance(out, dict) else None
    text = _raw_text(raw)
    verdict = verdict_from_text(text)
    if verdict is not None:
        return verdict
    reason = repr(text[:120]) if text else "（模型没有返回任何正文）"
    err = out.get("parsing_error") if isinstance(out, dict) else None
    if err:
        # ⚠️ 工具调用到了但结构校验没过（如 issues 写成坏 JSON 字符串）——
        #   把校验错挂上，排障时不用再拿模型原始响应去猜。
        reason = f"{reason}；{str(err)[:160]}"
    raise ReviewUnparseable(reason)
