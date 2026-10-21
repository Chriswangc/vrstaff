"""
================================================================
测试: token 口径守卫 (token_source)
对应: app/observability/tracer.py + app/utils/llm.py::_record_llm_span
================================================================

⭐ 守的是"大盘显示的 token 是假的"这条真缺陷 (2026-10-21):

    `stream_options/include_usage` 全仓零命中 → 上游从不回 usage →
    落库的 tokens_in/tokens_out 恒为 0 → 大盘上"token 消耗"永远是 0,
    而接口正常返回 200, 界面正常显示一个 0。**每一层自检都是绿的。**

修法不是"让上游回精确值"(那要改请求参数, 端点不支持就是 400),
而是**把口径标出来**:
    usage    = 端点给了精确值
    estimate = 按字符数粗估, 必须带标签
    unknown  = 拿不到任何输出(调用前就失败)

⚠️ 核心不变量: **拿不到就写估算值 + 标签, 绝不写 0 冒充精确值**。
0 表示"这次调用没花 token", 而实际花了几百 —— 那是失真, 不是精度。
"""

import sqlite3

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class _FakeChatModel(BaseChatModel):
    """可控 usage 的假模型。"""

    model_config = {"arbitrary_types_allowed": True}

    content: str = "这是一段用于估算 token 的中文回答内容"

    @property
    def _llm_type(self) -> str:
        return "guard-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=self.content))]
        )


class _UsageChatModel(_FakeChatModel):
    """带精确 usage 的假模型 (模拟端点回了 usage)。"""

    @property
    def _llm_type(self) -> str:
        return "guard-fake-usage"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        msg = AIMessage(
            content=self.content,
            usage_metadata={
                "input_tokens": 120,
                "output_tokens": 45,
                "total_tokens": 165,
            },
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])


class _BoomChatModel(_FakeChatModel):
    """调用即失败的假模型。"""

    @property
    def _llm_type(self) -> str:
        return "guard-fake-boom"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise RuntimeError("上游炸了")


@pytest.fixture
def trace_db(tmp_path):
    p = tmp_path / "token_source.db"
    yield str(p)


def _llm_rows(db_path: str) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT token_source, tokens_in, tokens_out, status"
                " FROM agent_traces WHERE kind='llm'"
            ).fetchall()
        ]
    finally:
        conn.close()


def _invoke(llm, db_path, node="guard_node"):
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import chat_invoke

    token = set_trace_context("guard_token_run", thread_id="guard", db_path=db_path)
    try:
        chat_invoke(llm, [HumanMessage(content="hi")], node=node)
    finally:
        reset_trace_context(token)


# ============================================================
# T1: 端点给了 usage → 标 usage, 写精确值
# ============================================================

def test_usage_source_keeps_exact_numbers(trace_db):
    from app.utils.llm import reset_llm_resilience

    reset_llm_resilience()
    _invoke(_UsageChatModel(), trace_db)

    rows = _llm_rows(trace_db)
    assert len(rows) == 1, f"期望 1 行 llm span, 实际 {rows}"
    source, tin, tout, status = rows[0]
    assert source == "usage"
    assert tin == 120 and tout == 45
    assert status == "ok"


# ============================================================
# T2: ⭐ 拿不到 usage → 标 estimate, 且**值必须大于 0**
# ============================================================

def test_missing_usage_falls_back_to_estimate_not_zero(trace_db):
    """⭐ 这条是本文件的核心。

    端点不回 usage 时, token 必须是一个**带标签的估算值**,
    而不是 0 —— 0 会让"没花钱"与"花了钱但没记下来"在数据上完全一样。
    """
    from app.utils.llm import reset_llm_resilience

    reset_llm_resilience()
    _invoke(_FakeChatModel(), trace_db)

    rows = _llm_rows(trace_db)
    assert len(rows) == 1, f"期望 1 行 llm span, 实际 {rows}"
    source, tin, tout, status = rows[0]
    assert source == "estimate", f"应标 estimate 而不是 {source!r}"
    assert status == "ok"
    # ⚠️ 估算值必须 > 0: 写 0 就是在冒充"这次调用没花 token"
    assert (tin or 0) > 0, f"tokens_in 估成了 {tin}, 必须是正的估算值"
    assert (tout or 0) > 0, f"tokens_out 估成了 {tout}, 必须是正的估算值"


# ============================================================
# T3: 调用失败 → 标 unknown, 且**不写** token (不是 0)
# ============================================================

def test_failed_call_is_unknown_source(trace_db):
    from app.utils.llm import reset_llm_resilience

    reset_llm_resilience()
    with pytest.raises(RuntimeError):
        _invoke(_BoomChatModel(), trace_db)

    rows = _llm_rows(trace_db)
    assert len(rows) == 1, f"失败也必须落一行 span, 实际 {rows}"
    source, tin, tout, status = rows[0]
    assert source == "unknown"
    assert status == "error"


# ============================================================
# T4: 聚合把口径分开报 (精确数 vs 估算数)
# ============================================================

def test_aggregate_separates_exact_and_estimated(trace_db):
    """大盘必须能说清"合计 token 里有多少是精确的、多少是估的"。"""
    from app.observability.tracer import aggregate_traces
    from app.utils.llm import reset_llm_resilience

    reset_llm_resilience()
    _invoke(_UsageChatModel(), trace_db, node="exact")
    _invoke(_FakeChatModel(), trace_db, node="estimated")

    agg = aggregate_traces(days=30, db_path=trace_db)
    assert agg["llm_calls"] == 2
    assert agg["llm_calls_exact"] == 1, f"精确计数不对: {agg}"
    assert agg["llm_calls_estimated"] == 1, f"估算计数不对: {agg}"
    assert agg["tokens_out"] > 0


# ============================================================
# T5: 估算口径: 中文按 1 token/字
# ============================================================

def test_estimate_tokens_counts_cjk_per_char():
    """估算口径: 中日韩按 1 token/字, 其余按 4 字符/token。

    ⚠️ 断言的是**比例关系**而不是某个魔数 —— 实现里对非空文本有
    "+1 下限"(任何非空文本至少 1 token), 那个下限什么时候改都会
    让本测试变红, 而比例关系才是真正要守的性质。
    """
    from app.observability.tracer import estimate_tokens

    assert estimate_tokens("") == 0
    # 中文: 40 字 → 至少 40 token (1 token/字)
    assert estimate_tokens("支" * 40) >= 40
    # 英文: 40 字符 → 约 10 token (4 字符/token), 远低于中文
    assert estimate_tokens("a" * 40) < 20
    # 非空必有值 (0 会被误读成"没花 token")
    assert estimate_tokens("x") > 0


# ============================================================
# T6: 结构化输出的 tool_call 参数也要计入 token
# ============================================================

def test_tool_call_args_are_counted_in_estimate():
    """结构化输出时正文是空串, 真正的输出在 tool_calls 参数里。

    ⚠️ 不算它 → tokens_out 估成 0 → 而结构化调用恰恰是最贵的一类
    (intent/entity 都走它) → 成本账目在最该被看见的地方失真。
    """
    from app.observability.tracer import estimate_tokens

    class _ToolCall:
        def __init__(self, args):
            self.args = args

    class _Resp:
        content = ""
        tool_calls = [_ToolCall({"intent": "knowledge", "confidence": 0.9})]

    from app.utils.llm import _response_output_text

    text = _response_output_text(_Resp())
    assert "knowledge" in text
    assert estimate_tokens(text) > 0
