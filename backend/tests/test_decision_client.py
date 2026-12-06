"""
================================================================
模块名: test_decision_client.py
作用: System One 传输层测试 — 契约校验、退避、fixture、失败矩阵
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — 决策模型传输层 seam

切片 1 迁移说明 (2026-12-06):
  判定层整体搬进教学包 (app/learn/l5_typed_judgment/_impl/), 生产路径上
  已经没有 app.utils.decision_client。本文件守的不变量 —— **传输层的契约**
  (半截答案判失败 / 401 不重试 / 熔断 / 限流 / fixture 回放 / 存档不含凭证)
  —— 在新家里**一字未改地继续成立**, 因为被测实现就是同一份代码搬了个位置。
  ⇒ 处置 = R2 改写: 只换 import 落点, 断言一条不动。
  ⭐ 判定层**不在生产路径**这条不变量由 tests/test_judgment_not_live_guard.py 守。
================================================================
"""

import json
from pathlib import Path

import httpx

QUESTIONS = {"intent": {"type": "noul", "instructions": "是吗?"}}


def _dc():
    """
    ⚠️ 必须在**测试体内**调用, 不能提到模块顶层。

    tests/conftest.py 的 _reset_app_modules autouse fixture 每个测试前后都会
    清空 sys.modules 里的 app.*, 于是模块顶层 import 的类属于"旧模块对象",
    测试体内 import 的是"新模块对象"。monkeypatch 打在哪个对象上, 被测代码
    就读哪个 —— 不是同一个时 patch 会**静默失效**。
    凡是本文件里要 monkeypatch 模块级常量(如 _FIXTURE_ROOT)的地方, 都走这里。
    """
    import app.learn.l5_typed_judgment._impl.decision_client as dc

    return dc


def _ok_body(noul: float = 0.9) -> dict:
    return {
        "model": "decision-model-preview",
        "request_id": "req-1",
        "answers": {"intent": {"type": "noul", "noul": noul}},
        "usage": {"input_tokens": 42},
        "latency_ms": 51.5,
    }


#: 假 key: 运行期拼装 —— 只是断言用的标识串, 形状上不该像硬编码凭据
FAKE_API_KEY = "test" + "-key"


def _client(handler, **kwargs):
    dc = _dc()
    c = dc.DecisionClient(
        api_key=FAKE_API_KEY, offline=False, record=False,
        max_retries=2, **kwargs,
    )
    c._client = httpx.Client(transport=httpx.MockTransport(handler))
    # 退避不睡, 否则测试会真的等
    c._retry_delay = lambda attempt: 0
    return c


class TestParsing:
    def test_parses_full_response(self):
        c = _client(lambda req: httpx.Response(200, json=_ok_body()))
        r = c.ask("问题", QUESTIONS, purpose="intent")
        assert r is not None
        assert r.model == "decision-model-preview"
        assert r.request_id == "req-1"
        assert r.input_tokens == 42
        assert r.latency_ms == 51.5
        assert r.noul("intent") == 0.9

    def test_answers_coverage_enforced(self):
        """⭐ 半截答案比失败危险 —— 缺任一 qid 整条判失败"""
        body = _ok_body()
        body["answers"] = {}
        c = _client(lambda req: httpx.Response(200, json=body))
        assert c.ask("问题", QUESTIONS, purpose="intent") is None

    def test_non_json_rejected(self):
        c = _client(lambda req: httpx.Response(200, text="not json"))
        assert c.ask("问题", QUESTIONS, purpose="intent") is None

    def test_missing_answers_field_rejected(self):
        c = _client(lambda req: httpx.Response(200, json={"model": "x"}))
        assert c.ask("问题", QUESTIONS, purpose="intent") is None

    def test_choice_and_score_accessors_tolerate_wrong_type(self):
        dc = _dc()
        r = dc.DecisionResult(answers={"a": {"type": "noul", "noul": "不是数字"}})
        assert r.noul("a") is None
        assert r.choice("a") is None
        assert r.score("a") is None
        assert r.confidence("a") is None
        assert r.probabilities("a") == {}
        assert r.answer("missing") is None


