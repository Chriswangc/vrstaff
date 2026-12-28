"""
================================================================
模块名: test_llm_factory.py
作用: LLM 工厂测试 — provider 解析、优先级、钳制、降级纪律
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — 多厂商 LLM 出口 seam
================================================================
"""

import ast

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
        fresh(
            LLM_PROVIDER="minimax",
            LLM_API_KEY="k",
            LLM_BASE_URL="https://api.minimax.io/v1",
            LLM_MODEL="MiniMax-M2.7",
        )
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
        fresh(
            LLM_PROVIDER="deepseek",
            LLM_API_KEY="",
            LLM_MODEL="",
            LLM_BASE_URL="",
            DEEPSEEK_API_KEY="sk-x",
        )
        llm_obj = llm_mod.get_llm(temperature=0.0)
        assert llm_obj is not None
        assert llm_obj.model_name == "deepseek-chat"


class TestBuilder:
    def test_openai_protocol_builds_chatopenai(self, fresh):
        # ⚠️ 必须清掉 LLM_MODEL / LLM_BASE_URL：它们会被开发者本机 .env 的
        #    LLM_MODEL（如真实端点配的 qwen）带偏 ⇒ 这里断言的是**预设默认值**。
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_MODEL="", LLM_BASE_URL="")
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
        """
        ⚠️ 原来写成裸 try/except + 断言只在 except 分支里 —— 一旦
        langchain-anthropic 装了 (构造成功, 不抛), 整个测试体零断言,
        pytest 照样报绿。那不是"通过", 是"什么都没检查"。
        这里改成显式判断: 构造成功就 skip, 抛错才断言提示内容。
        """
        import pytest

        fresh(LLM_PROVIDER="anthropic", LLM_PROTOCOL="anthropic", LLM_API_KEY="k")
        try:
            llm_mod.get_llm()
        except RuntimeError as e:
            # 若已装 langchain-anthropic 则正常构造, 否则应给出可操作提示
            assert "langchain-anthropic" in str(e)
            assert "openai" in str(e), "应提示零依赖的替代方案"
        else:
            pytest.skip("已安装 langchain-anthropic, 构造成功属于预期")

    def test_anthropic_preset_selects_anthropic_protocol(self, fresh):
        """
        ⚠️ 回归: LLM_PROTOCOL 有类默认值 "openai", 若解析写成
        `settings.LLM_PROTOCOL or spec.protocol`, 预设里的协议永远被默认值挡住 ——
        LLM_PROVIDER=anthropic 会构造出一个 base_url 指向 api.anthropic.com 的
        **ChatOpenAI**, OpenAI SDK 打 Anthropic Messages API → 每次调用 404/400,
        且没有任何提示指向 protocol。
        """
        fresh(LLM_PROVIDER="anthropic", LLM_API_KEY="k", LLM_PROTOCOL="")
        cfg = llm_mod.resolve_llm_config()
        assert cfg.protocol == "anthropic", (
            f"anthropic 预设应解析为 anthropic 协议, 实际 {cfg.protocol}"
        )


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
        body = llm_mod._thinking_extra_body("minimax")
        assert body == {"thinking": {"type": "disabled"}}
        # 绝不返回空 dict —— 那等于让 <think> 污染 content
        assert body

    def test_split_mode_uses_reasoning_split(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_THINKING="split")
        assert llm_mod._thinking_extra_body("minimax") == {"reasoning_split": True}

    def test_built_client_carries_extra_body(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="k", LLM_THINKING="off")
        llm_obj = llm_mod.get_llm()
        assert llm_obj.extra_body == {"thinking": {"type": "disabled"}}

    def test_extra_body_is_minimax_only(self, fresh):
        """
        ⚠️ 私有参数必须**按 provider 分支**, 这是"换厂商只改配置"的底线。

        `thinking` / `reasoning_split` 是 MiniMax 私有字段, 塞进任何其他
        OpenAI 兼容端点都会被拒:
            OpenAI 直接回 `Unrecognized request argument supplied: thinking`
        也就是把 LLM_PROVIDER 切到 openai 后, 全部调用 400 —— 而配置本身
        看起来完全正确, 排障会被带偏到"key / 网络 / 模型名"上。
        """
        for provider in ("openai", "deepseek", "anthropic"):
            fresh(LLM_PROVIDER=provider, LLM_API_KEY="k")
            assert llm_mod._thinking_extra_body(provider) == {}, (
                f"{provider} 不该收到 MiniMax 私有参数 thinking/reasoning_split"
            )

    def test_non_minimax_client_has_no_extra_body(self, fresh):
        """端到端确认: 非 minimax 构造出的 ChatOpenAI 不带私有字段"""
        fresh(LLM_PROVIDER="openai", LLM_API_KEY="k", LLM_BASE_URL="", LLM_MODEL="")
        llm_obj = llm_mod.get_llm()
        assert not llm_obj.extra_body, (
            f"openai provider 的请求体不应含私有参数: {llm_obj.extra_body}"
        )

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


