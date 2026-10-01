"""
================================================================
测试: weknora_client 多 KB 并发 + 超时来自配置 (性能快赢包 TDD)
================================================================
背景:
  多 KB 逐个串行请求, timeout 默认 30s, config 默认 3 个 KB →
  WeKnora 变慢时最坏 3×30=90s 全部叠加在检索路内。

不变量:
  1. 多 KB 并发请求: 总耗时 ≈ 最慢单 KB, 而非各 KB 之和
  2. 单 KB 失败不影响其余 (既有降级语义, 约定 #14)
  3. 全部失败仍记 error 汇总 (既有语义)
  4. 默认超时来自 settings.WEKNORA_TIMEOUT (启动期可调, 不再硬编码 30s)
================================================================
"""

import os
import sys
import time
from unittest.mock import MagicMock

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

_KB_DELAY = 0.3


def _enable_weknora(monkeypatch, kb_ids="kb1,kb2,kb3"):
    from app.retrieval import weknora_client as wc

    monkeypatch.setattr(wc.settings, "WEKNORA_ENABLED", True, raising=False)
    monkeypatch.setattr(wc.settings, "WEKNORA_API_KEY", "fixture-key", raising=False)
    monkeypatch.setattr(wc.settings, "WEKNORA_KB_IDS", kb_ids, raising=False)
    # base_url 校验 (SSRF) 走公开域名, 不触发私网拦截
    monkeypatch.setattr(wc.settings, "WEKNORA_BASE_URL", "https://fixture.invalid/api/v1", raising=False)
    return wc


class _FakeClient:
    """替身 httpx.Client: 每个 KB sleep _KB_DELAY 秒后返回固定结果"""

    calls: list = []
    fail_kbs: set = set()
    init_kwargs: dict = {}

    def __init__(self, **kwargs):
        _FakeClient.init_kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, json=None, headers=None):
        # url 形如 {base}/knowledge-bases/{kb_id}/hybrid-search
        kb_id = url.split("/knowledge-bases/")[1].split("/")[0]
        _FakeClient.calls.append(kb_id)
        time.sleep(_KB_DELAY)
        if kb_id in _FakeClient.fail_kbs:
            raise httpx.ConnectError(f"kb {kb_id} 不可达(模拟)")
        resp = MagicMock()
        resp.raise_for_status = lambda: None
        resp.json.return_value = {"data": [{"matched_content": f"c-{kb_id}", "score": 0.5}]}
        return resp


def _patch_client(monkeypatch, fail_kbs: set | None = None):
    from app.retrieval import weknora_client as wc

    _FakeClient.calls = []
    _FakeClient.fail_kbs = fail_kbs or set()
    _FakeClient.init_kwargs = {}
    monkeypatch.setattr(wc.httpx, "Client", _FakeClient)


def test_multi_kb_fetch_is_concurrent(monkeypatch):
    """3 KB × 0.3s: 并发总耗时 ≈ 0.3s, 串行则 ≥0.9s"""
    wc = _enable_weknora(monkeypatch)
    _patch_client(monkeypatch)

    t0 = time.perf_counter()
    out = wc.search_weknora("测试查询")
    elapsed = time.perf_counter() - t0

    assert len(out) == 3, f"3 个 KB 各返回 1 条, 实际: {out!r}"
    assert set(_FakeClient.calls) == {"kb1", "kb2", "kb3"}
    assert elapsed < 0.85, (
        f"多 KB 应并发请求 (≈0.3s), 串行会 ≥0.9s, 实际 {elapsed:.2f}s"
    )


def test_partial_kb_failure_still_returns_others(monkeypatch):
    """单 KB 挂 → 其余 KB 结果照常返回, 不抛异常 (既有降级语义不得回退)"""
    wc = _enable_weknora(monkeypatch)
    _patch_client(monkeypatch, fail_kbs={"kb2"})

    out = wc.search_weknora("测试查询")

    assert len(out) == 2
    assert all("kb2" not in r["content"] for r in out)


def test_total_failure_returns_empty_and_logs_error(monkeypatch, caplog):
    """全部 KB 挂 → 返回空列表 + error 级汇总日志 (无声故障 = 违反约定 #14)"""
    import logging

    wc = _enable_weknora(monkeypatch)
    _patch_client(monkeypatch, fail_kbs={"kb1", "kb2", "kb3"})

    with caplog.at_level(logging.ERROR, logger="app.retrieval.weknora_client"):
        out = wc.search_weknora("测试查询")

    assert out == []
    assert any("全部" in r.message or "完全降级" in r.message for r in caplog.records), (
        f"全部失败必须留下汇总日志, 实际: {[r.message for r in caplog.records]}"
    )


def test_default_timeout_comes_from_settings(monkeypatch):
    """timeout 参数缺省时取 settings.WEKNORA_TIMEOUT (不再硬编码 30s)"""
    wc = _enable_weknora(monkeypatch, kb_ids="kb1")
    monkeypatch.setattr(wc.settings, "WEKNORA_TIMEOUT", 8.0, raising=False)
    _patch_client(monkeypatch)

    wc.search_weknora("测试查询")

    assert _FakeClient.init_kwargs.get("timeout") == 8.0, (
        f"缺省 timeout 应等于 settings.WEKNORA_TIMEOUT, 实际: {_FakeClient.init_kwargs!r}"
    )


def test_explicit_timeout_still_wins(monkeypatch):
    """调用点显式传 timeout 仍然优先生效"""
    wc = _enable_weknora(monkeypatch, kb_ids="kb1")
    monkeypatch.setattr(wc.settings, "WEKNORA_TIMEOUT", 8.0, raising=False)
    _patch_client(monkeypatch)

    wc.search_weknora("测试查询", timeout=2.5)

    assert _FakeClient.init_kwargs.get("timeout") == 2.5


def test_client_disables_redirect_following(monkeypatch):
    """SSRF 防护: 必须禁用重定向跟随 (重定向可把校验过的 URL 带去任意主机)"""
    wc = _enable_weknora(monkeypatch, kb_ids="kb1")
    _patch_client(monkeypatch)

    wc.search_weknora("测试查询")

    assert _FakeClient.init_kwargs.get("follow_redirects") is False
