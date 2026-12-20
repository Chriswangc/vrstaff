"""
================================================================
模块名: test_sse_run_id_guard.py
作用: SSE 的 done 事件必须带 run_id —— 「查看本次 trace」的链路不能断
级别: L0 守卫 (审计整改 B-6)
================================================================

缺陷 (2026-10-22, 缺陷 B-6):

    库里明明按 run_id 存着每一行的 span, /api/traces/{run_id} 这个端点
    也一直存在 —— 但它**零消费者**。原因不在前端, 在**后端从不下发
    run_id**: done 事件里没有, 前端拿不到 → 没有入口能查。

    这不是"功能没做", 是**链路断在中间**:
      后端(存了, 有端点) ──✗── 前端(拿不到 run_id, 无入口)
    断的那一端修好之前, 前端补再多代码也查不到东西。

⭐ 本守卫锁三件事:
    1. 正常结束的 done 事件带 run_id;
    2. **挂起**(HITL 追问)的 done 事件也带 run_id ——
       中断的那一轮同样已经在库里落了 span, 用户在追问框里也想能看;
    3. run_id 必须与**真实写进库的那一行**同号 ——
       前后端各造一个 id 等于没接上。
"""

import asyncio
import json
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _run_sse(gen) -> list[dict]:
    """跑完 SSE 生成器, 返回解析后的事件列表。"""
    out: list[dict] = []

    async def collect():
        async for chunk in gen:
            if chunk.startswith("data: "):
                out.append(json.loads(chunk.replace("data: ", "").strip()))

    asyncio.run(collect())
    return out


def _fake_graph_with_done():
    """最小可用图替身: 走完 tools（工具活动）→ safety（合规层 + 最终答案）。

    ⭐ 切片 1：内核只有三个节点 —— agent / tools / safety。
      旧图的 intent → 检索 → safety → fusion 序列已不存在。
    """
    from langchain_core.messages import AIMessage

    async def fake_astream(*args, **kwargs):
        yield {
            "tools": {
                "tool_events": [
                    {
                        "stage": "tool_call",
                        "name": "knowledge_search",
                        "detail": "q=网关",
                        "ms": 4,
                    }
                ],
                "retrieval_results": {
                    "has_results": True,
                    "merged": [
                        {"content": "网关配置片段", "source": "vector", "score": 0.9},
                    ],
                },
            }
        }
        yield {
            "safety": {
                "messages": [AIMessage(content="回答")],
                "safety_checks": {"disclaimer_added": True},
            }
        }

    graph = MagicMock()
    graph.astream = fake_astream
    return graph


def test_done_event_carries_run_id():
    """
    ⭐ 正常结束: done 事件必须带 run_id。

    这是整条链路的**唯一接口** —— 后端不下发, 前端就永远查不到。
    """
    from app.modules.chat import router as chat

    graph = _fake_graph_with_done()
    with patch.object(chat, "_get_graph_for_stream", return_value=graph):
        events = _run_sse(chat._stream_response("网关", "conv_runid"))

    done = [e for e in events if e.get("type") == "done"]
    assert done, f"没收到 done 事件: {[e.get('type') for e in events]}"
    assert done[0].get("run_id"), (
        "done 事件没有 run_id —— 前端拿不到 run_id, /api/traces/{run_id} 端点零消费者"
    )


def test_run_id_is_the_one_used_for_writing_spans():
    """
    ⭐ 下发的 run_id 必须与**实际写 span 用的**那个 id 同号。

    前后端各造一个 id 等于没接上: 用户点进去查, 查出来是空的。

    ⚠️ 这里断言的是"三处同号", 而不是"库里查得到":
      测试用的是 MagicMock 替身, 而 chat.py 只在**真实编译图**时
      才挂 handler (否则 fake graph 会往真库写测试垃圾) —— 所以替身
      场景下库里本来就没有行。真正要守的是:
      done 事件里的 id == handler 的 run_id == 写进 trace 上下文的那个 id。
      这三者同号, 生产环境(真实图)才查得到。
    """
    import app.observability.tracer as tracer_mod
    from app.modules.chat import router as chat

    captured: dict = {}

    class _SpyHandler(tracer_mod.TraceCallbackHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            captured["handler_run_id"] = self.run_id

    real_set_ctx = tracer_mod.set_trace_context

    def _spy_set_ctx(run_id, thread_id=""):
        captured["ctx_run_id"] = run_id
        return real_set_ctx(run_id, thread_id)

    graph = _fake_graph_with_done()
    with patch.object(chat, "_get_graph_for_stream", return_value=graph), \
         patch.object(tracer_mod, "TraceCallbackHandler", _SpyHandler), \
         patch.object(tracer_mod, "set_trace_context", _spy_set_ctx):
        events = _run_sse(chat._stream_response("网关", "conv_runid2"))

    done = [e for e in events if e.get("type") == "done"]
    run_id = done[0].get("run_id")
    assert run_id
    assert captured.get("handler_run_id") == run_id, (
        f"done 下发的 {run_id} 与 handler 的 {captured.get('handler_run_id')} 不同号"
    )
    assert captured.get("ctx_run_id") == run_id, (
        f"done 下发的 {run_id} 与 trace 上下文的 {captured.get('ctx_run_id')} 不同号 —— "
        "LLM span 会落到另一个 run 下, 按 run 聚合时对不上号"
    )


def test_interrupted_done_also_carries_run_id():
    """
    ⭐ 挂起轮 (HITL 追问) 的 done 事件也要带 run_id。

    中断的那一轮同样已经在库里落了 span, 用户在追问框里也想能看 trace。
    只给正常轮发 run_id = 链路仍然是半通的。
    """
    import inspect

    from app.modules.chat import router as chat

    src = inspect.getsource(chat._stream_response)
    # done 事件有两处 (挂起 + 正常), 两处都必须带 run_id
    assert src.count('"run_id": _run_id') >= 2, (
        "done 事件只有一处带 run_id —— 挂起轮那条也必须带 (它同样落了 span)"
    )


def test_run_id_initialised_before_use():
    """
    ⭐ _run_id 必须在 try 之前初始化。

    否则: 取图失败时 finally 里的 reset_trace_context 之前的某处引用
    _run_id → NameError 把真正的异常顶掉 (与 _trace_token 同一个坑)。
    """
    import inspect

    from app.modules.chat import router as chat

    src = inspect.getsource(chat._stream_response)
    init_idx = src.find("_run_id = \"\"")
    assert init_idx != -1, "_run_id 没有初始化 —— 异常路径上会 NameError"
    use_idx = src.find('"run_id": _run_id')
    assert use_idx != -1
    assert init_idx < use_idx, "_run_id 在使用之后才初始化"