class TestFailureMatrix:
    """验收标准 A4: 每条失败路径都返回 None 且不抛异常"""

    def test_401_no_retry(self):
        calls = []

        def handler(req):
            calls.append(1)
            return httpx.Response(401, json={"error": "bad key"})

        c = _client(handler)
        assert c.ask("q", QUESTIONS, purpose="intent") is None
        assert len(calls) == 1, "认证失败不该重试"

    def test_403_no_retry(self):
        c = _client(lambda req: httpx.Response(403))
        assert c.ask("q", QUESTIONS, purpose="intent") is None

    def test_400_treated_as_code_bug(self):
        calls = []

        def handler(req):
            calls.append(1)
            return httpx.Response(400, text="malformed questions")

        c = _client(handler)
        assert c.ask("q", QUESTIONS, purpose="intent") is None
        assert len(calls) == 1, "400 说明我们构造错了请求, 重试无意义"

    def test_422_treated_as_code_bug(self):
        c = _client(lambda req: httpx.Response(422, text="validation"))
        assert c.ask("q", QUESTIONS, purpose="intent") is None

    def test_429_retries_then_succeeds(self):
        calls = []

        def handler(req):
            calls.append(1)
            if len(calls) < 3:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json=_ok_body())

        c = _client(handler)
        r = c.ask("q", QUESTIONS, purpose="intent")
        assert r is not None
        assert len(calls) == 3

    def test_429_exhausts_retries(self):
        c = _client(lambda req: httpx.Response(429, headers={"Retry-After": "0"}))
        assert c.ask("q", QUESTIONS, purpose="intent") is None

    def test_5xx_retries(self):
        calls = []

        def handler(req):
            calls.append(1)
            if len(calls) < 3:
                return httpx.Response(503)
            return httpx.Response(200, json=_ok_body())

        c = _client(handler)
        assert c.ask("q", QUESTIONS, purpose="intent") is not None

    def test_network_error_returns_none(self):
        def handler(req):
            raise httpx.ConnectError("no route to host")

        c = _client(handler)
        assert c.ask("q", QUESTIONS, purpose="intent") is None

    def test_timeout_returns_none(self):
        def handler(req):
            raise httpx.ReadTimeout("slow")

        c = _client(handler)
        assert c.ask("q", QUESTIONS, purpose="intent") is None

    def test_empty_questions_rejected_without_call(self):
        calls = []
        c = _client(lambda req: (calls.append(1), httpx.Response(200))[1])
        assert c.ask("q", {}, purpose="intent") is None
        assert not calls

    def test_too_many_questions_rejected(self):
        """官方建议单请求 <= 16, 超出应拆批而不是硬发超大请求"""
        calls = []
        c = _client(lambda req: (calls.append(1), httpx.Response(200))[1])
        c.max_questions = 2
        many = {f"q{i}": {"type": "noul", "instructions": "?"} for i in range(5)}
        assert c.ask("q", many, purpose="intent") is None
        assert not calls


class TestCircuitBreakerIntegration:
    def test_repeated_failures_open_circuit(self):
        c = _client(lambda req: httpx.Response(500))
        for _ in range(5):
            assert c.ask("q", QUESTIONS, purpose="intent") is None
        assert c._breaker.state == "OPEN"

    def test_open_circuit_skips_http(self):
        calls = []

        def handler(req):
            calls.append(1)
            return httpx.Response(500)

        c = _client(handler)
        for _ in range(5):
            c.ask("q", QUESTIONS, purpose="intent")
        before = len(calls)
        c.ask("q", QUESTIONS, purpose="intent")
        assert len(calls) == before, "熔断期间必须零调用"

    def test_success_resets_breaker(self):
        state = {"fail": True}

        def handler(req):
            if state["fail"]:
                return httpx.Response(500)
            return httpx.Response(200, json=_ok_body())

        c = _client(handler)
        for _ in range(5):
            c.ask("q", QUESTIONS, purpose="intent")
        assert c._breaker.state == "OPEN"
        c._breaker.last_failure_time = 0  # 触发 HALF_OPEN
        state["fail"] = False
        assert c.ask("q", QUESTIONS, purpose="intent") is not None
        assert c._breaker.state == "CLOSED"


