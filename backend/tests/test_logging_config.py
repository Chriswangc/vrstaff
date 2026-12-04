"""
================================================================
测试: utils/logging_config.py — 结构化日志 + trace_id (P0-10)
================================================================
对应审查报告 Rex Top 1:
  - 全代码 print(f"[Module]...") ~60+ 处, 0 命中 logging.getLogger
  - 无结构化日志 / 无 trace_id / 无 metrics / 无 trace
目标:
  1. 提供 get_logger() 接口输出 JSON
  2. trace_id 跨 contextvars 自动串联
  3. structlog 不可用时降级到标准 logging
  4. setup_logging() 可配置 JSON/控制台模式
================================================================
"""

import json
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture(autouse=True)
def _restore_root_logger():
    """复位 stdlib root logger (handler + 级别)。

    ⚠️ setup_logging() 现在会接管 root logger —— 而 root 的级别是**进程级**的。
    不复位的话, 这里的 setup_logging(level="INFO") 会把整个 pytest 会话
    后续的 stdlib 日志级别抬到 INFO → 输出刷屏, 且与生产行为无关。
    """
    from app.utils.logging_config import ROOT_HANDLER_MARKER

    root = logging.getLogger()
    yield
    for handler in list(root.handlers):
        if getattr(handler, ROOT_HANDLER_MARKER, False):
            root.removeHandler(handler)
    root.setLevel(logging.WARNING)


# ============================================================
# T1: trace_id 跨 context 串联
# ============================================================

def test_trace_id_basic():
    """trace_id_var 基本读写"""
    from app.utils.logging_config import get_trace_id, set_trace_id
    set_trace_id("test-trace-123")
    assert get_trace_id() == "test-trace-123"


def test_trace_id_isolated_between_contexts():
    """不同 context 应有独立 trace_id (FastAPI 并发安全)"""
    import contextvars

    from app.utils.logging_config import get_trace_id, set_trace_id

    set_trace_id("ctx-a")
    assert get_trace_id() == "ctx-a"

    # 在新 context 跑 (模拟并发请求)

    def in_new_context():
        set_trace_id("ctx-b")
        return get_trace_id()

    # 模拟新 context (用 copy_context())
    ctx = contextvars.copy_context()
    result = ctx.run(in_new_context)
    assert result == "ctx-b"
    # 主 context 不受影响
    assert get_trace_id() == "ctx-a"


def test_new_trace_id_generates_unique():
    """new_trace_id() 生成唯一 ID 并自动注入"""
    from app.utils.logging_config import get_trace_id, new_trace_id
    tid = new_trace_id()
    assert len(tid) >= 8
    assert tid == get_trace_id()


# ============================================================
# T2: get_logger() 接口
# ============================================================

def test_get_logger_returns_logger():
    """get_logger() 应返回可用 logger 对象"""
    from app.utils.logging_config import get_logger
    log = get_logger("test.module")
    assert log is not None
    # 必须有 info/warning/error/debug 方法 (structlog 或 std logging)
    assert hasattr(log, "info")
    assert hasattr(log, "warning")
    assert hasattr(log, "error")


def test_get_logger_works_without_structlog():
    """当 structlog 不可用时, get_logger() 应降级到 std logging"""
    # 模拟 structlog 未装
    import app.utils.logging_config as lc

    # 临时让 HAS_STRUCTLOG = False
    orig = lc.HAS_STRUCTLOG
    lc.HAS_STRUCTLOG = False
    try:
        log = lc.get_logger("test.fallback")
        # std logging 的 logger
        log.info("test message")
    finally:
        lc.HAS_STRUCTLOG = orig


# ============================================================
# T3: setup_logging() 配置
# ============================================================

def test_setup_logging_json_mode(capsys):
    """setup_logging(json_output=True) 输出 JSON 格式"""
    from app.utils.logging_config import get_logger, set_trace_id, setup_logging

    setup_logging(level="INFO", json_output=True)
    set_trace_id("json-trace-test")

    log = get_logger("test.json")
    log.info("test_event", key1="value1", key2=42)

    captured = capsys.readouterr()
    # 找 JSON 行
    json_line = None
    for line in captured.out.splitlines():
        if line.startswith("{") and "test_event" in line:
            json_line = line
            break
    assert json_line is not None, f"未找到 JSON 日志行: {captured.out!r}"
    parsed = json.loads(json_line)
    assert parsed["event"] == "test_event"
    assert parsed["key1"] == "value1"
    assert parsed["key2"] == 42
    assert parsed["trace_id"] == "json-trace-test"
    assert "timestamp" in parsed
    assert parsed["level"] == "info"


def test_setup_logging_dev_mode(capsys):
    """setup_logging(json_output=False) 输出彩色控制台 (开发模式)"""
    from app.utils.logging_config import get_logger, setup_logging

    setup_logging(level="INFO", json_output=False)
    log = get_logger("test.dev")
    log.info("dev_event")

    captured = capsys.readouterr()
    # dev 模式输出应包含 event 名
    assert "dev_event" in captured.out or "dev_event" in captured.err


# ============================================================
# T4: 防回归 — 已有的 print() 代码不崩溃
# ============================================================

def test_existing_print_calls_still_work():
    """已有的 print() 调用应继续工作 (向后兼容)"""
    # 简单测试 print 不抛错
    print("test message")
    assert True
