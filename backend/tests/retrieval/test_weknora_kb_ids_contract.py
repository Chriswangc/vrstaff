"""
================================================================
模块名: test_weknora_kb_ids_contract.py
作用: WeKnora 检索函数的 kb_ids 契约 —— 端点不许因签名不匹配而恒 500
级别: L0 单元测试
对应 SPEC: AGENTS.md 约定 #21「测试替身必须与生产的运行时契约一致」
================================================================

缺陷（2026-10-21 审计发现，已复核到源码行）:

    app/api/weknora.py:99   search_weknora(query, kb_ids=kb_list)
    app/retrieval/weknora_client.py:36-42
        def search_weknora(query, match_count=5, vector_threshold=0.3,
                           keyword_threshold=0.2, timeout=None) -> list[dict]
                               ↑ **没有 kb_ids 参数**

    → TypeError → 被端点的 except 吞成 HTTPException(500)
    → 独立浏览功能整条 500。

⭐ 为什么旧守卫没抓到:
    tests/test_weknora_search_endpoint.py 用
    `patch("app.api.weknora.search_weknora")` 替身遮住了真实函数 ——
    **签名从不校验**。这是本项目第 4 次栽在"替身比生产宽容 = 假绿"这条缝上
    (第 1 次 extensions._conn 的 row_factory、第 2 次 neo4j 的 fetchall、
     第 3 次 extensions 的 list_enabled、第 4 次 WeKnora 这条)。

⭐ 本文件的两条纪律:
    1. **不 mock 被测函数本身**, 只 mock httpx 这一层外部依赖 ——
       否则签名不匹配这件事永远看不见。
    2. **不��模块顶部 import 被测模块**。
       conftest 的 `_reset_app_modules` 每个测试前后清空 sys.modules 里的
       `app.*`, 于是模块顶部 import 绑到的是**收集期**的实例, 而被测代码
       在执行期 import 出来的是**另一个实例**。补丁打在旧实例上 → 静默失效
       → 测试跑的是真实 .env 的配置(真实 base_url + 3 个真实 KB id),
       断言"只查 kb-x"却因为别的库恰好没被查而假绿。
       本项目 AGENTS.md 在 learn 模块记过同款坑, 这里又踩一次。
"""

import pytest


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeClient:
    """记录每个被请求的 URL —— 用来断言"到底查了哪些知识库"。"""

    calls: list[str] = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, json=None, headers=None):
        _FakeClient.calls.append(url)
        return _FakeResponse(
            {"data": [{"matched_content": "命中内容", "knowledge_filename": "a.md",
                       "score": 0.9}]}
        )


class _Env:
    """测试体内拿到的"新鲜模块"入口。"""

    def __init__(self, client_mod, api_mod):
        self.client = client_mod
        self.api = api_mod
        self.calls = _FakeClient.calls


@pytest.fixture
def weknora_env(monkeypatch):
    """把 WeKnora 配成**确定的**测试配置, 并把 httpx 换成记录型替身。"""
    _FakeClient.calls = []
    import app.api.weknora as weknora_api
    import app.retrieval.weknora_client as wc

    for mod in (wc, weknora_api):
        monkeypatch.setattr(mod.settings, "WEKNORA_ENABLED", True)
        monkeypatch.setattr(mod.settings, "WEKNORA_API_KEY", "test-key")
        monkeypatch.setattr(mod.settings, "WEKNORA_BASE_URL", "https://weknora.example.com")
        monkeypatch.setattr(mod.settings, "WEKNORA_KB_IDS", "kb-a,kb-b")
        monkeypatch.setattr(mod.settings, "WEKNORA_TIMEOUT", 5.0)
    monkeypatch.setattr(wc.httpx, "Client", _FakeClient)
    return _Env(wc, weknora_api)


def test_explicit_kb_ids_selects_only_those_kbs(weknora_env):
    """显式指定 kb_ids → 只查那几个库, 配置里的其余库不该被查。"""
    weknora_env.client.search_weknora("q", kb_ids=["kb-x"])

    assert weknora_env.calls, "一次请求都没发出去"
    assert all("/kb-x/" in url for url in weknora_env.calls), (
        f"只该查 kb-x, 实际请求: {weknora_env.calls}"
    )
    assert not any("/kb-a/" in url or "/kb-b/" in url for url in weknora_env.calls), (
        f"显式指定后不该再查配置里的库, 实际请求: {weknora_env.calls}"
    )
    # 顺带钉住 base_url 必须是测试配置 —— 否则这个断言可能因为"真实 base_url
    # 恰好不含 kb-a"而假绿
    assert all(url.startswith("https://weknora.example.com/") for url in weknora_env.calls), (
        f"base_url 没被替换成测试配置, 实际请求: {weknora_env.calls}"
    )


def test_no_kb_ids_falls_back_to_configured_kbs(weknora_env):
    """不传 kb_ids → 用 settings.WEKNORA_KB_IDS 里的全部库。"""
    weknora_env.client.search_weknora("q")

    assert len(weknora_env.calls) == 2, (
        f"应查配置里的 2 个库, 实际 {len(weknora_env.calls)}: {weknora_env.calls}"
    )
    assert any("/kb-a/" in u for u in weknora_env.calls)
    assert any("/kb-b/" in u for u in weknora_env.calls)


def test_explicit_empty_kb_ids_means_query_nothing(weknora_env):
    """显式传空列表 = "不检索任何知识库" —— 与"没配置"必须可区分。"""
    result = weknora_env.client.search_weknora("q", kb_ids=[])

    assert result == []
    assert weknora_env.calls == [], (
        f"显式空列表不该发任何请求, 实际: {weknora_env.calls}"
    )


def test_search_endpoint_does_not_500_on_kb_ids(weknora_env):
    """⭐ 端点级回归: `GET /api/weknora/search?kb_ids=...` 曾经恒 500。

    这里**不 mock 被测函数**, 只 mock httpx —— 签名不匹配会在这里现形。
    """
    result = weknora_env.api.search_knowledge(query="q", kb_ids="kb-x", _=None)

    assert isinstance(result, list), f"端点应返回列表, 实际: {type(result).__name__}"
    assert result, "端点应返回命中结果"
    assert all("/kb-x/" in url for url in weknora_env.calls), (
        f"端点应只查请求参数指定的库, 实际: {weknora_env.calls}"
    )


def test_search_endpoint_without_kb_ids_uses_configured(weknora_env):
    """端点不传 kb_ids → 走配置里的全部库(与前端默认行为一致)。"""
    result = weknora_env.api.search_knowledge(query="q", kb_ids=None, _=None)

    assert isinstance(result, list)
    assert len(weknora_env.calls) == 2, (
        f"应查配置里的 2 个库, 实际 {len(weknora_env.calls)}: {weknora_env.calls}"
    )


def test_signature_accepts_kb_ids_keyword(weknora_env):
    """结构守卫: 真实函数的签名里必须有 kb_ids 形参。

    ⭐ 这条是给"下一个人"看的 —— 端点调用方写的是 `kb_ids=`,
    哪天这个形参被"顺手清理"掉, 端点又会静默变成 500。
    """
    import inspect

    params = inspect.signature(weknora_env.client.search_weknora).parameters
    assert "kb_ids" in params, (
        f"search_weknora 的签名里没有 kb_ids: {list(params)}"
    )
