"""
================================================================
模块名: llm.py
作用: LLM 工厂 — provider 无关的对话模型出口 (MiniMax / DeepSeek / OpenAI / Anthropic)
级别: L0 工业基线

对应 SPEC: 技术栈 LLM 层 / 多厂商可切换
对比课程: L1.01 ChatModel + Prompt (工厂函数的教学版)

设计思路:
  1. 为什么做成"工厂 + provider 预设表"而不是散落的 if-else?
     → 换厂商是**配置事件**, 不是代码事件。业务侧 8 个调用点
       (intent/entity/knowledge/business/troubleshoot/claim/general/
        llm_judge/extractor) 一行都不该因为换厂商而改动。
     → 新增厂商 = LLM_PROVIDERS 加一条, 不碰任何业务代码。

  2. 为什么默认走 **openai 协议** 而不是 anthropic 协议?
     → 本项目重度依赖三项能力: supervisor 的 bind_tools (function calling)、
       intent/entity 的 with_structured_output、chat.py 的 astream_events 真流式。
       这三者在 OpenAI 兼容协议下全部原生可用, **零新增依赖**。
     → MiniMax 同时提供两套端点:
         OpenAI 兼容: https://api.minimax.cn/v1   (国内) / api.minimax.io/v1 (国际)
         Anthropic 兼容: https://api.minimax.cn/anthropic
       官方对 OpenAI 兼容端的说明是"keep using your existing client
       without migrating to a new SDK"。走 Anthropic 端点则要引入
       langchain-anthropic, 且 MiniMax 的 thinking 块回传规则要额外适配。
     → 所以 anthropic 协议**保留但非默认**, 供确有需要时切换。

  3. ⚠️ 兼容性: **不跨厂商静默回落** —— 老 .env 只配了 DEEPSEEK_API_KEY
     的部署, 升级后会在 get_llm() 处**明确报错**, 而不是偷偷拿 DeepSeek key
     去打默认厂商(MiniMax)换一个含义完全不同的 401。
     → 为什么"报错"比"自动兼容"好: 后者把排障方向带偏到"key 失效/网络/模型名",
        而真实原因只是"该换厂商配置了"。明确的报错文案里直接给出要补哪几行。
     → 迁移方式: 在 .env 补 LLM_PROVIDER=deepseek (或改成新厂商的 key)。
     曾有一段不可达的"自动回落"代码, 会让读代码的人误以为老配置能平滑迁移,
     实际运行时会硬失败 —— 已删除, 见 resolve_llm_config 的 api_key 段注释。

  4. ⚠️ MiniMax 特有的两个坑 (已在这里处理, 别处不需要知道):
     a) max_tokens **把 thinking token 计入上限**。设小了会得到
        stop_reason=max_tokens 且**没有文本输出** —— 表现为"模型不回话",
        很容易被误判成 prompt 问题。默认给 8192。
     b) temperature 取值范围 [0, 2] (推荐 1.0), 超范围直接报错。
        我们的分类场景用 0.0~0.7, 在范围内, 但仍做钳制防御。

LangChain/LangGraph 抽象映射:
  - ChatOpenAI / ChatAnthropic: BaseChatModel 统一接口, 上层无感
  - streaming=True: 让 .invoke() 走流式端点并聚合, astream_events 的
    on_chat_model_stream 才有逐 token 数据 (Phase 1 真流式的必要条件)
  - with_structured_output / bind_tools: 都由 BaseChatModel 提供, 协议无关

运行方式:
  python -m app.utils.llm    # 自检: 打印当前生效的 provider 配置
================================================================
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_core.runnables.config import run_in_executor
from pydantic import ConfigDict

from app.config import settings

logger = logging.getLogger(__name__)


# ============================================================
# Provider 预设表 — 新增厂商加一条即可
# ============================================================


class ProviderSpec:
    """一个厂商预设。base_url/model 为 None 表示"回落到通用配置"。"""

    __slots__ = ("name", "protocol", "base_url", "model", "api_key", "max_tokens",
                 "temperature_range", "note")

    def __init__(
        self,
        name: str,
        protocol: str,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        max_tokens: int = 8192,
        temperature_range: tuple[float, float] = (0.0, 2.0),
        note: str = "",
    ):
        self.name = name
        self.protocol = protocol
        self.base_url = base_url
        self.model = model
        self.api_key = api_key
        self.max_tokens = max_tokens
        self.temperature_range = temperature_range
        self.note = note


LLM_PROVIDERS: dict[str, ProviderSpec] = {
    "minimax": ProviderSpec(
        name="minimax",
        protocol="openai",
        base_url="https://api.minimax.cn/v1",   # 国内; 国际站改 api.minimax.io/v1
        model="MiniMax-M3",                      # 1M 上下文, 官方定位 agentic/tool use/coding
        api_key="",
        max_tokens=8192,
        temperature_range=(0.0, 2.0),
        note="thinking token 计入 max_tokens; M3.1-Flash-Preview 暂仅 Token Plan 可用",
    ),
    "deepseek": ProviderSpec(
        name="deepseek",
        protocol="openai",
        base_url=None,   # 读 settings.DEEPSEEK_BASE_URL
        model=None,      # 读 settings.DEEPSEEK_MODEL
        api_key="",
        max_tokens=4096,
        temperature_range=(0.0, 2.0),
        note="OpenAI 兼容, 原默认供应商",
    ),
    "openai": ProviderSpec(
        name="openai",
        protocol="openai",
        base_url="https://api.openai.com/v1",
        # ⚠️ model/base_url 不能留 None: 留 None 时若 LLM_MODEL 也没配,
        #   ChatOpenAI 会抛裸 pydantic ValidationError ("model Input should be
        #   a valid string"), 把排障带偏到 pydantic —— 而不是我们自己的报错。
        model="gpt-4o-mini",
        api_key="",
        max_tokens=4096,
        temperature_range=(0.0, 2.0),
        note="需 LLM_API_KEY; base_url/model 可被 LLM_BASE_URL/LLM_MODEL 覆盖",
    ),
    "anthropic": ProviderSpec(
        name="anthropic",
        protocol="anthropic",
        base_url=None,
        model="claude-sonnet-4-5",
        api_key="",
        max_tokens=8192,
        temperature_range=(0.0, 1.0),
        note="需 pip install langchain-anthropic",
    ),
}


# ============================================================
# 解析后的配置
# ============================================================


class ResolvedLLM:
    """一次 get_llm() 实际生效的全部参数 —— 自检与排障看这个"""

    def __init__(self, provider, protocol, base_url, api_key, model,
                 max_tokens, temperature):
        self.provider = provider
        self.protocol = protocol
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    def describe(self) -> str:
        key = f"已配置, 长度 {len(self.api_key)}" if self.api_key else "❌ 未配置"
        return (
            f"provider={self.provider} protocol={self.protocol}\n"
            f"  base_url  : {self.base_url}\n"
            f"  model     : {self.model}\n"
            f"  api_key   : {key}\n"
            f"  max_tokens: {self.max_tokens}\n"
            f"  temp      : {self.temperature}"
        )


def resolve_llm_config(
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> ResolvedLLM:
    """
    把「provider 预设 + 通用配置 + 调用点覆盖」合成一份最终配置。**纯函数**。

    优先级(高 → 低):
      1. 调用点显式传参 (get_llm(model=..., temperature=...))
      2. 通用配置 LLM_BASE_URL / LLM_MODEL / LLM_MAX_TOKENS
      3. provider 预设
      4. DeepSeek 旧配置 (仅当 provider=deepseek)
    """
    provider_name = (settings.LLM_PROVIDER or "").strip().lower() or "deepseek"
    spec = LLM_PROVIDERS.get(provider_name)
    if spec is None:
        # 未登记的 provider 不该让整个应用起不来: 退回 openai 协议 + 通用配置
        logger.warning(
            "未登记的 LLM_PROVIDER=%r, 按 openai 协议处理。可选: %s",
            provider_name, ", ".join(sorted(LLM_PROVIDERS)),
        )
        spec = ProviderSpec(name=provider_name, protocol=settings.LLM_PROTOCOL or "openai")

    # --- base_url ---
    base_url = settings.LLM_BASE_URL or spec.base_url
    if not base_url and provider_name == "deepseek":
        base_url = settings.DEEPSEEK_BASE_URL

    # --- model ---
    final_model = model or settings.LLM_MODEL or spec.model
    if not final_model and provider_name == "deepseek":
        final_model = settings.DEEPSEEK_MODEL

    # --- api_key ---
    # ⚠️ 严格模式: **不跨厂商静默回落**。
    #    LLM_PROVIDER 的类默认值是 "minimax", 所以只有显式把 provider 设成
    #    deepseek 时才会读 DEEPSEEK_API_KEY。这意味着"老 .env 只配了
    #    DEEPSEEK_API_KEY"的部署升级后会**明确报错**, 而不是偷偷拿 DeepSeek
    #    key 去打 MiniMax 拿到一个 401。
    #    明确报错 >> 401: 后者会把排障方向带偏到"key 失效"上, 而真实原因是
    #    "该换厂商配置了"。迁移方法见 get_llm() 的报错文案与 .env.example。
    api_key = settings.LLM_API_KEY or spec.api_key
    if not api_key and provider_name == "deepseek":
        api_key = settings.DEEPSEEK_API_KEY

    # --- 采样参数: 钳制到 provider 允许的范围 ---
    lo, hi = spec.temperature_range
    final_temp = settings.LLM_TEMPERATURE if temperature is None else temperature
    final_temp = max(lo, min(float(final_temp), hi))

    # ⚠️ 顺序: 显式调用参数 > provider 预设 > 通用配置。
    #    反过来写 (settings 在前) 会让预设永远不生效: LLM_MAX_TOKENS 默认 8192
    #    是真值, deepseek/openai 预设里写的 4096 永远轮不到 —— 预设表就成了
    #    一个骗人的字段。通用配置作为"用户显式调过"的信号, 放在预设之后。
    final_max = max_tokens or spec.max_tokens or settings.LLM_MAX_TOKENS

    # --- protocol 解析 ---
    # ⚠️ 显式选中某个预设时, **预设的 protocol 优先**。
    #    LLM_PROTOCOL 有类默认值 "openai" (绝大多数用户不会去动它),
    #    若写成 `settings.LLM_PROTOCOL or spec.protocol`, 预设里的协议永远
    #    被那个默认值挡住: LLM_PROVIDER=anthropic 会构造出一个 base_url 指向
    #    api.anthropic.com 的 **ChatOpenAI**, OpenAI SDK 打 Anthropic Messages
    #    API → 每次调用 404/400, 而且没有任何提示指向 protocol, 排障方向被带偏。
    #    只有当用户**显式改过** LLM_PROTOCOL 时才让用户的选择说话。
    _explicit_protocol = (settings.LLM_PROTOCOL or "").strip().lower()
    _spec_protocol = (spec.protocol or "openai").strip().lower()
    if _explicit_protocol and _explicit_protocol != "openai":
        # 用户显式指定了协议 (含 anthropic) —— 尊重用户
        protocol = _explicit_protocol
    else:
        # 默认值或未设置 → 用预设自己的协议
        protocol = _spec_protocol

    return ResolvedLLM(
        provider=provider_name,
        protocol=protocol,
        base_url=base_url,
        api_key=api_key,
        model=final_model,
        max_tokens=int(final_max),
        temperature=final_temp,
    )


# ============================================================
# Public API (Seam)
# ============================================================

# ============================================================
# 实例缓存 (连接池复用)
# ============================================================
# 每次新建 ChatOpenAI 意味着每实例独享一个 httpx 连接池 → 一次对话请求内
# 4-6 次 LLM 调用互不复用 TCP/TLS, 每次重新握手 ~100-300ms 全部计入 TTFT。
# 缓存按「解析后配置」键控: env/预设变更自然产生新键, 不会拿到过期实例;
# ChatOpenAI/ChatAnthropic 线程安全, bind_tools/with_structured_output
# 返回新包装对象而不改底层实例, 复用是安全的。
# 测试隔离: conftest._reset_app_modules 每测试清空 app.* 模块 → 缓存随之重建。
_LLM_INSTANCE_CACHE: dict[tuple, BaseChatModel] = {}


#: ⭐ 进程级降级标志: 端点**不接受** usage 请求时置 True, 之后不再带。
#:
#: 为什么需要它: 有些 OpenAI 兼容端点不认 `stream_options.include_usage`
#: → 直接 400。而"默认不请求 usage"又会让成本面板的精确档永远空着
#: (这就是 LLM_INCLUDE_USAGE 此前是死配置的原因)。
#: 正确姿态是: **要** usage, 但端点拒绝时**自动永久降级**并显式记录 ——
#: 拿不到精确值还有估算兜底, 不该因为一个观测维度把整个对话打死。
_USAGE_UNSUPPORTED: bool = False


def _usage_request_enabled() -> bool:
    """是否向端点请求 token usage。"""
    if not settings.LLM_INCLUDE_USAGE:
        return False
    return not _USAGE_UNSUPPORTED


def _is_bad_request_error(exc: BaseException) -> bool:
    """端点是否拒了**请求本身**(400 类) —— 只有这类才值得"去掉 usage 再试一次"。

    ⚠️ 刻意**不**把 401/403/429 算进来:
      · 401/403 = 密钥/权限问题, 与 usage 无关, 重试只是白花一次请求;
      · 429 = 限流, 那是 SDK 重试该管的事, 不是这里。
    ⚠️ 状态码取不到时**保守**: 只在消息里出现明确的 400 形状时才认 ——
      宁可漏判(不降级, 报错让人去看), 也不误判(把真实故障当成"端点不支持 usage")。
    """
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    if status is not None:
        return status in {400, 404, 413, 415, 422}
    text = f"{type(exc).__name__}: {exc}".lower()
    return "400" in text and any(
        kw in text for kw in ("invalid", "unrecognized", "unsupported", "not supported")
    )


# ⭐ 放宽到 Runnable: chat_invoke 的 llm 已放宽(bind_tools 返回 Runnable),
#   usage 副本构造沿同一类型面 (8-AI)
def _without_usage(llm: BaseChatModel | Runnable) -> BaseChatModel | Runnable:
    """返回同一个模型但**不带 usage 请求**的副本。

    ⚠️ 必须保留其余全部配置(model/base_url/key/连接池) —— 只改一个开关。
    """
    try:
        if isinstance(llm, BaseChatModel):
            return llm.model_copy(update={"stream_usage": False})
        return llm
    except Exception:
        return llm


def _llm_cache_key(cfg: ResolvedLLM, include_usage: bool = False) -> tuple:
    """缓存键 = resolve_llm_config 的全部输出维度 (少一个维度就可能串味)"""
    return (
        cfg.provider, cfg.protocol, cfg.base_url, cfg.api_key,
        cfg.model, cfg.temperature, cfg.max_tokens,
        include_usage,
        # ⭐ 推理强度也进键：它是在 _build_openai 里读 settings 的实例维度
        #   （少这个维度 ⇒ 改了 LLM_REASONING_EFFORT 还拿回旧实例 ⇒ 静默失效）
        (settings.LLM_REASONING_EFFORT or "").strip(),
    )


def get_llm(
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> BaseChatModel:
    """
    获取 LLM 实例。**所有业务代码的统一模型出口**。

    参数:
        model: 覆盖默认模型 (留空用 LLM_MODEL / provider 预设)
        temperature: 0.0~1.0
            - 意图/实体抽取用 0.0 (要求确定性)
            - 闲聊用 0.7 (增加多样性)
            - 超范围会被钳制到 provider 允许的区间
        max_tokens: ⚠️ MiniMax 把 thinking token 计入此上限, 留空用
            LLM_MAX_TOKENS (默认 8192), 别手动调小。

    返回:
        BaseChatModel 实例 (ChatOpenAI 或 ChatAnthropic), 兼容 LangChain 生态。

    ⚠️ SSE 真流式: 真流式应使用 llm.astream() (LangChain 内置) 而非
       置 streaming=True。但 streaming=True 让 .invoke() 内部改走流式端点
       并聚合结果 — 返回值不变, 而 astream_events 的 on_chat_model_stream
       才有逐 token 数据 (TTFT 从"整节点完成"提前到"首 token")。
       api/chat.py 的 _iter_graph_events 依赖这一点, 不要去掉。
    """
    cfg = resolve_llm_config(model=model, temperature=temperature, max_tokens=max_tokens)

    if not cfg.has_key:
        # 这里刻意 fail-fast, 且抛**我们自己的**错误而不是 SDK 的。
        # SDK 在构造时抛的是 "Missing credentials ... set OPENAI_API_KEY" ——
        # OPENAI_API_KEY 根本不是本项目的配置变量名, 那条信息会把排障带偏。
        # 只想搭链子/验协议而不调模型的场景(教学模块、结构性单测),
        # 请显式注入占位 key, 而不是让生产路径为它们降级。
        raise RuntimeError(
            f"LLM 未配置 api_key。\n"
            f"  当前 provider = {cfg.provider} (protocol={cfg.protocol}, model={cfg.model})\n"
            f"  请在 backend/.env 配置:\n"
            f"    LLM_PROVIDER={cfg.provider}\n"
            f"    LLM_API_KEY=<你的 {cfg.provider} API Key>\n"
            f"    LLM_BASE_URL={cfg.base_url or '(用 provider 预设)'}\n"
            f"  注意: 不会拿 DEEPSEEK_API_KEY 去打别的厂商 —— 那样只会得到 401,\n"
            f"  把排障方向带偏。查当前配置: python -m app.utils.llm\n"
            f"  若只是想搭链子/验 Runnable 协议而不调模型, 请显式注入占位 key。"
        )

    # 同配置复用同一实例 (连接池复用); 不同配置/配置变更 → 新键 → 新实例
    # ⚠️ include_usage 进键: 降级后的实例(不带 usage)与原实例是**两个**缓存条目,
    #   否则降级后 get_llm() 还会拿回那个会 400 的实例。
    include_usage = _usage_request_enabled() and cfg.protocol != "anthropic"
    key = _llm_cache_key(cfg, include_usage)
    cached = _LLM_INSTANCE_CACHE.get(key)
    if cached is not None:
        return cached

    llm = build_chat_model(cfg, include_usage=include_usage)
    _LLM_INSTANCE_CACHE[key] = llm
    return llm


def build_chat_model(cfg: ResolvedLLM, include_usage: bool = False) -> BaseChatModel:
    """由一份**已解析配置**构造 chat model：不走实例缓存、不检查 key。

    ⭐ 为什么从 get_llm() 里抽出来（质量闭环 M4）：独立评审侧要用自己的配置
      （`app/evaluation/review/client.py::ReviewConfig`）构造模型，但**不能**
      复用 get_llm() —— 它读的是执行侧的 LLM_* 配置，且会把评审实例混进
      执行侧的缓存。两条路共用这一段构造逻辑 ⇒ 换协议/加超时只改一处。
    ⚠️ key 的有无由调用方判断：get_llm() 在调这里之前已经 fail-fast。
    """
    if cfg.protocol == "anthropic":
        return _build_anthropic(cfg)
    return _build_openai(cfg, include_usage=include_usage)


def structured_output_kwargs() -> dict:
    """
    with_structured_output 的 provider 相关参数。**所有调用点共用这一份**。

    ⚠️ 坑 3: langchain-openai 1.x 的 with_structured_output 默认用
       method="json_schema"(strict 模式, 走 response_format)。MiniMax **不支持**
       response_format —— 实测 json_schema 与 json_mode 均失败, 只有
       method="function_calling"(走 tool_calls) 能拿到结构化结果。
       散落硬编码会漏, 集中在这里换厂商只改一处。
    """
    return {"method": settings.LLM_STRUCTURED_METHOD or "function_calling"}


def _thinking_extra_body(provider: str = "") -> dict:
    """
    MiniMax 的思考块处理。**只对 minimax 生效**。

    ⚠️ 坑 1: 不带任何 extra_body 时, MiniMax-M3 的 content 会以 "<think>...</think>"
       开头 —— 思考内容混在正文里。任何按正文解析的下游(结构化输出、JSON 打分、
       前端渲染)都会吃到这坨标记, 表现为莫名其妙的解析失败。

    ⚠️ 坑 2: 官方文档要求 split 模式下, **多轮工具调用必须原样回带完整 assistant
       消息(含 reasoning_details)**, 否则思维链断裂。而 LangChain 默认不保留该
       字段。所以默认选 off —— 对企业内部知识库这类以分类/抽取/检索问答为主的场景,
       关思考更快更省, 也避开这个往返陷阱。确实需要推理(如故障诊断)时改 split。

    ⚠️ 坑 3 (跨厂商): `thinking` / `reasoning_split` 是 **MiniMax 私有参数**。
       把它塞进任何 OpenAI 协议请求里, 对方要么忽略、要么直接拒:
       OpenAI 会返回 `Unrecognized request argument supplied: thinking` → 全部 400。
       本模块的卖点是"换厂商只改配置", 所以这里必须按 provider 分支,
       否则切到 openai/anthropic/任何第三方兼容端点时全线打不通。
    """
    if (provider or "").strip().lower() != "minimax":
        return {}

    mode = (settings.LLM_THINKING or "off").strip().lower()
    if mode == "split":
        return {"reasoning_split": True}
    return {"thinking": {"type": "disabled"}}


def _build_openai(cfg: ResolvedLLM, include_usage: bool = False) -> BaseChatModel:
    """OpenAI 兼容协议 — 覆盖 MiniMax / DeepSeek / OpenAI, 零额外依赖"""
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(  # type: ignore[call-arg]
        model=cfg.model,
        api_key=cfg.api_key,
        base_url=cfg.base_url,
        temperature=cfg.temperature,
        max_tokens=cfg.max_tokens,
        streaming=True,          # 见 get_llm() docstring 的 SSE 说明
        # ⭐ 请求端点回 token usage (2026-10-22 接线)。
        #   此前 LLM_INCLUDE_USAGE 是个**死配置**(定义在 config 里, 全仓无人读)
        #   → 端点从不被要求回 usage → 成本面板的"精确档"恒空, 只剩估算档。
        #   LangChain 的 stream_usage=True 会给流式请求加上
        #   stream_options={"include_usage": true}, 让端点在最后一个 chunk 带上用量。
        #   ⚠️ 不支持该参数的端点会 400 → chat_invoke 会自动去掉 usage 重试一次
        #   并**永久降级**(见 _is_bad_request_error / _USAGE_UNSUPPORTED)。
        stream_usage=include_usage,
        extra_body=_thinking_extra_body(cfg.provider),
        # ⭐ 推理强度（OpenAI 标准字段）：留空 = 不传（走端点默认）。
        #   部分 qwen 代理不显式传 reasoning_effort="none" 时只吐思考内容、
        #   流式正文 content 为空 ⇒ 见 settings.LLM_REASONING_EFFORT 的注释。
        reasoning_effort=(settings.LLM_REASONING_EFFORT or "").strip() or None,
        # ⚠️ 超时与重试 (2026-10-21): 此前这两个参数**没传** → 走 SDK 默认值
        #   (超时 ~600s、2 次重试)。上游挂死时一个请求能拖到分钟级, 而且
        #   没有任何"快速失败"的闸。
        #   重试交给 SDK 而不是手写: SDK 的重试发生在 HTTP 层、**尚未开始流式
        #   之前**, 手写重试会在"已经吐过 token 之后"重放 → 答案重复。
        timeout=float(settings.LLM_TIMEOUT),
        max_retries=max(0, int(settings.LLM_MAX_RETRIES)),
    )


def _build_anthropic(cfg: ResolvedLLM) -> BaseChatModel:
    """Anthropic 协议 — 需额外装 langchain-anthropic"""
    try:
        from langchain_anthropic import ChatAnthropic
    except ImportError as e:
        raise RuntimeError(
            "LLM_PROTOCOL=anthropic 需要额外依赖: pip install langchain-anthropic "
            "(或改用 LLM_PROTOCOL=openai, MiniMax/DeepSeek 都提供 OpenAI 兼容端点, "
            "零新增依赖)"
        ) from e

    kwargs = {
        "model": cfg.model,
        "api_key": cfg.api_key,
        "temperature": cfg.temperature,
        "max_tokens": cfg.max_tokens,
        "streaming": True,
    }
    if cfg.base_url:
        kwargs["anthropic_api_url"] = cfg.base_url
    return ChatAnthropic(**kwargs)


def describe_llm() -> str:
    """当前生效配置 (脱敏) — 自检与排障用"""
    return resolve_llm_config().describe()


def list_providers() -> list[str]:
    return sorted(LLM_PROVIDERS)


# ============================================================
# 统一调用出口 chat_invoke (2026-10-21)
# ============================================================
# ⭐ 为什么需要它 (三个理由, 都是实测出来的):
#   1. **LLM span 覆盖率**: 此前 LLM 级 trace 靠 LangChain callback 采集,
#      而生产库里 691 个 node span 只配 1 个真实 llm span —— 回调事件对
#      "图节点内部直接调用的 llm.invoke()" 基本不触发。改成由**调用点自己**
#      写 span, 覆盖率由构造保证, 不依赖回调传播。
#   2. **韧性**: 此前主 LLM 出口没有 timeout / 重试 / 熔断, 而
#      utils/resilience.py 那套只接在判定模型上。现在两者共用同一份实现。
#   3. **失败语义统一**: 调用点只管 try/except, 熔断打开与限流都变成
#      明确的异常类型, 由各调用点按既有降级模式处理。
#
# ⚠️ 纪律: 业务代码**只经由** chat_invoke 调用模型。直接 llm.invoke() 的
#   地方不会被计量、不会被熔断保护 —— 与"ActionBus 是副作用唯一收口点"同款。


class LLMCircuitOpen(RuntimeError):
    """熔断打开: 连续失败达阈值, 快速失败而不是继续堆积无效请求。

    ⭐ 为什么单独一个异常类型: 调用点要能**区分**"上游挂了"与"参数错了" ——
    熔断打开时的正确反应是走降级(静态映射/兜底文案), 而不是重试或报错。
    """


class LLMRateLimited(RuntimeError):
    """限流: 超出 LLM_RATE_LIMIT_RPM。"""


# 模块级单例 (与 decision_client.py 同款纪律: 熔断/限流状态必须跨实例共享,
# 否则每个新的 LLM 实例都带一个全新的熔断器 → 永远触发不了阈值)
_LLM_BREAKER: Any = None
_LLM_BUCKET: Any = None


def _get_llm_breaker():
    """主 LLM 路径的熔断器 (模块级单例)。

    ⚠️ 配置独立于判定模型: 判定模型是百炼 1200 RPM 的独立配额,
    主模型是 MiniMax/DeepSeek 的配额。共用一套阈值会互相误伤。
    """
    global _LLM_BREAKER
    if _LLM_BREAKER is None:
        from app.utils.resilience import CircuitBreaker

        _LLM_BREAKER = CircuitBreaker(
            failure_threshold=max(1, int(settings.LLM_CIRCUIT_FAILURE_THRESHOLD)),
            recovery_timeout=float(settings.LLM_CIRCUIT_RECOVERY_TIMEOUT),
        )
    return _LLM_BREAKER


def _get_llm_bucket():
    """主 LLM 路径的令牌桶 (0 RPM = 不限流 → 返回 None)。"""
    global _LLM_BUCKET
    rpm = int(settings.LLM_RATE_LIMIT_RPM or 0)
    if rpm <= 0:
        return None
    if _LLM_BUCKET is None:
        from app.utils.resilience import TokenBucket

        _LLM_BUCKET = TokenBucket(
            capacity=max(1, rpm // 60),
            refill_rate=rpm / 60.0,
        )
    return _LLM_BUCKET


def reset_llm_resilience() -> None:
    """复位熔断/限流状态 (测试用; 生产不需要)。"""
    global _LLM_BREAKER, _LLM_BUCKET
    _LLM_BREAKER = None
    _LLM_BUCKET = None


def _messages_text(messages: Any) -> str:
    """把 messages (或纯字符串) 拍平成文本, 用于 token 估算。"""
    if isinstance(messages, str):
        return messages
    parts: list[str] = []
    for m in messages or []:
        content = getattr(m, "content", None)
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    parts.append(str(part.get("text", "")))
                else:
                    parts.append(str(part))
        elif content is not None:
            parts.append(str(content))
    return "\n".join(parts)


def _extract_token_usage(response: Any) -> tuple[int | None, int | None]:
    """从响应里取 token 用量, 取不到返回 (None, None)。

    ⭐ 三个来源按可靠性排序:
      ① AIMessage.usage_metadata — LangChain 的标准位, 由 provider 的 usage
         归一而来 (流式下若端点在最后一个 chunk 带了 usage, 也会被聚合到这里);
      ② response_metadata["usage"] — 原始 OpenAI 形状;
      ③ llm_output["token_usage"] — 老式通道。
    ⚠️ **取不到就返回 None, 不要写 0**: 写 0 会让"没有用量"与"用量为零"
    无法区分, 聚合出来就是个假的 0。
    """
    try:
        um = getattr(response, "usage_metadata", None) or {}
        ti = um.get("input_tokens")
        to = um.get("output_tokens")
        if ti is not None or to is not None:
            return ti, to
    except Exception:
        pass
    try:
        usage = (getattr(response, "response_metadata", None) or {}).get("usage") or {}
        ti = usage.get("prompt_tokens")
        to = usage.get("completion_tokens")
        if ti is None:
            ti = usage.get("input_tokens")
        if to is None:
            to = usage.get("output_tokens")
        if ti is not None or to is not None:
            return ti, to
    except Exception:
        pass
    try:
        usage = (getattr(response, "llm_output", None) or {}).get("token_usage") or {}
        ti = usage.get("prompt_tokens")
        to = usage.get("completion_tokens")
        if ti is not None or to is not None:
            return ti, to
    except Exception:
        pass
    return None, None


def _response_output_text(response: Any) -> str:
    """把响应里的**输出**拍平成文本 (用于 token 估算)。

    ⚠️ 要算 tool_calls 的参数: 结构化输出走 function_calling 时,
    content 是空串, 真正的输出在 tool_calls[].args 里 —— 只看 content
    会把 tokens_out 估成 1, 成本账目直接失真。
    """
    parts: list[str] = []
    content = getattr(response, "content", None)
    if isinstance(content, str):
        parts.append(content)
    for tc in (getattr(response, "tool_calls", None) or []):
        args = getattr(tc, "args", None)
        if args is not None:
            parts.append(str(args))
    return "\n".join(parts)


def _record_llm_span(
    node: str,
    llm: Any,
    t0: float,
    *,
    status: str,
    messages: Any = None,
    response: Any = None,
    error: BaseException | None = None,
) -> None:
    """落一条 llm span。失败静默 —— 可观测不反噬业务。"""
    try:
        from app.observability.tracer import (
            TOKEN_SOURCE_ESTIMATE,
            TOKEN_SOURCE_UNKNOWN,
            TOKEN_SOURCE_USAGE,
            current_run_identity,
            current_trace_context,
            estimate_tokens,
            record_span,
        )
    except Exception:
        return

    # ⭐ include_raw=True 的结构化输出返回 {"raw": AIMessage, "parsed": ...}。
    #   usage 只在 raw 上, 所以这里拆开 —— 否则结构化调用会被误判成
    #   "没有输出", tokens_out 估成 0。
    raw_response = response
    if isinstance(response, dict) and response.get("raw") is not None:
        raw_response = response["raw"]

    # ⭐ 给响应盖"已计量"章 → 回调链路看到章就不写第二行。
    #   套壳场景 (MeteredChatModel) 里外层模型的回调事件在 _generate 之外
    #   发生, suppress_callback_llm_span 抑制不到, 只能靠这个章。
    if raw_response is not None:
        try:
            from app.observability.tracer import mark_metered

            mark_metered(raw_response)
        except Exception:
            pass

    tokens_in: int | None = None
    tokens_out: int | None = None
    source = TOKEN_SOURCE_UNKNOWN

    if status == "ok" and raw_response is not None:
        tokens_in, tokens_out = _extract_token_usage(raw_response)
        if tokens_in is not None or tokens_out is not None:
            source = TOKEN_SOURCE_USAGE
        else:
            # ⭐ 没有 usage → 写**估算值**并标注口径。
            #   写 NULL/0 会让聚合里的 SUM(COALESCE(...,0)) 恒为 0 ——
            #   大盘显示的 token 是假的, 而每一层自检都是绿的。
            tokens_in = estimate_tokens(_messages_text(messages))
            tokens_out = estimate_tokens(_response_output_text(raw_response))
            source = TOKEN_SOURCE_ESTIMATE

    ctx = current_trace_context() or {}
    meta = {
        "model": str(
            getattr(llm, "model_name", "") or getattr(llm, "model", "") or ""
        ),
        "token_source": source,
    }
    if error is not None:
        meta["error_type"] = type(error).__name__
        meta["error"] = str(error)[:200]

    run_id, thread_id = current_run_identity()
    if not run_id:
        # 没有回调上下文 (CLI / 单测直调) → 用显式设置的上下文, 再兜一个本地 id
        run_id = str(ctx.get("run_id") or f"run_local_{uuid.uuid4().hex[:12]}")
        thread_id = str(ctx.get("thread_id") or "")

    try:
        record_span(
            run_id=run_id,
            thread_id=thread_id,
            kind="llm",
            name=node or "llm",
            duration_ms=(time.time() - t0) * 1000,
            status=status,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            meta=meta,
            token_source=source,
        )
    except Exception:
        pass


def chat_invoke(
    # ⭐ Runnable 而非 BaseChatModel: 调用方常传 `llm.bind_tools(tools)` 的返回值
    #   (langchain 把它标成 Runnable —— 运行时就是绑定了工具的 chat model, 8-AI)
    llm: BaseChatModel | Runnable,
    messages: Any,
    *,
    node: str = "",
    **kwargs: Any,
) -> Any:
    """**所有业务 LLM 调用的唯一出口**。

    参数:
        llm: 模型实例 (通常来自 get_llm())
        messages: 消息列表或纯字符串
        node: 归属的图节点名 (如 "knowledge_agent") —— 写进 span, 让
            "这次 LLM 调用是哪个 agent 发的"有据可查
        kwargs: 透传给 llm.invoke (如 stop=)

    返回: 模型的响应对象 (AIMessage)

    职责 (四件, 都必须在这里做, 散到调用点就会出现"有的调用被计量、有的没有"):
      ① 熔断检查 —— 打开则抛 LLMCircuitOpen (快速失败)
      ② 限流检查 —— 超额则抛 LLMRateLimited
      ③ 调用并计时
      ④ 落一条 llm span (token 有精确值写精确值, 没有就写估算值并标注口径)

    失败语义:
        - 调用异常 → 熔断计数 +1, 落 error span, **原样抛出** (不吞)
          调用点按各自的既有降级模式处理。
        - 熔断打开 / 限流 → 抛 LLMCircuitOpen / LLMRateLimited, **不落 span**
          (根本没发出去, 记一条 span 会让"调用次数"虚高)。
    """
    # ⚠️ global 必须在**任何使用之前**声明(用了再声明是 SyntaxError):
    #   这个名字在本函数里既读又写(降级标志)。
    global _USAGE_UNSUPPORTED

    breaker = _get_llm_breaker()
    bucket = _get_llm_bucket()

    if bucket is not None and not bucket.allow():
        raise LLMRateLimited(
            f"LLM 限流: 超过 {settings.LLM_RATE_LIMIT_RPM} RPM, 本次请求未发出"
        )
    if not breaker.allow_request():
        raise LLMCircuitOpen(
            f"LLM 熔断打开: 连续失败 {breaker.failures} 次, "
            f"等待 {breaker.recovery_timeout}s 后半开探测"
        )

    t0 = time.time()
    # ⭐ 降级后不要再用"会 400 的那个实例": 进程级标志已置位时, 后续每一次
    #   调用都先换成不带 usage 的副本 → 只发一次请求, 不反复翻车。
    if _USAGE_UNSUPPORTED and getattr(llm, "stream_usage", False):
        llm = _without_usage(llm)
    try:
        # ⚠️ 这里抑制回调写 llm span —— 本函数自己写一行, 回调再写就双计了
        #   (token 与耗时都翻倍, 大盘数字直接失真)。
        #   回调那条路留着覆盖"框架内部自己调的模型"(如 ReAct 内部), 那些
        #   没经过 chat_invoke 的调用不会撞上。
        from app.observability.tracer import suppress_callback_llm_span

        with suppress_callback_llm_span():
            response = llm.invoke(messages, **kwargs)
    except Exception as exc:
        # ⭐⭐ 端点不认 usage 请求 → 去掉 usage 重试一次(2026-10-22 接线)。
        #   判据是**自验证**的: 带 usage 失败、去掉 usage 成功 → 才认定是
        #   usage 的锅(并永久降级); 去掉 usage **也**失败 → 抛**原始**错误,
        #   真实原因不被掩盖(否则一次普通的 400 会被误判成"端点不支持 usage")。
        if _is_bad_request_error(exc) and getattr(llm, "stream_usage", False):
            fallback = _without_usage(llm)
            try:
                with suppress_callback_llm_span():
                    response = fallback.invoke(messages, **kwargs)
            except Exception:
                breaker.record_failure()
                _record_llm_span(node, llm, t0, status="error", messages=messages, error=exc)
                raise
            _USAGE_UNSUPPORTED = True
            logger.warning(
                "[llm] 端点拒绝了 usage 请求(去掉 include_usage 后成功) → "
                "本进程不再请求 usage, token 口径回落为估算。原始错误: %s: %s",
                type(exc).__name__, str(exc)[:200],
            )
            breaker.record_success()
            _record_llm_span(node, llm, t0, status="ok", messages=messages, response=response)
            return response
        breaker.record_failure()
        _record_llm_span(node, llm, t0, status="error", messages=messages, error=exc)
        raise
    breaker.record_success()
    _record_llm_span(node, llm, t0, status="ok", messages=messages, response=response)
    return response


# ============================================================
# 计量壳 (给"框架内部自己调模型"的场景用)
# ============================================================
# ⭐ 什么时候需要它: 有些 LLM 调用不是我们直接 invoke 的, 而是框架内部
#   调的 —— ReAct 诊断 (create_react_agent) 与 deepagents 就是这种。
#   它们拿到的是**模型实例**, 于是用 MeteredChatModel 把真模型包一层,
#   让它们的内部调用也落 span。
#
# ⚠️ 为什么不直接用 callback: 同上, 回调通道在"嵌套调用"上更不可靠
#   (生产库实测: 691 个 node span 只配 1 个真实 llm span)。


class MeteredRunnable(Runnable):
    """包装一个已 bind_tools 的 runnable, 调用时落 span。

    ⚠️ 必须是 Runnable 子类: create_react_agent / with_structured_output
    会对 bind_tools 的结果做 `|` 组合 (RunnableMap(raw=llm) | parser),
    普通对象不支持运算符 → 会在构造期炸。
    ⚠️ 但**不能**用 pydantic 字段写: langchain-core 1.6 的 Runnable **不是**
    pydantic 模型 (没有 model_fields), 所以字段式构造会报
    "MeteredRunnable() takes no arguments"。这里用普通 __init__。
    """

    def __init__(self, inner: Any, node: str = ""):
        self.inner = inner
        self.node = node

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        return chat_invoke(self.inner, input, node=self.node, **kwargs)

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        return await run_in_executor(None, self.invoke, input, config, **kwargs)

    def __getattr__(self, item: str) -> Any:
        # 透传未实现的方法 (stream / batch / with_fallback 等) 给真实对象。
        # ⚠️ 必须显式跳过 dunder, 否则 copy/pickle 之类会拿到奇怪的东西。
        if item.startswith("__"):
            raise AttributeError(item)
        return getattr(self.inner, item)


class MeteredChatModel(BaseChatModel):
    """包在真实模型外面的计量壳 (见上方说明)。

    ⚠️ 行为上必须与真模型等价: 业务代码只看得到"一个能 bind_tools、能 invoke
    的模型", 不应该知道底下套了壳。所以 bind_tools 的结果仍然支持工具调用,
    _generate 仍然返回正常的 ChatResult。
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    inner: Any = None
    node: str = ""

    @property
    def _llm_type(self) -> str:
        return "metered-chat-model"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        from langchain_core.outputs import ChatGeneration, ChatResult

        # ⚠️ 内层真实模型的回调事件要抑制 —— 否则一次逻辑调用会触发
        #   "内层 + 外层"两对回调事件, 加上 chat_invoke 自己写的一行 → 2~3 行。
        #   外层那一对靠"已计量章"抑制 (见 tracer.is_metered)。
        from app.observability.tracer import suppress_callback_llm_span

        with suppress_callback_llm_span():
            response = chat_invoke(
                self.inner, messages, node=self.node, stop=stop, **kwargs
            )
        return ChatResult(generations=[ChatGeneration(message=response)])

    def bind_tools(self, tools, **kwargs):
        bound = self.inner.bind_tools(tools, **kwargs)
        return MeteredRunnable(bound, node=self.node)


if __name__ == "__main__":
    print("=" * 68)
    print("LLM 工厂自检")
    print("=" * 68)
    print("已登记 provider:", ", ".join(list_providers()))
    print()
    print(describe_llm())
    print()
    spec = LLM_PROVIDERS.get((settings.LLM_PROVIDER or "").lower())
    if spec and spec.note:
        print(f"⚠️ {spec.name}: {spec.note}")