class TestNoHardcodedJsonSchemaMethod:
    """⭐ 2026-12-06 (切片 1 台账 F): 补一条**真实缺口**的守卫。

    背景: 原来的 `TestIntentEntityUseCentralMethod` 守的是
      「app/agents/intent.py 与 app/agents/entity.py 两处 with_structured_output
        必须走集中配置 structured_output_kwargs(), 不能硬编码 method」。
    那两个模块随旧编排一起删了 ⇒ 守卫**失去了落点**(R1 删)。
    但它守的**纪律本身还活着**:
      · langchain-openai 1.x 的 with_structured_output 默认 method="json_schema";
      · 实测 json_schema 与 json_mode 在 MiniMax / OpenAI 兼容端点上均失败,
        只有 function_calling(走 tool_calls) 通(见 TestMiniMaxStructuredOutput 坑 2);
      · 失败信息具有迷惑性(ValueError: expected value at line 1 column 1),
        看不出是协议不支持 ⇒ 谁新写一个调用点而忘了传集中配置, 会踩同一个坑,
        而且**没有任何测试会红**。
    ⇒ 把纪律从「那两个文件」提升到「app/ 下的每一个调用点」(R2 改写, 加强)。

    判据(两条, 都用 AST 判定**真实调用点**, 不搜子串):
      ① 不得把 method 硬编码成 "json_schema";
      ② 必须从集中配置 structured_output_kwargs() 取 method。
    """

    @staticmethod
    def _calls_in_tree(tree) -> list:
        """挑出树里所有 ``<任意>.with_structured_output(...)`` 调用节点。

        ⚠️ 用 AST 而不是搜子串: 文档字符串/注释里提到 with_structured_output
        不算调用点(app/ 下就有好几处这样的说明文字)。
        """
        return [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "with_structured_output"
        ]

    @classmethod
    def _calls_in_app(cls) -> list[tuple[str, object]]:
        """扫出 app/ 下所有 with_structured_output(...) 调用点 → [(相对路径, 节点)]。"""
        from pathlib import Path

        app_dir = Path(llm_mod.__file__).resolve().parents[1]
        found: list[tuple[str, object]] = []
        for p in sorted(app_dir.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            tree = ast.parse(p.read_text(encoding="utf-8-sig"))
            for node in cls._calls_in_tree(tree):
                found.append((p.relative_to(app_dir).as_posix(), node))
        return found

    def test_detector_recognizes_a_call_node(self):
        """⭐ 自证: 探测器本身能认出调用点。

        没有这一条, 下面两条守卫就可能因为「探测器写坏了」而**恒绿** ——
        空转的守卫比没有守卫更危险(它会让人以为这条纪律有人守)。
        """
        tree = ast.parse('llm.with_structured_output(schema, method="json_schema")')
        assert len(self._calls_in_tree(tree)) == 1, "守卫自己的探测器失效了"

        # 文档字符串里的同名文字**不算**调用点
        tree2 = ast.parse('"""with_structured_output 的说明文字"""')
        assert self._calls_in_tree(tree2) == [], "探测器把文档字符串当成了调用点"

    def test_no_call_site_hardcodes_json_schema(self):
        offenders: list[str] = []
        for rel, node in self._calls_in_app():
            for kw in node.keywords:
                if (
                    kw.arg == "method"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value == "json_schema"
                ):
                    offenders.append(rel)
        assert not offenders, (
            '这些调用点把 method="json_schema" 写死了 —— MiniMax / OpenAI 兼容端点'
            f"在 json_schema 模式下直接失败, 且报错具有迷惑性: {offenders}"
        )

    def test_every_call_site_uses_the_central_kwargs(self):
        offenders: list[str] = []
        for rel, node in self._calls_in_app():
            has_central = any(
                kw.arg is None
                and isinstance(kw.value, ast.Call)
                and isinstance(kw.value.func, ast.Name)
                and kw.value.func.id == "structured_output_kwargs"
                for kw in node.keywords
            )
            if not has_central:
                offenders.append(rel)
        assert not offenders, (
            "这些 with_structured_output 调用点没有用集中配置 structured_output_kwargs() "
            f"⇒ method 会退回 langchain 的默认值 json_schema: {offenders}"
        )


class TestUnknownProvider:
    def test_unknown_provider_does_not_crash_resolve(self, fresh):
        """未登记的 provider 不该让应用起不来"""
        fresh(LLM_PROVIDER="not-a-provider", LLM_PROTOCOL="openai", LLM_API_KEY="k")
        cfg = llm_mod.resolve_llm_config()
        assert cfg.has_key is True

    def test_registered_providers_all_have_usable_defaults(self, fresh):
        """
        ⚠️ 每个**已登记**的 provider 都必须能直接构造出客户端。
        曾把 openai / anthropic 预设的 model 留成 None, 于是
        `LLM_PROVIDER=openai + LLM_API_KEY=sk-x` 会在 ChatOpenAI 构造时抛
        裸 pydantic ValidationError("model Input should be a valid string"),
        而不是本模块自己设计的可操作报错 —— 排障会被带偏到 pydantic。
        """
        fresh(LLM_BASE_URL="", LLM_MODEL="")
        for name in llm_mod.list_providers():
            fresh(LLM_PROVIDER=name, LLM_API_KEY="k")
            cfg = llm_mod.resolve_llm_config()
            assert cfg.model, f"provider {name} 未解析出 model"
            assert cfg.protocol in ("openai", "anthropic"), (
                f"provider {name} 的协议非法: {cfg.protocol}"
            )

    def test_describe_masks_key(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="sk-supersecret-value")
        text = llm_mod.describe_llm()
        assert "sk-supersecret-value" not in text, "自检输出绝不能泄露 key"


class TestNoCrossVendorKeyReuse:
    """
    ⭐ 绝不跨厂商静默回落。

    老 .env 只配了 DEEPSEEK_API_KEY 的部署, 升级后 LLM_PROVIDER 的类默认值是
    "minimax"。若悄悄拿 DeepSeek key 去打 MiniMax, 用户拿到的是 401,
    排障方向会被带偏到"key 失效 / 网络 / 模型名", 而真实原因只是
    "该换厂商配置了"。明确报错 >> 误导性的 401。
    """

    #: 假 key, 运行期拼装: 它只是断言用的标识串, 不是凭据, 形状上也不该像
    FAKE_DEEPSEEK_KEY = "sk-" + "deepseek-only"

    def test_minimax_never_borrows_deepseek_key(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="", LLM_BASE_URL="", LLM_MODEL="")
        fresh(DEEPSEEK_API_KEY=self.FAKE_DEEPSEEK_KEY)
        cfg = llm_mod.resolve_llm_config()
        assert cfg.api_key != self.FAKE_DEEPSEEK_KEY, "minimax 绝不能借用 DEEPSEEK_API_KEY"
        assert not cfg.has_key, "无 key 时应明确为空, 由 get_llm() 抛可操作报错"

    def test_get_llm_fails_loudly_without_key(self, fresh):
        fresh(LLM_PROVIDER="minimax", LLM_API_KEY="", LLM_BASE_URL="", LLM_MODEL="")
        fresh(DEEPSEEK_API_KEY=self.FAKE_DEEPSEEK_KEY)
        with pytest.raises(RuntimeError) as exc:
            llm_mod.get_llm()
        msg = str(exc.value)
        assert "api_key" in msg, "报错必须点名缺的是什么"
        assert "minimax" in msg, "报错必须指明当前 provider, 便于判断要补哪几行"
        assert "DEEPSEEK_API_KEY" in msg, "应说明不会拿 DeepSeek 的 key 去打别的厂商"

    def test_deepseek_provider_still_reads_its_own_key(self, fresh):
        """显式指定 deepseek 时当然要读 DEEPSEEK_API_KEY —— 那是它自己的 key"""
        fresh(LLM_PROVIDER="deepseek", LLM_API_KEY="", LLM_BASE_URL="", LLM_MODEL="")
        fresh(DEEPSEEK_API_KEY=self.FAKE_DEEPSEEK_KEY)
        cfg = llm_mod.resolve_llm_config()
        assert cfg.api_key == self.FAKE_DEEPSEEK_KEY
        assert cfg.provider == "deepseek"


class TestDocstringMatchesBehavior:
    """
    ⚠️ 模块 docstring 曾声称"通用配置为空时自动回落到 DEEPSEEK_*,
    老 .env 不会突然断线" —— 而代码里那段逻辑**不可达**(raw_provider 为空时
    provider_name 已被赋成 "deepseek", 上面就把 key 取到了), 实际运行是硬失败。

    文档比代码更乐观, 危害很大: 运维据此判断"升级安全"而没去改 .env,
    上线后才发现服务起不来。所以这里把 docstring 与行为绑在一起断言。
    """

    def test_docstring_does_not_promise_automatic_migration(self):
        doc = llm_mod.__doc__ or ""
        assert "不会因为升级而突然断线" not in doc, "docstring 不得承诺代码做不到的自动兼容"
        # 文档可以**解释**这段逻辑被删掉了(那是给人看的历史说明),
        # 但不能把它写成当前的运行时行为。区分方式: 承诺性措辞 vs 说明性措辞。
        for line in doc.splitlines():
            if "自动回落" in line:
                assert "曾" in line or "已删除" in line, (
                    f"不得把自动回落描述成当前行为: {line.strip()}"
                )

    def test_no_dead_fallback_branch_in_source(self):
        import inspect

        src = inspect.getsource(llm_mod.resolve_llm_config)
        assert "using_fallback" not in src, "不可达的兜底分支应删除 —— 它让人误以为老配置能自动迁移"
        assert "raw_provider" not in src, "同理由, 仅为那条死分支服务的变量也该删"


class TestReasoningEffort:
    """LLM_REASONING_EFFORT —— OpenAI 兼容端点的推理强度开关（标准字段）。

    ⚠️ 实测（2026-12-28，qwen3.5 兼容代理）：不显式传 reasoning_effort="none" 时
       流式正文 content 为空（只吐思考内容）⇒ 这个开关是"能不能用"的前提。
    留空必须**不传**该字段（走端点默认），不能把空串当值发给端点。
    """

    def test_default_is_not_sent(self, fresh):
        fresh(
            LLM_PROVIDER="openai",
            LLM_API_KEY="k",
            LLM_BASE_URL="",
            LLM_MODEL="",
            LLM_REASONING_EFFORT="",
        )
        assert llm_mod.get_llm().reasoning_effort is None

    def test_configured_value_is_passed(self, fresh):
        fresh(
            LLM_PROVIDER="openai",
            LLM_API_KEY="k",
            LLM_BASE_URL="",
            LLM_MODEL="",
            LLM_REASONING_EFFORT="none",
        )
        assert llm_mod.get_llm().reasoning_effort == "none"

    def test_blank_is_treated_as_unset(self, fresh):
        fresh(
            LLM_PROVIDER="openai",
            LLM_API_KEY="k",
            LLM_BASE_URL="",
            LLM_MODEL="",
            LLM_REASONING_EFFORT="   ",
        )
        assert llm_mod.get_llm().reasoning_effort is None
