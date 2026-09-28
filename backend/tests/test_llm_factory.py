"""
================================================================
模块名: test_llm_factory.py
作用: LLM 工厂测试 — provider 解析、优先级、钳制、降级纪律
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — 多厂商 LLM 出口 seam
================================================================
"""

import pytest
from app.utils import llm as llm_mod


@pytest.fixture
def fresh(monkeypatch):
    """
    每次都用干净配置覆盖, 避免受开发者本机 .env 干扰。

    ⚠️ 只 monkeypatch 单个属性, 不要动 settings 的 __class__ —— 那是全局单例,
    改了会污染同进程内其他测试。
    """
    def _make(**overrides):
        for k, v in overrides.items():
            monkeypatch.setattr(llm_mod.settings, k, v, raising=False)
        return llm_mod.settings
    return _make


class TestProviderRegistry:
    def test_minimax_registered(self):
        spec = llm_mod.LLM_PROVIDERS["minimax"]
        assert spec.protocol == "openai"
        assert spec.base_url.startswith("https://api.minimax.cn")
        assert spec.model.startswith("MiniMax-")

    def test_minimax_default_is_openai_protocol(self):
        """
        ⭐ 为什么默认 openai 而不是 anthropic:
        本项目依赖 bind_tools / with_structured_output / astream_events 三项能力,
        它们在 OpenAI 兼容协议下原生可用 → 零新增依赖。
        """
        assert llm_mod.LLM_PROVIDERS["minimax"].protocol == "openai"

    def test_list_providers_contains_known(self):
        for p in ("minimax", "deepseek", "openai", "anthropic"):
            assert p in llm_mod.list_providers()


class TestResolution:
    def test_minimax_preset_used_when_unset(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="", LLM_BASE_URL="", LLM_MODEL="")
        cfg = llm_mod.resolve_llm_config()
        assert cfg.base_url == "https://api.minimax.cn/v1"
        assert cfg.model == "MiniMax-M3"

    def test_explicit_config_beats_preset(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k",
              LLM_BASE_URL="https://api.minimax.io/v1", LLM_MODEL="MiniMax-M2.7")
        cfg = llm_mod.resolve_llm_config()
        assert cfg.base_url == "https://api.minimax.io/v1", "国际站应可覆盖"
        assert cfg.model == "MiniMax-M2.7"

    def test_call_site_args_bebeat_everything(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_MODEL="MiniMax-M3")
        cfg = llm_mod.resolve_llm_config(model="MiniMax-M2.5", temperature=0.0)
        assert cfg.model == "MiniMax-M2.5"
        assert cfg.temperature == 0.0

    def test_max_tokens_default_is_generous(self, fresh):
        """
        ⭐ MiniMax 把 thinking token 计入 max_tokens。
        设小了会 stop_reason=max_tokens 且无文本输出。
        """
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_MAX_TOKENS=8192)
        assert llm_mod.resolve_llm_config().max_tokens == 8192

    def test_anthropic_protocol_respected(self, fresh):
        fresh(LLM_PROVIDER="anthropic", LLM_PROTOCOL="anthropic", LLM_API_KEY="k")
        assert llm_mod.resolve_llm_config().protocol == "anthropic"


