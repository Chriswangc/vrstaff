"""
================================================================
模块名: l5_typed_judgment/__init__.py
作用: L5 结构化判定层 — 5 个 demo 的入口
级别: L5 结构化判定
对应 SPEC: 判定层 (System One 决策模型)
对比课程: L0 app/agents/judgment/ (生产判定层) / app/utils/decision_client.py (传输层)

设计思路:
  1. L5 教的是**判定层**, 不是传输层。
     传输层 (httpx / 退避 / 熔断 / fixture) 是 L0 已在生产运行的基础设施,
     L5 只教需要理解判断力的部分: 原语语义、阈值取舍、路由顺序、
     置信门控、降级纪律。
  2. 5 个 demo 对应 5 类问题, 顺序即依赖顺序:
       l5_01 Choice  闭集分类      → 概率分布让"边界模糊"第一次可见
       l5_02 Noul    是非判断      → 多条件独立 + 路由顺序不可调换
       l5_03 Score   有序量表      → 拆维度 + 均分的盲区
       l5_04 Choice  工具调度      → stated 机制让参数可以"省略"
       l5_05 门控     置信与降级    → 概率化组件如何接进生产
  3. 每个 demo 都**离线可跑** (用 _demo_client 替身, 零网络零 key),
     且构造数据里故意混入低置信项, 好让门控逻辑真实可见。
     配好 DASHSCOPE_API_KEY 后把 demo_client 换成
     app.utils.decision_client.get_decision_client() 即可看真实效果。
================================================================
"""

__all__ = [
    "l5_01_choice_intent",
    "l5_02_noul_rag_gate",
    "l5_03_score_composite",
    "l5_04_tool_dispatch",
    "l5_05_confidence_gating",
]
