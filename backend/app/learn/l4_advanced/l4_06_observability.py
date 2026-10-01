"""
================================================================
模块名: l4_06_observability.py
作用: L4.06 可观测性 — 节点耗时统计 + 工具成功率 + LangSmith 集成
级别: L4 高阶生产
对应 SPEC: Q5.2 LangGraph 生产环境可观测与调试
对应面试题: 节点日志埋点;状态快照;工具调用日志;异常节点捕获
对比课程: L0 utils/logging_config.py(基础日志) / L3.08 流式(无耗时统计)

设计思路:
  1. 可观测三大支柱:
     → Metrics: 数值化指标(节点 P50/P99 耗时、调用成功率)
     → Logs: 离散事件日志(节点开始/结束、异常)
     → Traces: 请求链路追踪(LangSmith 自动)
  2. 节点耗时装饰器:
     → 记录每次调用的耗时
     → 统计 P50/P99 分位数
     → 统计错误率
  3. 工具成功率:
     → 每次工具调用记录 success/failure
     → 按工具名聚合
  4. LangSmith 集成:
     → 自动 trace 所有 LangChain/LangGraph 调用
     → 设置 LANGCHAIN_API_KEY 启用
     → 失败时优雅降级到本地日志

LangChain/LangGraph 抽象映射:
  - LangSmith client: LangChain 官方 trace 服务
  - @traceable: LangChain 装饰器(自动 trace)
  - Callbacks: LangChain 回调机制
================================================================

运行方式:
  python -m app.learn.l4_advanced.l4_06_observability
"""

import functools
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any

# ============================================================
# 指标存储
# ============================================================

_node_metrics: dict[str, list[float]] = defaultdict(list)
_node_errors: dict[str, int] = defaultdict(int)
_tool_metrics: dict[str, dict] = defaultdict(lambda: {"success": 0, "failure": 0})


# ============================================================
# Public API(Seam 1: trace_node 装饰器)
# ============================================================

def trace_node(name: str) -> Callable:
    """
    装饰器:记录节点执行耗时与错误率

    用法:
        @trace_node("think")
        def think_node(state):
            ...

    Args:
        name: 节点名称(用于 metrics 聚合)
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            start = time.time()
            try:
                result = func(*args, **kwargs)
                elapsed = time.time() - start
                _node_metrics[name].append(elapsed)
                return result
            except Exception:
                elapsed = time.time() - start
                _node_metrics[name].append(elapsed)
                _node_errors[name] += 1
                raise

        return wrapper

    return decorator


# ============================================================
# Public API(Seam 2: get_node_stats)
# ============================================================

def get_node_stats(name: str) -> dict:
    """
    获取节点执行统计

    Args:
        name: 节点名称

    Returns:
        {"count": int, "p50": float, "p99": float, "error_rate": float}
    """
    durations = _node_metrics.get(name, [])
    errors = _node_errors.get(name, 0)
    count = len(durations)

    if count == 0:
        return {"count": 0, "p50": 0.0, "p99": 0.0, "error_rate": 0.0}

    sorted_durations = sorted(durations)
    p50_idx = int(count * 0.5)
    p99_idx = min(int(count * 0.99), count - 1)

    return {
        "count": count,
        "p50": round(sorted_durations[p50_idx] * 1000, 2),  # ms
        "p99": round(sorted_durations[p99_idx] * 1000, 2),  # ms
        "error_rate": round(errors / count, 4),
    }


def record_tool_call(tool_name: str, success: bool) -> None:
    """记录工具调用结果(用于工具成功率统计)"""
    key = "success" if success else "failure"
    _tool_metrics[tool_name][key] += 1


def get_tool_stats(tool_name: str) -> dict:
    """获取工具调用统计"""
    metrics = _tool_metrics[tool_name]
    total = metrics["success"] + metrics["failure"]
    return {
        "success": metrics["success"],
        "failure": metrics["failure"],
        "success_rate": round(metrics["success"] / total, 4) if total > 0 else 0.0,
    }


def reset_metrics() -> None:
    """重置指标(测试用)"""
    global _node_metrics, _node_errors, _tool_metrics
    _node_metrics = defaultdict(list)
    _node_errors = defaultdict(int)
    _tool_metrics = defaultdict(lambda: {"success": 0, "failure": 0})


if __name__ == "__main__":
    print("=" * 60)
    print("L4.06 可观测性 演示")
    print("=" * 60)

    print("\n[1] 三大支柱: Metrics / Logs / Traces")

    print("\n[2] 节点耗时装饰器:")
    @trace_node("demo_node")
    def demo():
        time.sleep(0.001)
        return "ok"

    for _ in range(5):
        demo()

    print(f"  demo_node stats: {get_node_stats('demo_node')}")

    print("\n[3] LangSmith 集成:")
    print("  - 设置 LANGCHAIN_API_KEY 自动启用")
    print("  - 所有 LangChain/LangGraph 调用自动 trace")
    print("  - 失败时优雅降级到本地日志")

    print("\n[4] 测试见 tests/learn_l4/test_l4_06_observability.py")
