"""
================================================================
守卫: dispatch_query 的同步 HTTP 必须卸到线程, 不许阻塞事件循环
(2026-11-04 波次二 · M3)
================================================================

历史缺陷: dispatch_query 的 weknora/api 两个分支直接 return 同步
httpx.Client 调用 —— async def 端点里跑同步 IO, 单次最长 8s
(WEKNORA_TIMEOUT): POST /api/extensions/{id}/test 期间**整个事件循环**
被卡住, 其他用户的 SSE 流全部冻结。

修复后语义: `asyncio.to_thread(...)` 卸到 worker 线程。

判据: 替身检索器断言"我没跑在主线程上"。摘掉 to_thread → 检索器
在主线程被调 → 守卫红。
能红证明: 把 to_thread 还原成裸 return → 本文件红
(登记于 scripts/dev/verify_e2e_catches_regressions.py)。
================================================================
"""

import asyncio
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class _FakeModule:
    """把替身函数包装成可 import 的模块对象 (dispatch_query 局部 import 用)。"""

    def __init__(self, fn):
        self._fn = fn
        if fn.__code__.co_argcount == 1:
            self.search_weknora = fn
        else:
            self.search_custom_api = fn


class _Ext:
    """最小扩展对象: dispatch_query 只读 type/config。"""

    type = "weknora"
    config: dict = {}


def test_weknora_call_runs_off_the_event_loop_thread(monkeypatch):
    """weknora 分支: 同步检索器不得跑在主线程(=事件循环线程)。"""
    from app.api import extensions as ext_mod

    calls: list[str] = []

    def _fake_search(query):
        calls.append(threading.current_thread().name)
        return []

    monkeypatch.setitem(sys.modules, "app.retrieval.weknora_client", _FakeModule(_fake_search))

    result = asyncio.run(ext_mod.dispatch_query(_Ext(), "测试问题"))
    assert result == []
    assert calls, "替身检索器未被调用"
    assert calls[0] != threading.main_thread().name, (
        "search_weknora 跑在主线程上 —— asyncio.to_thread 被摘了? "
        "同步 httpx 在事件循环里裸调会冻结全部并发 SSE 流 (M3)"
    )


def test_custom_api_call_runs_off_the_event_loop_thread(monkeypatch):
    """api 分支: 同上。"""
    from app.api import extensions as ext_mod

    calls: list[str] = []

    def _fake_search(query, config):
        calls.append(threading.current_thread().name)
        return []

    monkeypatch.setitem(
        sys.modules, "app.retrieval.custom_api_client", _FakeModule(_fake_search)
    )

    class _ApiExt(_Ext):
        type = "api"
        config = {"base_url": "http://example.invalid"}

    asyncio.run(ext_mod.dispatch_query(_ApiExt(), "测试问题"))
    assert calls, "替身检索器未被调用"
    assert calls[0] != threading.main_thread().name, (
        "search_custom_api 跑在主线程上 —— asyncio.to_thread 被摘了? (M3)"
    )
