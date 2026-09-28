"""
================================================================
模块名: logging_config.py
作用: 结构化日志配置 — JSON 输出 + trace_id 串联 (P0-10)
================================================================
设计思路:
  1. 为什么用 structlog?
     → 自动注入 trace_id / module / timestamp 等上下文
     → 输出 JSON 便于日志聚合 (ELK / Loki / Datadog)
  2. 为什么 contextvars?
     → FastAPI async 上下文安全传递 trace_id
     → 无需手动传参, 业务代码 get_logger().info("msg") 自动绑定
  3. 兼容策略:
     → 提供 get_logger() 接口供新代码使用
     → 已有 print() 代码保留 (向后兼容, 渐进式迁移)
================================================================
"""

import contextvars
import logging
import sys
import uuid
from typing import Any

try:
    import structlog
    HAS_STRUCTLOG = True
except ImportError:
    HAS_STRUCTLOG = False

# ⚠️ 安全/可观测性 (P0-10): 跨请求 trace_id, 串联 chat → retrieval → LLM
#   FastAPI 中间件可注入 X-Request-ID, 业务代码无需感知
trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "trace_id", default=""
)


def new_trace_id() -> str:
    """生成新 trace_id 并注入当前 context"""
    tid = uuid.uuid4().hex[:16]
    trace_id_var.set(tid)
    return tid


def set_trace_id(tid: str) -> None:
    """从请求头注入 trace_id"""
    trace_id_var.set(tid)


def get_trace_id() -> str:
    """获取当前 context 的 trace_id"""
    return trace_id_var.get()


def _add_trace_id(_logger: Any, _method: str, event_dict: dict) -> dict:
    """structlog processor: 自动注入 trace_id 到每条日志"""
    tid = trace_id_var.get()
    if tid and "trace_id" not in event_dict:
        event_dict["trace_id"] = tid
    return event_dict


def setup_logging(level: str = "INFO", json_output: bool = True) -> None:
    """
    配置结构化日志 (P0-10 基础设施)

    参数:
        level: 日志级别 (DEBUG/INFO/WARNING/ERROR)
        json_output: True=JSON 输出 (生产), False=彩色控制台输出 (开发)
    """
    if not HAS_STRUCTLOG:
        # structlog 未装, 降级到标准 logging (避免硬依赖)
        logging.basicConfig(
            level=getattr(logging, level.upper(), logging.INFO),
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            stream=sys.stdout,
        )
        return

    processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        _add_trace_id,
    ]

    if json_output:
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors.append(structlog.dev.ConsoleRenderer(colors=True))

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "vrstaff"):
    """
    获取结构化 logger 实例

    用法:
        log = get_logger(__name__)
        log.info("user_query", query="...", user_id="u1")

    输出 (JSON):
        {"event": "user_query", "query": "...", "user_id": "u1",
         "trace_id": "abc123", "level": "info", "timestamp": "..."}
    """
    if HAS_STRUCTLOG:
        return structlog.get_logger(name)
    # Fallback to standard logging
    return logging.getLogger(name)
