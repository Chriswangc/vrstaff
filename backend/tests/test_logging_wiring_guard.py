"""
================================================================
测试: B-1 日志接线守卫 — setup_logging 真的接到 stdlib root logger
================================================================
背景 (2026-10-22 审计):
  app/utils/logging_config.py 里的 setup_logging() **全仓无人调用**,
  而且它只配了 structlog —— 业务代码里 39 处走的是 stdlib
  `logging.getLogger(__name__)`。stdlib root logger 没有 handler 时,
  INFO/DEBUG 直接消失 (只有 WARNING 以上走 lastResort 打到 stderr,
  格式还不是 JSON)。于是"日志系统存在"与"日志真的打出来"是两件事,
  而后者从来没成立过。

不变量:
  1. setup_logging() 之后, stdlib 的 INFO 日志能到达我们的 handler
  2. 每条 stdlib 日志带 trace_id (请求级) 与 run_id (span 级)
  3. 装 handler 不得拔掉 root 上别人的 handler (pytest caplog 就在里面)
  4. 重复调用不得产生重复输出 (幂等)
  5. app/main.py 的 lifespan 必须真的调用它 (AST 哨兵, 防"接线被删")
================================================================
"""

import ast
import io
import json
import logging
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

MAIN_PATH = Path(__file__).resolve().parents[1] / "app" / "main.py"


@pytest.fixture(autouse=True)
def _restore_root_logger():
    """复位 root logger (handler + 级别)。

    ⚠️ 必须复位: setup_logging() 改的是**进程级**的 root logger。
    不复位的话, 一次 setup_logging(level="INFO") 会把整个 pytest 会话
    后续的 stdlib 日志级别抬到 INFO → 输出刷屏, 而且与生产行为无关。
    这正是"测试污染生产心智模型"的典型形态。
    """
    root = logging.getLogger()
    from app.utils.logging_config import ROOT_HANDLER_MARKER

    yield
    for handler in list(root.handlers):
        if getattr(handler, ROOT_HANDLER_MARKER, False):
            root.removeHandler(handler)
    root.setLevel(logging.WARNING)


def _capture_stream() -> io.StringIO:
    return io.StringIO()


# ============================================================
# 不变量 1: stdlib 的 INFO 日志不再被静默丢弃
# ============================================================

def test_setup_logging_installs_root_handler():
    """setup_logging() 之后, root logger 上必须有我们自己的 handler"""
    from app.utils.logging_config import get_root_log_handler, setup_logging

    setup_logging(level="INFO", json_output=True, stream=_capture_stream())
    handler = get_root_log_handler()
    assert handler is not None, (
        "setup_logging() 没有在 stdlib root logger 上装 handler —— "
        "业务代码里 39 处 logging.getLogger 的 INFO 日志会全部消失"
    )
    assert handler in logging.getLogger().handlers


def test_stdlib_info_log_reaches_handler():
    """⭐ 核心不变量: stdlib 的 INFO 日志必须真的被输出。

    这条就是"日志系统存在 ≠ 日志真的打出来"的分界:
    只配 structlog 时, root logger 没有 handler, INFO 直接消失。
    """
    from app.utils.logging_config import install_root_log_handler

    buf = _capture_stream()
    install_root_log_handler(level="INFO", json_output=True, stream=buf)
    logging.getLogger("app.guard.demo").info("hello %s", "world")
    out = buf.getvalue()
    assert "hello world" in out, f"stdlib INFO 日志没有被输出: {out!r}"
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["level"] == "info"
    assert payload["logger"] == "app.guard.demo"


# ============================================================
# 不变量 2: 日志带 trace_id (请求级) 与 run_id (span 级)
# ============================================================

def test_stdlib_log_carries_trace_id():
    from app.utils.logging_config import install_root_log_handler, set_trace_id

    buf = _capture_stream()
    install_root_log_handler(level="INFO", json_output=True, stream=buf)
    set_trace_id("guard-trace-1")
    logging.getLogger("app.guard.demo").info("with trace")
    payload = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert payload["trace_id"] == "guard-trace-1", (
        "日志里没有 trace_id → 日志与请求对不上号, 排障只能靠时间戳猜"
    )


def test_stdlib_log_carries_run_id():
    """run_id 必须与 agent_traces.run_id 同值, 这样日志能和 span 对上号。"""
    from app.observability.tracer import reset_trace_context, set_trace_context
    from app.utils.logging_config import install_root_log_handler

    buf = _capture_stream()
    install_root_log_handler(level="INFO", json_output=True, stream=buf)
    token = set_trace_context("run_guard_001", "conv_guard")
    try:
        logging.getLogger("app.guard.demo").info("with run")
    finally:
        reset_trace_context(token)
    payload = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert payload["run_id"] == "run_guard_001", (
        "日志里没有 run_id → 没法把一行日志和某个 span 对上号 "
        "(大盘/排障都是按 run 聚合的)"
    )