class TestTemperatureClamping:
    def test_clamps_to_provider_range(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        # minimax 范围 [0, 2]
        assert llm_mod.resolve_llm_config(temperature=5.0).temperature == 2.0
        assert llm_mod.resolve_llm_config(temperature=-1.0).temperature == 0.0

    def test_classification_temps_pass_through(self, fresh):
        """业务侧用的 0.0 / 0.1 / 0.7 都应在范围内原样透传"""
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        for t in (0.0, 0.1, 0.7):
            assert llm_mod.resolve_llm_config(temperature=t).temperature == t


class TestNoCrossProviderFallback:
    """
    ⭐ 纪律: 绝不拿 DEEPSEEK_API_KEY 去打别的厂商。

    那样会得到 401 鉴权失败, 把排障方向带偏到"key 过期了",
    而真实原因是"该配新厂商的 key 了"。宁可明确报错。
    """

    def test_minimax_without_key_does_not_borrow_deepseek(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="", DEEPSEEK_API_KEY="sk-deepseek-real")
        cfg = llm_mod.resolve_llm_config()
        assert cfg.has_key is False
        assert cfg.api_key == ""

    def test_deepseek_provider_does_use_deepseek_key(self, fresh):
        fresh(LLM_PROVIDER="deepseek", LLM_API_KEY="", DEEPSEEK_API_KEY="sk-deepseek-real")
        cfg = llm_mod.resolve_llm_config()
        assert cfg.api_key == "sk-deepseek-real"

    def test_get_llm_raises_actionable_error_without_key(self, fresh):
        """
        缺 key 时 fail-fast, 且抛**我们自己的**错误。

        ⚠️ 不能让 SDK 抛: 它说的是 "set OPENAI_API_KEY" —— 那不是本项目的
        配置变量名, 会把排障方向带偏。
        """
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="", DEEPSEEK_API_KEY="")
        with pytest.raises(RuntimeError) as ei:
            llm_mod.get_llm()
        msg = str(ei.value)
        assert "LLM_API_KEY" in msg
        assert "minimax" in msg, "报错应指名当前 provider"
        assert "OPENAI_API_KEY" not in msg, "不要把 SDK 的误导性变量名透出去"

    def test_error_message_points_at_right_variable(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="", DEEPSEEK_API_KEY="")
        with pytest.raises(RuntimeError) as ei:
            llm_mod.get_llm()
        assert str(ei.value).count("LLM_API_KEY") >= 1

    def test_deepseek_provider_with_key_builds(self, fresh):
        # LLM_MODEL 必须在测试里清掉 —— 开发机 .env 可能配了 MiniMax,
        # 通用配置优先级高于 provider 预设, 不清会拿到 MiniMax-M3
        fresh(LLM_PROVIDER="deepseek", LLM_API_KEY="", LLM_MODEL="",
              LLM_BASE_URL="", DEEPSEEK_API_KEY="sk-x")
        llm_obj = llm_mod.get_llm(temperature=0.0)
        assert llm_obj is not None
        assert llm_obj.model_name == "deepseek-chat"


