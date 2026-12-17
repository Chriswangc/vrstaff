"""
================================================================
模块名: app/agent/validation/__init__.py
作用: L4 验证系统（三处刹车）—— 动作前领域校验闸 / 出口确定性校验 / 执行后复核
级别: L4 · 智能体层
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.6.2
================================================================

三处校验（全部确定性，不调 LLM）:
  1. `action_gate.py`   —— ActionBus 内、状态机闸 + 风险闸之后；
                           契约约束/前置/状态转移 (`ontology.rules.check_action`)
                           + 控制层联锁 (`data.control`)。
  2. `output_check.py`  —— safety 节点唯一出口；条款/脱敏/[n] 引用 +
                           数值与证据确定性核对。
  3. `post_check.py`    —— ActionBus 执行路径内；比对契约 `effects` 与
                           `ops.device_state` 等实际状态，写 `ops.verification_events`。

⚠️ 产品代码不得出现领域字面量（守卫 test_domain_literal_scan）。
================================================================
"""

from __future__ import annotations

__all__ = ["action_gate", "output_check", "post_check"]
