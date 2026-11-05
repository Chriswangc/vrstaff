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

⭐ 2026-10-22 修订 (B-1): 之前 setup_logging() **只配了 structlog**, 而业务代码
   里 39 处走的是 stdlib `logging.getLogger` —— 即便调用了 setup_logging(),
   那些日志也**一条都不会输出** (root logger 没有 handler → INFO 直接消失,
   只有 WARNING 以上走 logging.lastResort 打到 stderr)。
   现在 setup_logging() 同时接管 stdlib root logger, 并且:
     · 每条 stdlib 日志自动带上 trace_id (请求级) 与 run_id (span 级)
     · **不动** root 上已有的 handler (pytest 的 caplog 就在里面)
================================================================
"""

import contextvars
import json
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

#: 我们自己装到 stdlib root logger 上的 handler 的标记属性。
#:
#: 为什么需要标记: root logger 上的 handler 可能来自 pytest(caplog)、
#: uvicorn 或第三方库 —— "自己装的那个"必须能精确认出来, 否则重装时
#: 会连别人的 handler 一起拔掉 (那正是 basicConfig(force=True) 的坑)。
ROOT_HANDLER_MARKER = "_vrstaff_root_handler"

#: 这些 logger 在 INFO 级别下非常吵 (每次请求一行), 统一压到 WARNING。
#: 不压的话, 把 root 提到 INFO 的副作用是**整个依赖树的日志**都涌进来,
#: 真正有用的业务日志反而被埋掉。
NOISY_LOGGERS = (
    "httpx",
    "httpcore",
    "urllib3",
    "requests",
    "openai",
    "anthropic",
    "neo4j",
    "pymilvus",
    "milvus",
)


def new_trace_id() -> str:
    """生成新 trace_id 并注入当前 context"""
    tid = uuid.uuid4().hex[:16]
    trace_id_var.set(tid)
    return tid


def set_trace_id(tid: str) -> contextvars.Token:
    """注入 trace_id, 返回 token 供复位。

    ⚠️ 返回 token 是为了能在 finally 里精确复位 —— 直接置空会让**嵌套**
    调用(例如一个请求里调另一个带 trace 的子流程)丢掉外层的 id。
    """
    return trace_id_var.set(tid)


def reset_trace_id(token: contextvars.Token) -> None:
    """复位 trace_id。

    ⚠️ 必须在 finally 里调: contextvar 泄漏到同进程的后续请求上,
    就会把 A 用户的日志串到 B 用户的 trace 下 (与 tracer 的 trace 上下文
    泄漏是同一类问题, 那里已经踩过)。
    """
    try:
        trace_id_var.reset(token)
    except Exception:
        # token 属于别的 Context (例如在别的线程里 reset) → 忽略,
        # 但不能让它把整个请求打断
        pass


def get_trace_id() -> str:
    """获取当前 context 的 trace_id"""
    return trace_id_var.get()


def _add_trace_id(_logger: Any, _method: str, event_dict: dict) -> dict:
    """structlog processor: 自动注入 trace_id 到每条日志"""
    tid = trace_id_var.get()
    if tid and "trace_id" not in event_dict:
        event_dict["trace_id"] = tid
    return event_dict


def current_run_id() -> str:
    """当前请求的 **span 级** run_id (与 agent_traces.run_id 同值)。

    ⭐ 为什么日志要同时带 run_id:
      trace_id 是**请求级**的 (一个 HTTP 请求一条链), run_id 是**span 级**的
      (一次图执行 = 一个 run)。排障与大盘都是按 run 聚合的 ——
      日志里没有 run_id, 就无法把一行日志和某个 span 对上号。

    从 tracer 的 trace 上下文读, 业务代码**零改动**即可自动带上:
    tracer.set_trace_context(run_id, ...) 已经在请求入口设好了。
    """
    try:
        from app.observability.tracer import current_trace_context

        ctx = current_trace_context() or {}
        return str(ctx.get("run_id") or "")
    except Exception:
        # tracer 不可用 (例如只装了 utils 的极简部署) → 没有 run_id, 但不能因此丢日志
        return ""


class TraceIdFilter(logging.Filter):
    """给 stdlib LogRecord 注入 trace_id / run_id。

    ⚠️ structlog 的 _add_trace_id 只覆盖 structlog 那条路径;
    业务代码里 39 处 `logging.getLogger(__name__)` 走的是 stdlib 路径,
    不装这个 filter, 它们的日志里没有任何关联 id → 日志与 span 对不上号。
    """

    def filter(self, record: logging.LogRecord) -> bool:
        # 用 "不存在才写" 而不是无条件覆盖: 业务代码显式传
        # extra={"trace_id": ...} 时那是**故意**的, 不该被 contextvar 盖掉
        if not hasattr(record, "trace_id"):
            record.trace_id = trace_id_var.get() or ""
        if not hasattr(record, "run_id"):
            record.run_id = current_run_id()
        return True


#: LogRecord 的**保留**字段 —— 业务代码用 extra 传进来的键不在其中,
#: 那些才是我们要带进 JSON 的结构化字段。
_RESERVED_LOGRECORD_ATTRS = frozenset({
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "message",
    "module",
    "msecs",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "taskName",
    "thread",
    "threadName",
})


class _JsonFormatter(logging.Formatter):
    """把 stdlib LogRecord 渲染成一行 JSON (与 structlog 的 JSON 输出同构)。

    ⭐ 为什么要同构: structlog 走的是 PrintLogger (直接写 stdout),
    stdlib 走的是 root handler —— 两条路径写进同一个日志文件,
    格式必须一致, 否则下游按行解析 JSON 时有一半行解析不了。
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key in ("trace_id", "run_id"):
            value = getattr(record, key, "")
            if value:
                payload[key] = value
        # 业务代码用 extra={...} 带出来的结构化字段
        for key, value in record.__dict__.items():
            if key in _RESERVED_LOGRECORD_ATTRS or key in ("trace_id", "run_id"):
                continue
            if key.startswith("_"):
                continue
            payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class _TextFormatter(logging.Formatter):
    """开发模式: 人读的纯文本行。"""

    def format(self, record: logging.LogRecord) -> str:
        if not hasattr(record, "trace_id"):
            record.trace_id = trace_id_var.get() or "-"
        return super().format(record)


