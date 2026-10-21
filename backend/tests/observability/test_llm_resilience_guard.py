"""
================================================================
测试: 主 LLM 出口的韧性守卫 (熔断 / 限流 / 失败语义)
对应: app/utils/llm.py::chat_invoke + app/utils/resilience.py
================================================================

⭐ 守的是"主 LLM 出口没有保护"这条缺陷 (2026-10-21 实测):

    `utils/resilience.py` 那套 (CircuitBreaker / TokenBucket) 只接在
    **判定模型**上, 主 LLM 出口**没有** timeout / 重试 / 熔断。
    于是上游挂死时, 一个请求能拖到 SDK 默认超时 (约 600s) 才失败,
    期间连接被占住, 后续请求全部堆积 —— 而且没有任何"快速失败"的闸。

修法: 把主出口收口到 `chat_invoke`, 与判定模型共用同一份韧性实现。

⚠️ 三条必须守住的语义:
  1. 熔断打开 → 抛 LLMCircuitOpen, **快速失败**, 且**不落 span**
     (根本没发出去的请求, 记一笔会让"调用次数"虚高)
  2. 限流超额 → 抛 LLMRateLimited, 同样不落 span
  3. 调用失败 → 记 error span, 并**原样抛出**异常
     (绝不吞成"成功" —— 吞掉就是假成功)
"""

import sqlite3

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class _OkChatModel(BaseChatModel):
    model_config = {"arbitrary_types_allowed": True}

    @property
    def _llm_type(self) -> str:
        return "guard-fake-ok"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])


class _BoomChatModel(BaseChatModel):
    model_config = {"arbitrary_types_allowed": True}

    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "guard-fake-boom"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        raise RuntimeError("上游炸了")


@pytest.fixture(autouse=True)
def _reset_resilience():
    """每个测试前后复位熔断/限流状态 (它们是模块级单例, 会跨用例串味)。"""
    from app.utils.llm import reset_llm_resilience

    reset_llm_resilience()
    yield
    reset_llm_resilience()


@pytest.fixture
def trace_db(tmp_path):
    p = tmp_path / "resilience.db"
    yield str(p)


def _rows(db_path: str) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT kind, status, meta FROM agent_traces"
            ).fetchall()
        ]
    finally:
        conn.close()


# ============================================================
# T1: 熔断 — 连续失败达阈值后快速失败
# ============================================================

def test_circuit_breaks_after_threshold(trace_db, monkeypatch):
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import LLMCircuitOpen, chat_invoke

    # 阈值 3 (默认 5)。⚠️ 必须在**第一次** _get_llm_breaker() 之前改 ——
    #   熔断器是懒建的单例, 建好就把阈值读进去了。
    monkeypatch.setattr("app.utils.llm.settings.LLM_CIRCUIT_FAILURE_THRESHOLD", 3)

    token = set_trace_context("guard_res", thread_id="g", db_path=trace_db)
    try:
        llm = _BoomChatModel()
        # 前 3 次真调 (抛原始异常), 第 4 次应当被熔断挡下
        for _ in range(3):
            with pytest.raises(RuntimeError):
                chat_invoke(llm, [HumanMessage(content="hi")], node="n")

        with pytest.raises(LLMCircuitOpen):
            chat_invoke(llm, [HumanMessage(content="hi")], node="n")

        # ⚠️ 熔断后的请求**根本没发出去** → 模型调用次数不得增加
        assert llm.calls == 3, f"熔断后仍发了请求: calls={llm.calls}"
    finally:
        reset_trace_context(token)

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    # 只有 3 次真调用 → 3 行 span (熔断的那次不落 span)
    assert len(llm_rows) == 3, f"熔断的请求不该落 span: {rows}"
    assert all(r[1] == "error" for r in llm_rows), f"失败 span 的 status 应为 error: {rows}"


# ============================================================
# T2: 熔断是**模块级共享**的 (不是每个实例一份)
# ============================================================

def test_circuit_state_is_shared_across_instances(trace_db):
    """⚠️ 熔断器必须是模块级单例。

    如果每个 get_llm() 出来的实例各带一个全新熔断器, 阈值永远达不到
    —— 熔断看起来"配了", 实际永远不生效。这与 decision_client 的
    纪律同源。
    """
    from app.utils.llm import _get_llm_breaker

    a = _get_llm_breaker()
    b = _get_llm_breaker()
    assert a is b, "熔断器必须跨实例共享, 否则阈值永远达不到"


# ============================================================
# T3: 成功一次会把失败计数清零
# ============================================================

def test_success_resets_failure_count():
    from app.utils.llm import _get_llm_breaker

    breaker = _get_llm_breaker()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.failures == 2
    breaker.record_success()
    assert breaker.failures == 0
    assert breaker.state == "CLOSED"


# ============================================================
# T4: 限流 — 超额抛 LLMRateLimited, 且不落 span
# ============================================================

