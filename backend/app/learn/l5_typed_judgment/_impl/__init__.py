"""
================================================================
模块名: learn/l5_typed_judgment/_impl/__init__.py
作用: 判定层自足副本 — System One 决策模型的 questions 定义 + 纯函数路由
级别: L5 结构化判定 (判定层自足副本)

对应 SPEC: 判定层 6 个切入点
归属: 判定层的**唯一归属地**是教学包 (specs/anthropic-alignment-refactor-spec.md:
     切片 1 删除 "判定层（搬进教学包）") —— 产品侧那一份会被删掉。

设计思路:
  1. 判定层只做两件事: 定义问题 (questions) + 把答案映射成动作 (route)。
     两者都是**纯函数**, 不碰网络、不碰 state。传输在 _impl/decision_client.py。
     这样 6 个切入点 × 全部分支都能在无 key 环境下被单测覆盖。
  2. 为什么每个 seam 一个模块?
     → 与 L1-L4 的模块粒度一致, 且各切入口的 criteria 是完全独立的领域知识。
        改护栏关键词不该碰到意图分类的文案。
  3. 阈值不在这里, 在 _impl/thresholds.py。
     → 阈值是产品决策, 与实现分离。
  4. ⭐ 本包**不 import 任何产品侧模块**:
     → 判定层随教学包一起活下去, 产品层会被删干净。唯一的例外是
        app/utils/resilience.py (TokenBucket / CircuitBreaker) —— 它被
        app/utils/llm.py 共用, 会留在产品里, 且不含任何产品配置依赖。
================================================================
"""

from app.learn.l5_typed_judgment._impl import (
    guardrail,
    intent,
    judge,
    primitives,
    rag_gate,
    tool_dispatch,
)
from app.learn.l5_typed_judgment._impl.primitives import Choice, Noul, Score

__all__ = [
    "Choice", "Noul", "Score",
    "primitives", "intent", "rag_gate", "guardrail", "judge", "tool_dispatch",
]