def install_root_log_handler(
    level: str = "INFO",
    json_output: bool = True,
    stream: Any = None,
) -> logging.Handler:
    """把 stdlib root logger 接到输出流 (默认 stdout)。

    ⭐ 为什么必须做: 业务代码 39 处 `logging.getLogger(__name__)`,
    而 root logger 默认**没有 handler** → INFO/DEBUG 直接消失,
    只有 WARNING 以上会走 logging.lastResort 打到 stderr (格式还不是 JSON)。

    ⚠️ 绝不使用 basicConfig(force=True): 它会**拔掉** root 上已有的 handler
    (pytest 的 caplog handler 就在里面) → 测试里的日志断言会诡异地失效,
    把"handler 没装上"伪装成"日志没产生"(本项目反复吃的假绿)。

    参数:
        level: root logger 的级别 (DEBUG/INFO/WARNING/ERROR)
        json_output: True=JSON 行, False=纯文本
        stream: 输出流 (默认 stdout; 测试可传 StringIO)
    返回: 装上的 handler (守卫测试靠它认"自己装的那个")
    """
    numeric = getattr(logging, str(level).upper(), logging.INFO)
    root = logging.getLogger()

    # 幂等: 摘掉**上一次我们自己装的**(按标记认, 不碰别人的 handler)
    for existing in list(root.handlers):
        if getattr(existing, ROOT_HANDLER_MARKER, False):
            root.removeHandler(existing)

    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    setattr(handler, ROOT_HANDLER_MARKER, True)
    handler.setLevel(numeric)
    handler.addFilter(TraceIdFilter())
    if json_output:
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(
            _TextFormatter(
                "%(asctime)s [%(levelname)s] %(name)s [trace=%(trace_id)s] %(message)s"
            )
        )
    root.addHandler(handler)
    root.setLevel(numeric)

    # 第三方库在 INFO 下非常吵, 压到 WARNING (只压级别, 不动它们的 handler)
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    return handler


