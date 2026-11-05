"""
================================================================
watchdog.py — 给"会走外部依赖"的调用加一个时间预算
================================================================

为什么需要它 (2026-10-19 浏览器级回归实测):
  这个项目里到处是 `try/except: 降级` 的写法, 语义上也确实是对的 ——
  单点依赖坏了不该让整个功能空白。**但它只在"快速失败"时成立。**

  实测到的故障形态是: TCP **连得上**, 但调用**永不返回**。
    · `/api/health` 的 Neo4j 探针: 连接 Established, 线程 0 CPU, 一直等
      → E2E 后端起不来(健康检查一直挂着), 编排系统也会跟着卡
    · 概览大盘 `_neo4j_stats()`: 同上, 页面永久停在骨架屏
  这种情况下**不抛异常**, 于是所有 `except` 分支都成了死代码。
  降级写得再漂亮, 也只在依赖"肯失败"的时候才生效。

  所以这里提供的是**应用层的看门狗**: 到点就放弃等待并让调用方降级。
  它不试图修复下游, 只是保证"下游坏掉"不会升级成"本进程挂死"。

⚠️ 为什么是裸 daemon 线程而不是 ThreadPoolExecutor (实测踩到):
  `ThreadPoolExecutor.shutdown(wait=False)` 只保证**当前调用**不等; 但
  `concurrent.futures.thread` 在解释器退出时注册了 atexit 钩子, 会 join
  全部工作线程 —— 那个卡在 socket 读上的线程会把**进程退出**也一起挂住。
  症状是"接口早就返回了, 但服务关不掉 / 测试永远不结束", 看起来完全
  不像跟这次降级有关。daemon 线程不参与退出等待。

⚠️ 放弃的代价: 那个线程和它占用的连接还在。由下游的连接池上限兜底 ——
  取不到连接时会按各自的 acquisition timeout 快速失败, 于是后续请求
  仍然会走降级, 只是退化得更快。宁可漏一个线程, 不要挂死一个请求或进程。
"""

import logging
import threading
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")

logger = logging.getLogger(__name__)


def call_with_budget(
    fn: Callable[[], T],
    budget_seconds: float,
    what: str,
    default: T | None = None,
) -> T | None:
    """
    在有预算的前提下调用 `fn`; 超时/异常返回 `default`。

    参数:
        fn:             无参可调用, 通常包着一次外部依赖调用
        budget_seconds: 愿意等多久(秒)
        what:           这段调用叫什么, 只进日志 —— 必须能让人从日志里
                        反查出是哪个依赖, 否则降级就成了"数字变小但没人知道为什么"
        default:        超时/异常时的返回值

    返回:
        fn 的返回值, 或 `default`。
    """
    # ⭐ 值类型 Any 而非 object: value 要原样返还给泛型 T (object 不可赋给 T)
    box: dict[str, Any] = {}

    def _runner() -> None:
        try:
            box["value"] = fn()
        except Exception as exc:  # noqa: BLE001 —— 降级是这里的主职责
            box["error"] = exc

    worker = threading.Thread(target=_runner, name=f"watchdog-{what}", daemon=True)
    worker.start()
    worker.join(budget_seconds)

    if worker.is_alive():
        logger.warning(
            "[watchdog] %s 超过 %.1fs 预算, 放弃等待并降级。"
            "下游'连得上但不返回'时, 调用方的 except 降级分支永远不会触发。",
            what, budget_seconds,
        )
        return default
    if "error" in box:
        logger.warning("[watchdog] %s 失败, 降级: %s: %s",
                       what, type(box["error"]).__name__, box["error"])
        return default
    value = box.get("value")
    return value if value is not None else default