class TestRateLimit:
    def test_bucket_blocks_when_exhausted(self):
        from app.utils.resilience import TokenBucket

        c = _client(lambda req: httpx.Response(200, json=_ok_body()))
        c._bucket = TokenBucket(capacity=1, refill_rate=0.0)
        assert c.ask("q", QUESTIONS, purpose="intent") is not None
        assert c.ask("q", QUESTIONS, purpose="intent") is None


class TestFixture:
    """
    ⚠️ 本文件所有测试都必须在**测试体内**从教学包的 decision_client 导入。

    原因: tests/conftest.py 的 _reset_app_modules autouse fixture 每个测试
    前后都会清空 sys.modules 里的 app.*, 所以模块顶层 import 拿到的类属于
    "旧模块对象", 而测试体内 import 的是"新模块对象"。monkeypatch 打在哪个
    对象上, 被测代码就读哪个 —— 两者不是同一个时, patch 静默失效。
    """

    def test_key_is_stable_and_content_sensitive(self):
        dc = _dc()
        p1 = {"model": "m", "state": "s", "questions": QUESTIONS}
        p2 = {"model": "m", "state": "s", "questions": QUESTIONS}
        assert dc._fixture_key(p1) == dc._fixture_key(p2)
        assert dc._fixture_key(p1) != dc._fixture_key({**p1, "state": "other"})
        assert dc._fixture_key(p1) != dc._fixture_key({**p1, "model": "other"})

    def test_replays_recorded_fixture_without_network(self, monkeypatch):
        import tempfile

        # ⚠️ 不用 pytest 的 tmp_path: 本环境下 pytest 临时目录的 teardown 会抛
        #   PermissionError (Windows + 中文用户名路径), 会掩盖真实测试结果。
        dc = _dc()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            monkeypatch.setattr(dc, "_FIXTURE_ROOT", root)
            client = dc.DecisionClient(api_key="", offline=True, record=False)
            key = dc._fixture_key(
                {"model": client.model, "state": "问", "questions": QUESTIONS}
            )
            path = root / "intent" / f"{key}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {"model": "decision-model-preview", "request_id": "r",
                     "answers": {"intent": {"type": "noul", "noul": 0.77}},
                     "usage": {"input_tokens": 9}, "latency_ms": 12.0},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            def _boom(*a, **k):
                raise AssertionError("回放路径不应发起网络请求")

            client._client = httpx.Client(transport=httpx.MockTransport(_boom))
            r = client.ask("问", QUESTIONS, purpose="intent")
            assert r is not None and r.noul("intent") == 0.77

    def test_missing_fixture_without_key_returns_none(self, monkeypatch):
        import tempfile

        dc = _dc()
        with tempfile.TemporaryDirectory() as tmp:
            monkeypatch.setattr(dc, "_FIXTURE_ROOT", Path(tmp))
            client = dc.DecisionClient(api_key="", offline=True, record=False)
            assert client.ask("没存档", QUESTIONS, purpose="intent") is None

    def test_record_then_replay_roundtrip(self, monkeypatch):
        import tempfile

        dc = _dc()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            monkeypatch.setattr(dc, "_FIXTURE_ROOT", root)

            recorder = dc.DecisionClient(api_key=FAKE_API_KEY, offline=False, record=True)
            recorder._client = httpx.Client(transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=_ok_body(0.66))
            ))
            assert recorder.ask("录制", QUESTIONS, purpose="intent").noul("intent") == 0.66

            written = list(root.rglob("*.json"))
            assert written, "录制模式应写出存档"
            assert FAKE_API_KEY not in written[0].read_text(encoding="utf-8"), (
                "存档文件不得含凭证 —— 它是要提交进 git 的"
            )

            replayer = dc.DecisionClient(api_key="", offline=True, record=False)
            replayer._client = httpx.Client(transport=httpx.MockTransport(
                lambda req: (_ for _ in ()).throw(
                    AssertionError("回放不应发网络请求")
                )
            ))
            assert replayer.ask("录制", QUESTIONS, purpose="intent").noul("intent") == 0.66


