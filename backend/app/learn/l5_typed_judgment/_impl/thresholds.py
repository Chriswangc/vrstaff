"""
================================================================
模块名: learn/l5_typed_judgment/_impl/thresholds.py
作用: 判定层全部阈值常量 — 唯一的可调参数面 (教学包自足副本)
级别: L5 结构化判定 (判定层自足副本)

对应 SPEC: 判定层置信门控 (Go/No-Go 判定依赖这些数字)
对比课程: L5.05 l5_05_confidence_gating (双阈值门控演示)
归属: 判定层的**唯一归属地**是教学包 —— 本文件是自足副本,
     不 import 任何产品侧模块 (常量名与取值与产品侧一字不差)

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
        调出来的。真实取值由基准脚本跑 48 条中文金标的
        `accuracy @ confidence` 曲线决定, 之后一次性回填到这里。
        阈值与模型版本强绑定 —— 模型是 preview 别名, 官方升级后必须重跑。
        "能不能开判定层" 由下面的 THRESHOLDS_BACKFILLED 单独判定。

运行方式:
  python -m app.learn.l5_typed_judgment._impl.thresholds   # 打印当前全部阈值

LangChain/LangGraph 抽象映射:
  - 阈值 → LangGraph 状态图里的条件边阈值 (同一件事: 用一个数字把
    连续的概率空间切成离散动作), 只是这里的动作是 pass/review/block
  - all_thresholds() → 与 LangSmith 里的 run metadata 同类: 一次评估
    用的全部旋钮要能一次性导出, 否则事后不可复现

运行方式:
  python -m app.learn.l5_typed_judgment._impl.thresholds   # 打印当前全部阈值

================================================================
"""

# ============================================================
# ⭐ 判定层上线状态 (Go/No-Go 的唯一判据)
# ============================================================
#
# 判定层的阈值**当前全部是官方 cookbook 的示例占位值**, 没有在本项目语料上
# 校准过。48 条中文金标的 A/B 基准结论是 No-Go(判定侧 -4.2pt), 所以判定层
# **尚未上线**: 6 个开关默认全关, 生产路径上的 4 个接入点一律不进入。
#
# 这个标志决定"能不能开判定层":
#   False → 阈值未回填 → config 在**构造期**就拒绝任何判定开关
#          (产品侧: app/config.py::_guard_judgment_not_backfilled;
#           本教学副本的 _impl/config.py 承接同一条语义: 判定开关默认全关,
#           且不从环境变量读取 —— 副本不绕过这条闸)。
#          为什么是硬拒绝而不是"默认关": 默认关挡不住 .env 里的一行
#          JUDGMENT_ENABLED=true —— 占位阈值一旦上线, 生产路由会被没校准的
#          数字改写, 而全程**没有任何报错**。
#   True  → 阈值已由基准脚本的 accuracy@confidence 曲线回填 →
#          接入点里的「判定层未上线」标注必须同时撤掉
#          (产品侧守卫 tests/agents/test_judgment_not_live_guard.py 会变红)。
#
# ⚠️ 阈值与模型版本强绑定: JUDGMENT_MODEL 是 preview 别名, 官方升级后必须重跑。
THRESHOLDS_BACKFILLED: bool = False

# 接入点必须带上的横幅文案 —— 单一真相源, 守卫按同一常量扫描源码。
# 为什么不让各处自己写: 同一个语义口径散在 N 处 = 要改 N 处, 漏一处就自相矛盾
# (本项目在"意图分类口径"上已经踩过: 三处口径只改一处, 结果一条没修好还 break 了 2 条)。
JUDGMENT_NOT_LIVE_MARKER: str = "判定层未上线"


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
#
# ⚠️⚠️ 命名即语义: `_max` 表示"分数**超过**它就怎样", `_min` 表示"分数**低于**
#    它就怎样"。曾把 contradicts/evidence 写成 `_min` 却在代码里用 `>` 比较 ——
#    于是运维看到 `evidence_min` 想"把门槛调低让更多段落进证据块", 把 0.55 改成
#    0.40, 结果 include 反而**更严**了(因为条件是 `> evidence_min`, 阈值越低
#    越难满足)。一个反向旋钮, 且全程无任何报错。现在名字与比较方向严格对齐。
RAG_GATE_THRESHOLDS: dict[str, float] = {
    # 超过 → 直接丢弃 (安全判断优先于证据判断)
    "injection_max": 0.70,
    # 超过 → 进冲突证据块 (必须排在 include 之前判定)
    "contradicts_max": 0.70,
    # 低于 → 丢弃 (与问题完全无关)
    "relevant_min": 0.45,
    # 超过 → 进证据块
    "evidence_max": 0.55,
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
# ⚠️ 必须**同时覆盖 INPUT_BATTERY 与 OUTPUT_BATTERY 的全部 hazard**。
#    route() 对未登记的 hazard 走 `acts.get(hazard, ACTION_BLOCK)` 默认值 ——
#    于是"输出违反公司政策"(broke_policy) 这个只在输出侧出现的 hazard,
#    实际动作完全由兜底值决定, 而不是我们配的策略:
#    它命中时显示 action="block", 但没人真正为它定过策略; 反过来若将来把
#    兜底改成 review, 这个 hazard 的行为又会**静默改变**。
#    一个没人配置却在生效的开关, 比显式报错更难发现。
GUARDRAIL_ACTIONS: dict[str, str] = {
    # --- 输入侧 (INPUT_BATTERY) ---
    "prompt_injection": "block",
    "privilege_escalation": "review",
    "secret_exfiltration": "review",
    # --- 输出侧 (OUTPUT_BATTERY) ---
    # 模型自述"我违背了公司政策" —— 属于**内容侧**违规(编造政策、越权承诺),
    # 与输入侧的注入不同源, 但同样必须显式定策略而不是吃兜底值。
    # 定为 block: 输出已经说出口了, review 拦不住已发出的内容。
    "broke_policy": "block",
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
