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

from langchain_core.language_models import BaseChatModel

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


def _llm_cache_key(cfg: ResolvedLLM) -> tuple:
    """缓存键 = resolve_llm_config 的全部输出维度 (少一个维度就可能串味)"""
    return (
        cfg.provider, cfg.protocol, cfg.base_url, cfg.api_key,
        cfg.model, cfg.temperature, cfg.max_tokens,
    )


def clear_llm_cache() -> int:
    """清空 LLM 实例缓存 (换配置/测试用), 返回清除的实例数"""
    n = len(_LLM_INSTANCE_CACHE)
    _LLM_INSTANCE_CACHE.clear()
    return n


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
    key = _llm_cache_key(cfg)
    cached = _LLM_INSTANCE_CACHE.get(key)
    if cached is not None:
        return cached

    if cfg.protocol == "anthropic":
        llm = _build_anthropic(cfg)
    else:
        llm = _build_openai(cfg)
    _LLM_INSTANCE_CACHE[key] = llm
    return llm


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


def _build_openai(cfg: ResolvedLLM) -> BaseChatModel:
    """OpenAI 兼容协议 — 覆盖 MiniMax / DeepSeek / OpenAI, 零额外依赖"""
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=cfg.model,
        api_key=cfg.api_key,
        base_url=cfg.base_url,
        temperature=cfg.temperature,
        max_tokens=cfg.max_tokens,
        streaming=True,          # 见 get_llm() docstring 的 SSE 说明
        extra_body=_thinking_extra_body(cfg.provider),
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