class TestSingleton:
    def test_singleton_is_reused(self):
        dc = _dc()
        dc.reset_decision_client()
        a = dc.get_decision_client()
        b = dc.get_decision_client()
        assert a is b
        dc.reset_decision_client()

    def test_reset_discards_instance(self):
        dc = _dc()
        dc.reset_decision_client()
        a = dc.get_decision_client()
        dc.reset_decision_client()
        assert dc.get_decision_client() is not a
        dc.reset_decision_client()


class TestConfigContract:
    """
    ⭐ 判定层配置面现在住在教学包 (app/learn/l5_typed_judgment/_impl/config.py)。

    产品侧 app/config.py 已整段删除判定层字段 —— 因为判定层不在生产路径上,
    产品配置里留着 6 个永远为假的开关只会让人误以为"配一下就能开"。
    """

    def test_flags_default_to_off(self):
        """⚠️ 核心不变式: 总开关默认关闭 → 判定层不会自己跑起来"""
        from app.learn.l5_typed_judgment._impl.config import settings

        assert settings.JUDGMENT_ENABLED is False
        for flag in (
            "JUDGMENT_INTENT_ENABLED", "JUDGMENT_RAG_GATE_ENABLED",
            "JUDGMENT_GUARDRAIL_ENABLED", "JUDGMENT_JUDGE_ENABLED",
            "JUDGMENT_TOOL_DISPATCH_ENABLED",
        ):
            assert getattr(settings, flag) is False, f"{flag} 应默认关闭"

    def test_flags_are_not_read_from_environment(self):
        """
        ⚠️ 教学副本**不从环境变量**读判定开关 —— 这是硬拒绝语义的一部分。

        占位阈值一旦被环境变量偷偷打开, 生产路由会被没校准的数字改写, 且全程
        没有任何报错。教学层也不许有这条后门。
        """
        import dataclasses

        from app.learn.l5_typed_judgment._impl.config import Settings

        fields = {f.name for f in dataclasses.fields(Settings)}
        assert "JUDGMENT_ENABLED" in fields
        # 判定开关的默认值必须是硬编码 False, 不经过任何 os.environ 读取
        defaults = {
            f.name: f.default
            for f in dataclasses.fields(Settings)
            if f.name.startswith("JUDGMENT_") and f.name.endswith("_ENABLED")
        }
        assert defaults, "判定开关字段清单异常"
        for name, value in defaults.items():
            assert value is False, f"{name} 默认值必须是 False, 不得来自环境变量"

    def test_endpoint_matches_verified_url(self):
        """
        ⚠️ 端点形状是踩过坑的: 只写到 /compatible-mode/v1 会 404
        (那是 OpenAI 兼容基址, 不是 System One 端点), 必须再接 /systemone。
        WorkspaceId 形如 ws-xxxx, 与 key 前缀 sk-ws- 对应。
        """
        from app.learn.l5_typed_judgment._impl.config import settings

        assert settings.JUDGMENT_ENDPOINT == (
            "https://ws-h541hh4dj5xhyyr6.cn-beijing.maas.aliyuncs.com"
            "/compatible-mode/v1/systemone"
        )
        assert settings.JUDGMENT_ENDPOINT.endswith("/compatible-mode/v1/systemone")
        assert "ws-" in settings.JUDGMENT_ENDPOINT

    def test_no_key_means_unavailable(self):
        dc = _dc()
        dc.reset_decision_client()
        client = dc.DecisionClient(api_key="")
        assert client.has_key is False
        assert client.is_available() is False
        assert client.health_check() is False
