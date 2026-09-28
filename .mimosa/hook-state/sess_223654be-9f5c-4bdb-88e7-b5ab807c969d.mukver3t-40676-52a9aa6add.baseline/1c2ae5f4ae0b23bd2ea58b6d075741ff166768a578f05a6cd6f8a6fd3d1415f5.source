"""
================================================================
模块名: judgment/__init__.py
作用: 判定层包 — System One 决策模型的 questions 定义 + 纯函数路由
级别: L0 工业基线 (判定层)

对应 SPEC: 判定层 6 个切入点
对比课程: L5.01-L5.05 learn/l5_typed_judgment

设计思路:
  1. 判定层只做两件事: 定义问题 (questions) + 把答案映射成动作 (route)。
     两者都是**纯函数**, 不碰网络、不碰 state。传输在 app/utils/decision_client.py。
     这样 6 个切入点 × 全部分支都能在无 key 环境下被单测覆盖。
  2. 为什么每个 seam 一个模块?
     → 与 L1-L4 的模块粒度一致, 且各切入口的 criteria 是完全独立的领域知识。
         改护栏关键词不该碰到意图分类的文案。
  3. 阈值不在这里, 在 app/utils/judgment_thresholds.py。
     → 阈值是产品决策, 与实现分离。
================================================================
"""

from app.agents.judgment import guardrail, intent, judge, primitives, rag_gate, tool_dispatch
from app.agents.judgment.primitives import Choice, Noul, Score

__all__ = [
    "Choice", "Noul", "Score",
    "primitives", "intent", "rag_gate", "guardrail", "judge", "tool_dispatch",
]
