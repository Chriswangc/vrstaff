"""
================================================================
测试: B-2 LLM usage 开关守卫 — LLM_INCLUDE_USAGE 不再是死配置
================================================================
背景 (2026-10-22 审计):
  config.LLM_INCLUDE_USAGE 定义了、注释也写了"端点不支持时自动回退",
  但**全仓无人读它** —— 端点从不被要求回 usage → 流式下 usage 恒缺 →
  成本面板的"精确档"永远是空的, 只剩估算档。
  而"默认不请求 usage"也不是好答案: 端点其实多数支持, 白白丢掉精确口径。

不变量:
  1. get_llm() 必须真的把开关接到客户端 (stream_usage → stream_options)
  2. 实例缓存键必须含 usage 维度 (降级后不能拿回"会 400"的实例)
  3. 端点拒绝 usage → 去掉 usage 重试一次 → **成功才**永久降级
  4. 去掉 usage 也失败 → 抛**原始**错误 (不许把真实故障伪装成"端点不支持")
  5. 只有 400 类错误才触发重试 (401/403/429 不重试 —— 那是别的毛病)
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class _FakeHttpError(Exception):
    """带 status_code 的假 HTTP 错误 (模拟 openai 的 BadRequestError)。"""

    def __init__(self, status_code: int, message: str = "invalid request"):
        super().__init__(message)
        self.status_code = status_code


@pytest.fixture(autouse=True)
def _reset_llm_state(monkeypatch):
    """复位 LLM 模块的进程级状态。

    ⚠️ _USAGE_UNSUPPORTED / _LLM_INSTANCE_CACHE / 熔断器 都是**模块级**的,
    不复位就会跨测试串味 (上一条测试降级了, 下一条测试就以为已经降级),
    那种失败会伪装成"功能不稳定"。
    """
    from app.utils import llm as llm_mod

    monkeypatch.setattr(llm_mod, "_USAGE_UNSUPPORTED", False, raising=False)
    llm_mod._LLM_INSTANCE_CACHE.clear()
    # 限流桶置空: 测试不该被 RPM 限制拦下 (否则用例数一多就随机失败)
    monkeypatch.setattr(llm_mod, "_get_llm_bucket", lambda: None, raising=False)
    # 熔断器复位: 上一条测试的失败计数不该让下一条直接抛 LLMCircuitOpen
    llm_mod._get_llm_breaker().record_success()
    yield
    llm_mod._LLM_INSTANCE_CACHE.clear()


def _with_key(monkeypatch, model: str = "fixture-usage-model"):
    from app.utils import llm as llm_mod

    monkeypatch.setattr(llm_mod.settings, "LLM_PROVIDER", "minimax", raising=False)
    monkeypatch.setattr(llm_mod.settings, "LLM_API_KEY", "sk-fixture-usage", raising=False)
    monkeypatch.setattr(llm_mod.settings, "LLM_BASE_URL", "https://fixture.invalid/v1", raising=False)
    monkeypatch.setattr(llm_mod.settings, "LLM_MODEL", model, raising=False)


# ============================================================
# 不变量 1: 开关真的接到了客户端
# ============================================================

def test_include_usage_setting_is_not_dead(monkeypatch):
    """LLM_INCLUDE_USAGE 必须真的被读到 (此前是死配置)。"""
    from app.utils import llm as llm_mod

    monkeypatch.setattr(llm_mod.settings, "LLM_INCLUDE_USAGE", True, raising=False)
    assert llm_mod._usage_request_enabled() is True

    monkeypatch.setattr(llm_mod.settings, "LLM_INCLUDE_USAGE", False, raising=False)
    assert llm_mod._usage_request_enabled() is False


def test_get_llm_wires_stream_usage(monkeypatch):
    """⭐ get_llm() 必须把开关接到 ChatOpenAI 的 stream_usage 上。"""
    from app.utils import llm as llm_mod

    _with_key(monkeypatch)
    monkeypatch.setattr(llm_mod.settings, "LLM_INCLUDE_USAGE", True, raising=False)
    llm = llm_mod.get_llm()
    assert getattr(llm, "stream_usage", None) is True, (
        "客户端没有带 usage 请求 → 端点永远不会回精确 token, "
        "成本面板的精确档恒空 (这正是 LLM_INCLUDE_USAGE 死配置的后果)"
    )


def test_get_llm_respects_disabled_setting(monkeypatch):
    from app.utils import llm as llm_mod

    _with_key(monkeypatch)
    monkeypatch.setattr(llm_mod.settings, "LLM_INCLUDE_USAGE", False, raising=False)
    llm = llm_mod.get_llm()
    assert not getattr(llm, "stream_usage", False), (
        "开关关了却还在请求 usage —— 配置不起作用"
    )


# ============================================================
# 不变量 2: 缓存键含 usage 维度
# ============================================================

def test_cache_key_includes_usage_dimension():
    """降级后的实例与原实例必须分开缓存。

    否则降级之后 get_llm() 还会拿回那个"会 400"的实例 → 每次调用都翻车。
    """
    from app.utils.llm import _llm_cache_key, resolve_llm_config

    cfg = resolve_llm_config()
    assert _llm_cache_key(cfg, True) != _llm_cache_key(cfg, False), (
        "缓存键没有 usage 维度 —— 降级后仍会命中带 usage 的旧实例"
    )


# ============================================================
# 不变量 5: 只有 400 类才值得重试
# ============================================================

@pytest.mark.parametrize("status", [400, 404, 413, 415, 422])
def test_bad_request_classifier_accepts_400_class(status):
    from app.utils.llm import _is_bad_request_error

    assert _is_bad_request_error(_FakeHttpError(status)) is True


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_bad_request_classifier_rejects_other_status(status):
    """401/403 是密钥问题, 429 是限流 —— 都不是 usage 的锅, 重试只是白花请求。"""
    from app.utils.llm import _is_bad_request_error

    assert _is_bad_request_error(_FakeHttpError(status)) is False


def test_bad_request_classifier_is_conservative_without_status():
    """取不到状态码时**保守**: 只认明确的 400 形状, 不猜。"""
    from app.utils.llm import _is_bad_request_error

    assert _is_bad_request_error(Exception("400 invalid parameter")) is True
    assert _is_bad_request_error(Exception("connection reset")) is False
    assert _is_bad_request_error(Exception("400")) is False  # 只有数字没有形状 → 不认


# ============================================================
# 不变量 3/4: 自验证式降级
# ============================================================

def _patched_llm(monkeypatch, calls: list, *, fail_status: int = 400,
                 fail_when_usage: bool = True, fail_always: bool = False):
    """造一个真 ChatOpenAI (只把 invoke 换掉) 并记录调用。

    ⚠️ 用真 ChatOpenAI 而不是纯假对象: 降级走的是 llm.model_copy(...),
    替身必须与生产的 pydantic 语义一致 —— 替身比生产宽容 = 假绿。
    """
    from langchain_openai import ChatOpenAI

    llm = ChatOpenAI(
        model="fixture-usage-model",
        api_key="sk-fixture-usage",
        base_url="https://fixture.invalid/v1",
        streaming=True,
        stream_usage=True,
    )

    def fake_invoke(self, messages, **kwargs):
        calls.append(bool(self.stream_usage))
        if fail_always or (fail_when_usage and self.stream_usage):
            raise _FakeHttpError(fail_status)
        return "RESPONSE_OK"

    monkeypatch.setattr(ChatOpenAI, "invoke", fake_invoke, raising=True)
    return llm


def test_chat_invoke_downgrades_after_usage_rejected(monkeypatch):
    """⭐ 带 usage 失败、去掉 usage 成功 → 才认定端点不支持 usage 并永久降级。"""
    from app.utils import llm as llm_mod

    calls: list = []
    llm = _patched_llm(monkeypatch, calls)

    response = llm_mod.chat_invoke(llm, "hello", node="guard")

    assert response == "RESPONSE_OK"
    assert calls == [True, False], f"调用序列不对 (应先带 usage 再去掉): {calls!r}"
    assert llm_mod._USAGE_UNSUPPORTED is True, (
        "自验证通过后没有永久降级 → 之后每次调用都要多翻一次车"
    )


def test_chat_invoke_raises_original_error_when_fallback_also_fails(monkeypatch):
    """⭐ 去掉 usage 也失败 → 抛**原始**错误, 不得伪装成"端点不支持 usage"。"""
    from app.utils import llm as llm_mod

    calls: list = []
    llm = _patched_llm(monkeypatch, calls, fail_always=True)

    with pytest.raises(_FakeHttpError) as excinfo:
        llm_mod.chat_invoke(llm, "hello", node="guard")

    assert excinfo.value.status_code == 400
    assert llm_mod._USAGE_UNSUPPORTED is False, (
        "两次都失败还永久降级 → 之后所有请求都不带 usage, "
        "而真实故障(不是 usage)被永久掩盖了"
    )


def test_chat_invoke_does_not_retry_on_auth_error(monkeypatch):
    """401 不重试: 那是密钥问题, 重试只会白花一次请求并掩盖真因。"""
    from app.utils import llm as llm_mod

    calls: list = []
    llm = _patched_llm(monkeypatch, calls, fail_status=401)

    with pytest.raises(_FakeHttpError):
        llm_mod.chat_invoke(llm, "hello", node="guard")

    assert calls == [True], f"401 不该触发重试: {calls!r}"
    assert llm_mod._USAGE_UNSUPPORTED is False


def test_after_downgrade_next_call_does_not_request_usage(monkeypatch):
    """降级后, 后续调用必须直接用不带 usage 的副本 (不重复翻车)。"""
    from app.utils import llm as llm_mod

    calls: list = []
    llm = _patched_llm(monkeypatch, calls)

    llm_mod.chat_invoke(llm, "first", node="guard")
    calls.clear()
    llm_mod.chat_invoke(llm, "second", node="guard")

    assert calls == [False], f"降级后不该再请求 usage: {calls!r}"


def test_downgraded_call_still_records_span(trace_db, monkeypatch):
    """⭐ 降级路径也必须落 llm span。

    为什么: "端点拒绝 usage"的那一次调用恰恰是**最需要被看见**的一次
    (它标记着本进程已永久切到估算口径)。它不落 span → 成本面板上这条
    调用**整条消失** → 降级发生过这件事没人知道。

    ⭐ 切片 5.5：trace 账本在 PostgreSQL ⇒ 隔离靠 `trace_db` 夹具
    (清空 agent_traces), 读写走 dbx 适配层, 不再是"每个用例一个 .db"。
    """
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.storage import dbx
    from app.utils import llm as llm_mod

    calls: list = []
    llm = _patched_llm(monkeypatch, calls)

    token = set_trace_context("run_usage_span", thread_id="guard")
    try:
        llm_mod.chat_invoke(llm, "hello", node="guard")
    finally:
        reset_trace_context(token)

    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT kind, status FROM agent_traces WHERE kind='llm'"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1, (
        f"降级路径没有落 llm span(实际 {len(rows)} 行) —— "
        "被降级的那次调用在成本面板上会整条消失"
    )