class TestBuilder:
    def test_openai_protocol_builds_chatopenai(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        llm_obj = llm_mod.get_llm(temperature=0.1)
        assert llm_obj.__class__.__name__ == "ChatOpenAI"
        assert llm_obj.model_name == "MiniMax-M3"
        assert llm_obj.max_tokens == 8192

    def test_streaming_must_stay_enabled(self, fresh):
        """
        ⚠️ P0-07 真流式: streaming=True 让 .invoke() 内部走流式端点并聚合,
        返回值不变, 但 astream_events 的 on_chat_model_stream 才有逐 token 数据。
        api/chat.py 的 _iter_graph_events 依赖它 —— 去掉会让 TTFT 退回"整节点完成"。
        """
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        assert llm_mod.get_llm().streaming is True

    def test_supervisor_capability_available(self, fresh):
        """supervisor 依赖 bind_tools 做语义路由 — 必须可用"""
        from langchain_core.tools import tool

        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        llm_obj = llm_mod.get_llm(temperature=0.0)

        @tool
        def ask_knowledge(question: str) -> str:
            """转交给知识管家"""
            return ""

        assert llm_obj.bind_tools([ask_knowledge]) is not None

    def test_structured_output_capability_available(self, fresh):
        """intent/entity 依赖 with_structured_output — 必须可用"""
        from pydantic import BaseModel

        class R(BaseModel):
            intent: str

        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        llm_obj = llm_mod.get_llm(temperature=0.0)
        assert llm_obj.with_structured_output(R) is not None

    def test_anthropic_protocol_without_dep_raises_hint(self, fresh):
        fresh(LLM_PROVIDER="anthropic", LLM_PROTOCOL="anthropic", LLM_API_KEY="k")
        try:
            llm_mod.get_llm()
        except RuntimeError as e:
            # 若已装 langchain-anthropic 则正常构造, 否则应给出可操作提示
            assert "langchain-anthropic" in str(e)
            assert "openai" in str(e), "应提示零依赖的替代方案"


class TestMiniMaxStructuredOutput:
    """
    ⭐⭐ MiniMax 接入实测踩出来的三个坑, 每一条都会让功能**静默失效或直接崩**。

    坑 1  content 被 <think> 污染:
        不带 extra_body 时 MiniMax-M3 的 content 以 "<think>...</think>" 开头,
        思考内容混在正文。任何按正文解析的下游都会莫名失败。

    坑 2  with_structured_output 默认走 json_schema 而 MiniMax 不支持:
        langchain-openai 1.x 默认 method="json_schema"(strict, 走 response_format)。
        实测 json_schema 与 json_mode 均失败, 只有 function_calling(走 tool_calls) 通。

    坑 3  thinking split 模式的多轮回带要求:
        官方文档要求 split 模式下多轮工具调用必须原样回带 reasoning_details,
        而 LangChain 默认不保留该字段 → 默认选 off 规避。
    """

    def test_thinking_is_controlled_by_default(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_THINKING="off")
        body = llm_mod._thinking_extra_body()
        assert body == {"thinking": {"type": "disabled"}}
        # 绝不返回空 dict —— 那等于让 <think> 污染 content
        assert body

    def test_split_mode_uses_reasoning_split(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_THINKING="split")
        assert llm_mod._thinking_extra_body() == {"reasoning_split": True}

    def test_built_client_carries_extra_body(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_THINKING="off")
        llm_obj = llm_mod.get_llm()
        assert llm_obj.extra_body == {"thinking": {"type": "disabled"}}

    def test_structured_method_is_function_calling(self, fresh):
        """
        ⚠️ 这条是 intent.py / entity.py 能工作的前提。
        改成 json_schema 会让两者双双解析失败, 且报错信息具有迷惑性
        (ValueError: expected value at line 1 column 1, 看不出是协议不支持)。
        """
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        kwargs = llm_mod.structured_output_kwargs()
        assert kwargs["method"] == "function_calling"
        assert kwargs["method"] != "json_schema"

    def test_structured_kwargs_is_a_fresh_dict(self, fresh):
        """每次返回新 dict, 避免调用方 mutate 后污染全局"""
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k")
        a = llm_mod.structured_output_kwargs()
        a["method"] = "json_schema"
        assert llm_mod.structured_output_kwargs()["method"] == "function_calling"


class TestIntentEntityUseCentralMethod:
    """回归: 两处 with_structured_output 必须走集中配置, 不能硬编码默认值"""

    def test_intent_passes_central_kwargs(self):
        from pathlib import Path

        src = (Path(llm_mod.__file__).resolve().parents[1]
               / "agents" / "intent.py").read_text(encoding="utf-8")
        assert "structured_output_kwargs()" in src
        # 只断言没有把 json_schema 当**实参**传下去 (注释里提到它是允许的)
        assert 'method="json_schema"' not in src
        assert "method='json_schema'" not in src

    def test_entity_passes_central_kwargs(self):
        from pathlib import Path

        src = (Path(llm_mod.__file__).resolve().parents[1]
               / "agents" / "entity.py").read_text(encoding="utf-8")
        assert "structured_output_kwargs()" in src
        assert 'method="json_schema"' not in src
        assert "method='json_schema'" not in src


class TestUnknownProvider:
    def test_unknown_provider_does_not_crash_resolve(self, fresh):
        """未登记的 provider 不该让应用起不来"""
        fresh(LLM_PROVIDER="not-a-provider", LLM_PROTOCOL="openai", LLM_API_KEY="k")
        cfg = llm_mod.resolve_llm_config()
        assert cfg.has_key is True

    def test_describe_masks_key(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="sk-supersecret-value")
        text = llm_mod.describe_llm()
        assert "sk-supersecret-value" not in text, "自检输出绝不能泄露 key"