def get_root_log_handler() -> logging.Handler | None:
    """取回**我们自己装的那个** root handler (守卫测试用)。

    没有别的识别方式: root logger 上的 handler 可能来自 pytest / uvicorn,
    靠位置猜会把别人的 handler 当成我们的。
    """
    for handler in logging.getLogger().handlers:
        if getattr(handler, ROOT_HANDLER_MARKER, False):
            return handler
    return None


def setup_logging(
    level: str = "INFO",
    json_output: bool = True,
    stream: Any = None,
) -> None:
    """
    配置结构化日志 (P0-10 基础设施)

    参数:
        level: 日志级别 (DEBUG/INFO/WARNING/ERROR)
        json_output: True=JSON 输出 (生产), False=纯文本 (开发)
        stream: stdlib 日志的输出流 (默认 stdout)
    """
    # ① stdlib 路径: 39 处 logging.getLogger(__name__)
    install_root_log_handler(level=level, json_output=json_output, stream=stream)

    # ② structlog 路径 (业务代码里目前只有 fusion 等少数几处)
    if not HAS_STRUCTLOG:
        # structlog 未装 → 降级到标准 logging (上面已装好), 不再 basicConfig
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

    # ⭐ processors 是 structlog 混合处理器列表(JSON/Console/时间戳等),
    #   字面量推断 list[object] 过不了 configure 的 Callable 签名
    structlog.configure(
        processors=processors,  # type: ignore[arg-type]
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


class TraceIdMiddleware:
    """纯 ASGI 中间件: 给每个 HTTP 请求一个 trace_id。

    职责:
      1. 请求入口给 trace_id (优先用调用方带来的 X-Request-ID)
      2. 响应回一个 X-Trace-ID 头 —— 让前端/用户能报出这次请求的 id,
         排障时拿它去日志里 grep

    ⭐ 为什么不用 @app.middleware("http") (BaseHTTPMiddleware):
      BaseHTTPMiddleware 把下游应用丢进**另一个 task** 跑, 而 Starlette 的
      StreamingResponse 在 ASGI spec < 2.4 时又会在**第三个 task** 里迭代
      body —— contextvar 在"设置"与"读取"之间隔着任务边界, trace_id
      传不到业务代码里 (本项目的聊天接口正是 SSE, 受影响最深)。
      纯 ASGI 中间件在**同一个 task** 里往下走, 既不改 contextvar 语义,
      也不碰流式响应的分块逻辑。

    ⚠️ 只对 http 生效: websocket / lifespan 不该被塞一个请求级 id。
    """

    HEADER_NAME = "x-trace-id"
    REQUEST_HEADER_NAME = "x-request-id"

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        incoming = ""
        for key, value in scope.get("headers") or []:
            if key.lower() == self.REQUEST_HEADER_NAME.encode("latin-1"):
                incoming = value.decode("latin-1").strip()
                break
        trace_id = incoming or f"req_{uuid.uuid4().hex[:16]}"

        token = trace_id_var.set(trace_id)
        try:

            async def send_wrapper(message: dict) -> None:
                if message.get("type") == "http.response.start":
                    headers = list(message.get("headers") or [])
                    if not any(
                        k.lower() == self.HEADER_NAME.encode("latin-1") for k, _ in headers
                    ):
                        headers.append(
                            (self.HEADER_NAME.encode("latin-1"), trace_id.encode("latin-1"))
                        )
                    message = {**message, "headers": headers}
                await send(message)

            await self.app(scope, receive, send_wrapper)
        finally:
            reset_trace_id(token)
