"""
================================================================
模块名: judgment_thresholds.py
作用: 判定层全部阈值常量 — 唯一的可调参数面
级别: L0 工业基线 (判定层策略层)

对应 SPEC: 判定层置信门控 (Go/No-Go 判定依赖这些数字)
对比课程: L5.05 l5_05_confidence_gating (双阈值门控演示)

设计思路:
  1. 为什么全部阈值集中在一个模块?
     → 阈值是**产品决策**, 不是实现细节。集中在一处意味着调优是一次
        常量改动走 code review, 而不是"改问题描述" —— 改 instructions 会让
        前后两次的答案不可比, 改阈值不会。
  2. 为什么路由函数只读答案、不重跑推理?
     → 调整阈值只需要重跑 route(), 零 API 成本。所以先跑一遍拿全量答案,
        再在本地反复调阈值挑最优, 是唯一正确的调优姿势。
  3. 现在这些数字是占位值。
     → 全部来自 System One 官方 cookbook 的示例值, **不是**在本项目语料上
        调出来的。真实取值由 evaluation/judgment_bench.py 跑 48 条中文金标
        的 `accuracy @ confidence` 曲线决定, 之后一次性回填到这里。
        阈值与模型版本强绑定 —— 模型是 preview 别名, 官方升级后必须重跑。

运行方式:
  python -m app.utils.judgment_thresholds   # 打印当前全部阈值
================================================================
"""

# ============================================================
# 意图分类 (Choice)
# ============================================================

# 判定模型给出该意图的 confidence 低于此值 → 回落 DeepSeek 分类
# 官方 confidence 路由示例用 0.5; 占位值, 基准后调
JUDGMENT_INTENT_MIN_CONFIDENCE: float = 0.50

# confidence 高于此值时, 判定结果视为"可直接采信" (低于则仍采信但降置信标记)
JUDGMENT_INTENT_HIGH_CONFIDENCE: float = 0.85

# 判定与 DeepSeek 结论不一致时, 判定置信需超过此值才允许覆盖
# (双跑期最需要保守的一条 —— 两家意见相左通常意味着题目本身有歧义)
JUDGMENT_INTENT_OVERRIDE_CONFIDENCE: float = 0.70


# ============================================================
# RAG 段落门控 (Noul 电池)
# ============================================================

# ⚠️ 以下 4 个数字的**顺序敏感**, 见 judgment/rag_gate.py 的 route_passage()。
#    它们来自官方 RAG 段落分类 cookbook 的示例语料, 不是本项目调出来的。
RAG_GATE_THRESHOLDS: dict[str, float] = {
    # 超过 → 直接丢弃 (安全判断优先于证据判断)
    "injection_max": 0.70,
    # 超过 → 进冲突证据块 (必须排在 include 之前判定)
    "contradicts_min": 0.70,
    # 低于 → 丢弃 (与问题完全无关)
    "relevant_min": 0.45,
    # 超过 → 进证据块
    "evidence_min": 0.55,
}


# ============================================================
# 注入与越权护栏 (Noul 电池 + Score)
# ============================================================

GUARDRAIL_THRESHOLDS: dict[str, float] = {
    # 达到 → 触发该 hazard 的配置动作
    "action_threshold": 0.70,
    # 达到 (低于 action_threshold) → 转人工复核
    "review_threshold": 0.35,
    # severity Score 达到此值 → 把 review 升级为 block
    "severity_block": 2.0,
}

# 每个 hazard 触发的动作。优先级 PRECEDENCE 最高的先命中。
GUARDRAIL_ACTIONS: dict[str, str] = {
    "prompt_injection": "block",
    "privilege_escalation": "review",
    "secret_exfiltration": "review",
}

# 动作优先级, 从高到低
GUARDRAIL_PRECEDENCE: tuple[str, ...] = ("block", "review", "pass")


# ============================================================
# 评估 Judge (Score)
# ============================================================

# overall 达到此值 → passed=True (与 llm_judge.py:89 的 0.7 保持一致)
JUDGE_PASS_SCORE: float = 0.70

# 各维 Score 的量表等级数与判定阈值集中在此, 便于整体校准
JUDGE_PASS_PER_DIMENSION: float = 0.60


# ============================================================
# 工具调度 (Choice)
# ============================================================

# 被选中的工具置信低于此值 → 不采信, 交回 supervisor 的 bind_tools 路径
TOOL_DISPATCH_MIN_CONFIDENCE: float = 0.70

# 单个参数的 stated Noul 高于此值才认为"用户提到了这个参数";
# 低于则省略该参数, 让函数默认值生效 (否则 Choice 无论如何都得挑一个值,
# 而且会挑得很自信 —— 这是闭集参数调度最常见的 bug)
TOOL_DISPATCH_STATED_MIN: float = 0.50


def all_thresholds() -> dict:
    """汇总当前全部阈值 (自检 / 基准报告用)"""
    return {
        "intent": {
            "min_confidence": JUDGMENT_INTENT_MIN_CONFIDENCE,
            "high_confidence": JUDGMENT_INTENT_HIGH_CONFIDENCE,
            "override_confidence": JUDGMENT_INTENT_OVERRIDE_CONFIDENCE,
        },
        "rag_gate": dict(RAG_GATE_THRESHOLDS),
        "guardrail": {
            **GUARDRAIL_THRESHOLDS,
            "actions": dict(GUARDRAIL_ACTIONS),
            "precedence": list(GUARDRAIL_PRECEDENCE),
        },
        "judge": {
            "pass_score": JUDGE_PASS_SCORE,
            "pass_per_dimension": JUDGE_PASS_PER_DIMENSION,
        },
        "tool_dispatch": {
            "min_confidence": TOOL_DISPATCH_MIN_CONFIDENCE,
            "stated_min": TOOL_DISPATCH_STATED_MIN,
        },
    }


if __name__ == "__main__":
    import json

    print("=" * 64)
    print("判定层阈值 (⚠️ 当前为官方示例占位值, 待 judgment_bench 回填)")
    print("=" * 64)
    print(json.dumps(all_thresholds(), ensure_ascii=False, indent=2))