# ============================================================
# 不变量 3 & 4: 不伤人 + 幂等
# ============================================================

def test_install_does_not_remove_foreign_handlers():
    """⭐ 装我们的 handler 不得拔掉 root 上别人的 handler。

    basicConfig(force=True) 就会干这事 —— pytest 的 caplog handler
    就在 root 上, 被拔掉之后测试里的日志断言会诡异地失效,
    把"handler 没装上"伪装成"日志没产生"。
    """
    from app.utils.logging_config import install_root_log_handler

    sentinel = logging.StreamHandler(io.StringIO())
    root = logging.getLogger()
    root.addHandler(sentinel)
    try:
        install_root_log_handler(level="INFO", json_output=True, stream=_capture_stream())
        assert sentinel in root.handlers, (
            "装我们的 handler 把别人的 handler 拔掉了 —— "
            "根日志上的 handler 可能来自 pytest/uvicorn, 不能动"
        )
    finally:
        root.removeHandler(sentinel)


def test_install_is_idempotent():
    """重复调用不得产生重复输出 (否则每重启一次日志就多一倍)。"""
    from app.utils.logging_config import install_root_log_handler

    buf = _capture_stream()
    install_root_log_handler(level="INFO", json_output=True, stream=buf)
    install_root_log_handler(level="INFO", json_output=True, stream=buf)
    logging.getLogger("app.guard.demo").info("only once")
    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1, f"重复安装导致日志重复输出: {lines!r}"


# ============================================================
# 不变量 5: 启动时真的接线 (AST 哨兵 + 函数级验证)
# ============================================================

def test_main_lifespan_calls_configure_logging():
    """⭐ AST 哨兵: app/main.py 的 lifespan 里必须调用 _configure_logging()。

    为什么用 AST 而不是"跑一遍 lifespan 再看": lifespan 会做 JWT 校验、
    建表、seed、注册 MCP server —— 把它当接线测试的载体, 失败时
    分不清是"接线没了"还是"启动这一步炸了"。
    """
    tree = ast.parse(MAIN_PATH.read_text(encoding="utf-8"))
    lifespan = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "lifespan":
                lifespan = node
                break
    assert lifespan is not None, "app/main.py 里找不到 lifespan —— 哨兵失效, 请同步更新"

    called = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_configure_logging"
        for node in ast.walk(lifespan)
    )
    assert called, (
        "lifespan 里没有调用 _configure_logging() —— 日志接线被删了, "
        "stdlib 的 39 处日志会重新变成一条都不输出"
    )


def test_configure_logging_installs_handler():
    """函数级验证: _configure_logging() 真的装上了 handler。"""
    from app.main import _configure_logging
    from app.utils.logging_config import get_root_log_handler

    _configure_logging()
    assert get_root_log_handler() is not None, "_configure_logging() 没有装上 root handler"


def test_app_registers_trace_id_middleware():
    """请求级 trace 中间件必须注册在 app 上。"""
    from app.main import app
    from app.utils.logging_config import TraceIdMiddleware

    assert any(m.cls is TraceIdMiddleware for m in app.user_middleware), (
        "app 上没有注册 TraceIdMiddleware —— 请求级 trace_id 断链"
    )


# ============================================================
# 中间件行为: trace_id 贯通 + 响应头
# ============================================================

def _client():
    from app.utils.logging_config import TraceIdMiddleware, get_trace_id
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    async def endpoint(request):
        return PlainTextResponse(get_trace_id())

    app = Starlette(routes=[Route("/probe", endpoint)])
    app.add_middleware(TraceIdMiddleware)
    return TestClient(app)


def test_middleware_sets_trace_id_in_business_code():
    """⭐ 中间件设的 trace_id 必须真的到达业务代码 (contextvar 贯通)。"""
    client = _client()
    resp = client.get("/probe", headers={"X-Request-ID": "req-guard-1"})
    assert resp.text == "req-guard-1", (
        f"业务代码里读到的 trace_id 是 {resp.text!r}, 不是请求头带来的 id —— "
        "contextvar 没贯通 (纯 ASGI 中间件与业务代码必须在同一个 task)"
    )
    assert resp.headers.get("X-Trace-ID") == "req-guard-1", (
        "响应里没有 X-Trace-ID —— 前端/用户报障时拿不到这次请求的 id"
    )


def test_middleware_generates_trace_id_when_absent():
    client = _client()
    resp = client.get("/probe")
    assert resp.text.startswith("req_"), f"未生成 trace_id: {resp.text!r}"
    assert resp.headers.get("X-Trace-ID") == resp.text
