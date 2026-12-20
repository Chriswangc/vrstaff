"""LLM 成本账目守卫 (方案 D4「可观测四层」的成本层)。

为什么需要这层守卫:
    大盘上"花了多少钱"是最容易**撒谎**的一块, 因为它同时踩三个坑:

    1. **口径**: token 有精确值与估算值两种来源, 混在一起加总等于
       报了一个谁也复现不出来的数。本层要求分开报。
    2. **单价是策略**: 写死在前端 = 两份真相源 —— 改了后端单价,
       大盘还显示旧价, 而且**没有任何报错**。
       所以算钱只允许发生在后端 (app/observability/cost.py)。
    3. ⭐ **"没配价" ≠ "免费"**: 两者在数据上都是 0。
       显示 ¥0.00 是在撒谎 —— 用户会拿它做预算。
       所以未配价时必须带 `priced=False`, 前端据此显示"未配置单价"。

⭐ 本守卫对"路由顺序"的断言尤其重要 (见 test_cost_route_registered_before_run_id):
   FastAPI 按**注册顺序**匹配路径参数, "/api/traces/{run_id}" 若排在
   "/api/traces/cost" 前面, "cost" 会被当成 run_id 吃掉 ——
   请求返回 200 但里面是一个永远查不到数据的空列表, **看不出任何异常**。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

# ============================================================
# 纯函数层: 定价策略
# ============================================================


def test_unconfigured_price_is_not_priced():
    """未配单价 → priced=False (前端据此显示"未配置单价")"""
    from app.observability.cost import PriceConfig

    p = PriceConfig(currency="CNY", input_price_per_million=0.0, output_price_per_million=0.0)
    assert p.priced is False


def test_half_configured_price_is_not_priced():
    """只配一个方向 → **不算** priced。

    ⚠️ 保守口径的理由: 只配输入价时输出 token 的成本算 0, 总额是**残缺**的。
       残缺的金额比"没配价"更危险 —— 它看起来像有一份价目表,
       用户会拿它做预算, 却漏算了一半。
    """
    from app.observability.cost import PriceConfig

    only_in = PriceConfig(
        currency="CNY", input_price_per_million=10.0, output_price_per_million=0.0
    )
    only_out = PriceConfig(
        currency="CNY", input_price_per_million=0.0, output_price_per_million=10.0
    )
    assert only_in.priced is False
    assert only_out.priced is False


def test_fully_configured_price_is_priced():
    from app.observability.cost import PriceConfig

    p = PriceConfig(currency="CNY", input_price_per_million=10.0, output_price_per_million=20.0)
    assert p.priced is True


def test_estimate_cost_uses_million_token_unit():
    """单价单位是"每百万 token" —— 换算错了会差 10^6 倍"""
    from app.observability.cost import PriceConfig, estimate_cost

    p = PriceConfig(currency="CNY", input_price_per_million=10.0, output_price_per_million=20.0)
    # 100 万输入 token = 10 元; 100 万输出 token = 20 元
    assert estimate_cost(1_000_000, 0, p) == pytest.approx(10.0)
    assert estimate_cost(0, 1_000_000, p) == pytest.approx(20.0)
    assert estimate_cost(1_000_000, 1_000_000, p) == pytest.approx(30.0)
    # 10 万输入 token = 1 元
    assert estimate_cost(100_000, 0, p) == pytest.approx(1.0)


def test_estimate_cost_is_zero_when_unpriced():
    """未配价 → 0.0 (调用方必须同时看 priced 标志)"""
    from app.observability.cost import PriceConfig, estimate_cost

    p = PriceConfig(currency="CNY", input_price_per_million=0.0, output_price_per_million=0.0)
    assert estimate_cost(1_000_000, 1_000_000, p) == 0.0


def test_estimate_cost_handles_none_and_negative():
    """None / 负数 token 不能让金额变负或炸掉"""
    from app.observability.cost import PriceConfig, estimate_cost

    p = PriceConfig(currency="CNY", input_price_per_million=10.0, output_price_per_million=20.0)
    assert estimate_cost(None, None, p) == 0.0
    assert estimate_cost(-5, -5, p) == 0.0


def test_cost_summary_shape_matches_frontend_contract():
    """成本块的形状必须与前端 LlmCostSummary 一致 (字段名逐个对)"""
    from app.observability.cost import PriceConfig, cost_summary

    p = PriceConfig(currency="CNY", input_price_per_million=10.0, output_price_per_million=20.0)
    s = cost_summary(1_000_000, 1_000_000, p)
    assert set(s) == {
        "currency",
        "priced",
        "input_price_per_million",
        "output_price_per_million",
        "estimated_total",
    }
    assert s["estimated_total"] == pytest.approx(30.0)


def test_price_config_reads_from_settings(monkeypatch):
    """单价只从 config 读 —— 换模块级 settings 不改原对象"""
    import app.observability.cost as cost_mod

    fake = SimpleNamespace(
        LLM_INPUT_PRICE_PER_MILLION=3.0,
        LLM_OUTPUT_PRICE_PER_MILLION=6.0,
        LLM_PRICE_CURRENCY="CNY",
    )
    monkeypatch.setattr(cost_mod, "settings", fake)
    p = cost_mod.price_config()
    assert p.input_price_per_million == 3.0
    assert p.output_price_per_million == 6.0
    assert p.priced is True


# ============================================================
# 聚合层: 按节点统计
# ============================================================

# ⭐ 切片 5.5: `trace_db` 夹具**统一由 `tests/conftest.py` 提供**
#   (每次用例前后 TRUNCATE agent_traces) ⇒ 本文件**不得**再定义一份:
#   重复定义会覆盖 conftest 的, 于是"库是空的"这个前提就丢了
#   (用例之间会互相看见对方写的行, 聚合类断言直接被污染)。


def _seed(name: str, tin: int, tout: int, source: str = "usage"):
    from app.observability.tracer import record_span

    record_span(
        run_id=f"run-{name}",
        thread_id="t",
        kind="llm",
        name=name,
        duration_ms=100.0,
        tokens_in=tin,
        tokens_out=tout,
        token_source=source,
    )


def test_aggregate_llm_cost_groups_by_node(trace_db):
    """按节点聚合 —— "谁在烧钱"是回环 supervisor 最需要盯的数"""
    from app.observability.tracer import aggregate_llm_cost

    _seed("supervisor", 1000, 500)
    _seed("supervisor", 2000, 1000)
    _seed("knowledge_agent", 3000, 1500)

    agg = aggregate_llm_cost(days=30)
    rows = {r["name"]: r for r in agg["rows"]}
    assert set(rows) == {"supervisor", "knowledge_agent"}
    assert rows["supervisor"]["calls"] == 2
    assert rows["supervisor"]["tokens_in"] == 3000
    assert rows["supervisor"]["tokens_out"] == 1500
    assert rows["knowledge_agent"]["calls"] == 1
    assert agg["totals"]["calls"] == 3
    assert agg["totals"]["tokens_in"] == 6000


def test_aggregate_llm_cost_separates_exact_and_estimated(trace_db):
    """token 口径必须分开报 (精确 vs 估算)"""
    from app.observability.tracer import aggregate_llm_cost

    _seed("a", 100, 50, source="usage")
    _seed("a", 100, 50, source="estimate")

    agg = aggregate_llm_cost(days=30)
    row = agg["rows"][0]
    assert row["calls_exact"] == 1
    assert row["calls_estimated"] == 1


def test_aggregate_llm_cost_excludes_non_llm_spans(trace_db):
    """node/tool span 不进成本账目"""
    from app.observability.tracer import aggregate_llm_cost, record_span

    record_span(
        run_id="r1",
        thread_id="t",
        kind="node",
        name="knowledge_agent",
        duration_ms=10.0,
        tokens_in=999,
        tokens_out=999,
        token_source="usage",
    )
    _seed("knowledge_agent", 10, 5)

    agg = aggregate_llm_cost(days=30)
    row = agg["rows"][0]
    assert row["calls"] == 1
    assert row["tokens_in"] == 10, f"node span 的 token 被算进了 LLM 账目: {row}"


def test_aggregate_llm_cost_on_empty_db_returns_zeroed_shape(trace_db):
    """空库 → 形状完整但全零 (前端不许因缺字段崩)"""
    from app.observability.tracer import aggregate_llm_cost

    agg = aggregate_llm_cost(days=30)
    assert agg["rows"] == []
    assert set(agg["totals"]) == {
        "calls",
        "tokens_in",
        "tokens_out",
        "duration_ms",
        "estimated_cost",
    }


def test_aggregate_llm_cost_row_shape_matches_frontend_contract(trace_db):
    """每行的字段名必须与前端 LlmCostRow 逐个对"""
    from app.observability.tracer import aggregate_llm_cost

    _seed("supervisor", 100, 50)
    agg = aggregate_llm_cost(days=30)
    assert set(agg["rows"][0]) == {
        "name",
        "calls",
        "calls_exact",
        "calls_estimated",
        "tokens_in",
        "tokens_out",
        "duration_ms",
        "estimated_cost",
    }


# ============================================================
# summary 层: 成本块随聚合一起给
# ============================================================


def test_aggregate_traces_carries_cost_block(trace_db):
    """summary 必须自带 cost 块 —— 前端不必再发一次请求, 也不会前后不一致"""
    from app.observability.tracer import aggregate_traces

    agg = aggregate_traces(days=30)
    assert "cost" in agg
    assert set(agg["cost"]) == {
        "currency",
        "priced",
        "input_price_per_million",
        "output_price_per_million",
        "estimated_total",
    }


def test_aggregate_traces_cost_block_reflects_tokens(trace_db):
    """cost 块的金额与 summary 的 token 合计一致"""
    import app.observability.cost as cost_mod
    from app.observability.tracer import aggregate_traces

    fake = SimpleNamespace(
        LLM_INPUT_PRICE_PER_MILLION=10.0,
        LLM_OUTPUT_PRICE_PER_MILLION=20.0,
        LLM_PRICE_CURRENCY="CNY",
    )
    orig = cost_mod.settings
    cost_mod.settings = fake
    try:
        _seed("supervisor", 1_000_000, 1_000_000)
        agg = aggregate_traces(days=30)
    finally:
        cost_mod.settings = orig

    assert agg["tokens_in"] == 1_000_000
    assert agg["cost"]["priced"] is True
    assert agg["cost"]["estimated_total"] == pytest.approx(30.0)


# ============================================================
# API 层: 路由与顺序
# ============================================================


def test_cost_route_registered_before_run_id():
    """⚠️ "/cost" 必须排在 "/{run_id}" **之前**。

    FastAPI 按注册顺序匹配路径参数 —— 顺序反了, "cost" 会被当成
    run_id 吃掉, 返回 200 + 空列表, **看不出任何异常**。
    """
    from app.modules.traces.router import router

    paths = [r.path for r in router.routes]
    assert "/api/traces/cost" in paths, f"cost 端点没注册: {paths}"
    assert "/api/traces/{run_id}" in paths, f"run_id 端点不见了: {paths}"
    assert paths.index("/api/traces/cost") < paths.index("/api/traces/{run_id}"), (
        f"路由顺序反了 —— '/cost' 会被 '/{{run_id}}' 吃掉: {paths}"
    )


def test_cost_endpoint_in_openapi():
    """主应用的 openapi 里要有 /api/traces/cost"""
    from app.main import app

    paths = list(app.openapi().get("paths", {}).keys())
    assert "/api/traces/cost" in paths, f"openapi 里没有 cost 端点: {paths}"


def test_cost_endpoint_is_not_captured_by_run_id():
    """真实路由匹配: /api/traces/cost 命中的不能是 run_id 端点

    ⚠️ 用 Starlette 的路由匹配器判定, 而不是"看路径存在" ——
       路径存在但被参数路由吃掉的情况, 只有真匹配才能暴露。
       ⚠️ Match 是普通 Enum (不是 str-Enum), 所以不能拿 == "full" 比 ——
       那个比较恒为 False, 断言会变成"永远匹配不上"的假绿。
    """
    from app.modules.traces.router import router
    from starlette.routing import Match

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/traces/cost",
        "headers": [],
        "query_string": b"",
    }
    # 真实行为 = **第一个** full 匹配者 (FastAPI 按注册顺序试)
    first_full = None
    for route in router.routes:
        match, _ = route.matches(scope)
        if match == Match.FULL:
            first_full = route
            break
    assert first_full is not None, "/api/traces/cost 没有匹配到任何路由"
    assert first_full.path == "/api/traces/cost", f"/api/traces/cost 被 {first_full.path} 吃掉了"


# ============================================================
# 数据库健壮性
# ============================================================


def test_aggregate_llm_cost_tolerates_missing_table(trace_db, monkeypatch):
    """账本读不出来 → 返回零值形状而不是抛异常。

    ⚠️ 切片 5.5：**性质改写**。
    原来的触发方式是"建一个只含无关表的 SQLite 文件" ⇒ 表不存在。
    PG 时代表由 Alembic 建在**测试库**里 ⇒ "表不存在"这个前提不再成立
    (真去 DROP 表会污染同库的其他用例) ⇒ 改成等价做法:
    **让连接本身失败**（账本读不出来）—— 这正是线上真实会遇到的形态
    （连接断开 / 库不可达），而"读不出来"与"真的没有数据"在界面上
    完全一样，所以必须降级成零值形状 + degraded=True，而不是抛异常。
    """
    from app.observability import tracer

    def _boom(*_args, **_kwargs):
        raise RuntimeError("账本读不出来")

    # ⚠️ 只替换 tracer 模块里的 dbx 引用（不动 app.storage.dbx 本体），
    #   否则连 conftest 的清表也会被这个假连接顶掉。
    monkeypatch.setattr(tracer, "dbx", SimpleNamespace(connect=_boom))

    agg = tracer.aggregate_llm_cost(days=30)
    assert agg["totals"]["calls"] == 0
    assert agg["degraded"] is True, "读不出来却没标 degraded ⇒ 前端会显示成「没花钱」"
    assert agg["rows"] == []