def test_rate_limit_raises_and_writes_no_span(trace_db, monkeypatch):
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import LLMRateLimited, chat_invoke

    # 1 RPM → 桶容量 max(1, 1//60) = 1, 第一个请求用掉令牌后第二个被拒
    monkeypatch.setattr("app.utils.llm.settings.LLM_RATE_LIMIT_RPM", 1)

    token = set_trace_context("guard_rl", thread_id="g", db_path=trace_db)
    try:
        llm = _OkChatModel()
        chat_invoke(llm, [HumanMessage(content="hi")], node="n")
        with pytest.raises(LLMRateLimited):
            chat_invoke(llm, [HumanMessage(content="hi")], node="n")
        assert llm.calls if hasattr(llm, "calls") else True
    finally:
        reset_trace_context(token)

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    # 限流的那次没发出去 → 不落 span
    assert len(llm_rows) == 1, f"被限流的请求不该落 span: {rows}"


# ============================================================
# T5: 失败语义 — 原样抛出, 绝不吞成"成功"
# ============================================================

def test_failure_is_raised_not_swallowed(trace_db):
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.llm import chat_invoke

    token = set_trace_context("guard_fail", thread_id="g", db_path=trace_db)
    try:
        with pytest.raises(RuntimeError, match="上游炸了"):
            chat_invoke(_BoomChatModel(), [HumanMessage(content="hi")], node="n")
    finally:
        reset_trace_context(token)

    rows = _rows(trace_db)
    llm_rows = [r for r in rows if r[0] == "llm"]
    assert len(llm_rows) == 1
    assert llm_rows[0][1] == "error"
    # 异常信息要落进 meta, 排障时能看出是哪一类错
    assert "上游炸了" in (llm_rows[0][2] or "")


# ============================================================
# T6: ⭐ 业务代码不得绕过 chat_invoke 直接调模型
# ============================================================

#: 名字里带这些词的接收者**不是**聊天模型 —— 它们的 invoke 是
#: 工具调用 / 图执行 / 总线执行, 与 LLM 出口无关。
#: 逐条列出来而不是靠通配: 放进来一个名字 = 承认"这处绕过是知情的",
#: 而不是"扫描器没抓到"。
_NON_LLM_RECEIVER_HINTS = (
    "tool",      # LangChain Tool.invoke
    "graph",     # 编译后的图 .invoke/.ainvoke
    "agent",     # create_react_agent / deep_agent 的 .invoke
    "bus",       # ActionBus.invoke
    "chain",     # LCEL 链
)


def test_no_direct_llm_invoke_in_business_code():
    """守住"chat_invoke 是唯一出口"这条纪律。

    ⚠️ 绕过的后果不是"少一行 span"那么简单: 绕过的调用**没有熔断保护**,
    上游挂死时它会一直挂着 —— 于是"主出口有韧性"这句话就不成立了,
    而界面上的耗时/错误率都看不出区别。

    扫描范围: app/ 下 (不含 app/learn/ 教学模块 —— 那些是独立 demo,
    不走生产链路, 也不受韧性保护约束)。

    ⚠️ 判据说明: 静态扫描无法判定一个对象是不是聊天模型, 所以用
    "**怎么拿到的**"当信号 —— 聊天模型在本仓库只有一个来源
    `get_llm()`。于是规则是:
      ① 接收者就是 `get_llm(...)` 的调用结果 → 一定是聊天模型 → 违规
      ② 接收者名字含 llm/model → 极可能是聊天模型 → 违规
      ③ 其余按 _NON_LLM_RECEIVER_HINTS 排除
    这不是完美判据 (有人把模型变量叫 `foo` 就漏了), 但它覆盖了
    "新人照着现有代码抄一行 llm.invoke(...)" 这个最现实的漏网场景,
    而漏网的方向是**新增**违规 —— 会在这个测试里被点名报出。
    """
    import ast
    from pathlib import Path

    app_dir = Path(__file__).resolve().parents[2] / "app"
    offenders: list[str] = []
    for path in sorted(app_dir.rglob("*.py")):
        rel = path.relative_to(app_dir).as_posix()
        if rel.startswith("learn/"):
            continue
        if rel in ("utils/llm.py", "evaluation/llm_judge.py"):
            # utils/llm.py 是出口本身; llm_judge 是评估工具
            # (它被 runner 以子进程方式调用, 不在对话主链路上)
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not isinstance(func, ast.Attribute):
                continue
            if func.attr not in ("invoke", "ainvoke"):
                continue
            val = func.value
            # ① get_llm(...).invoke(...)
            if isinstance(val, ast.Call):
                fname = getattr(val.func, "id", "") or getattr(val.func, "attr", "")
                if "get_llm" in fname or "chat_model" in fname.lower():
                    offenders.append(f"{rel}:{node.lineno} {fname}(...).{func.attr}()")
                continue
            # ② 变量名含 llm / model
            name = ""
            if isinstance(val, ast.Name):
                name = val.id
            elif isinstance(val, ast.Attribute):
                name = val.attr
            elif isinstance(val, ast.Subscript):
                base = val.value
                name = getattr(base, "id", "") or getattr(base, "attr", "")
            if not name:
                continue
            low = name.lower()
            if "llm" in low or low.endswith("model"):
                offenders.append(f"{rel}:{node.lineno} {name}.{func.attr}()")
                continue
            if any(h in low for h in _NON_LLM_RECEIVER_HINTS):
                continue
            offenders.append(f"{rel}:{node.lineno} {name}.{func.attr}()  # 需人工判定")

    assert not offenders, (
        "发现绕过 chat_invoke 的直接模型调用 (会失去计量与熔断保护):\n  "
        + "\n  ".join(offenders)
    )
