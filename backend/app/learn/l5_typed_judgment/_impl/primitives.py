"""
================================================================
模块名: learn/l5_typed_judgment/_impl/primitives.py
作用: System One 三种判定原语的构造器 — Choice / Noul / Score
级别: L0 工业基线 (判定层公共词汇表)

对应 SPEC: System One 协议 question 类型
对比课程: L5.01 (Choice) / L5.02 (Noul) / L5.03 (Score)

设计思路:
  1. 为什么用构造器函数而不是裸 dict 字面量?
     → 裸 dict 会让 "type"/"criteria" 的拼写错误在运行时才炸, 而且 criteria
        在 choice 是 map、score 是 list, 很容易写混。构造器把形状固定下来,
        错误在构造时就暴露。
  2. 为什么 instructions 要求写完整语义, 不依赖 qid?
     → qid 只给代码用, **不发给模型**。instructions 才是模型唯一看到的东西。
        所以 "intent" 这个 qid 毫无帮助, 必须写 "判断这条消息的主要意图"。
  3. 为什么每个构造器都支持 structured instructions?
     → 当 state 是结构化对象、问题要引用其中某个字段时, 用 backtick 路径
        (`ticket.messages[0].text`) 指向它, 比把整个 state 塞进 instructions
        清楚得多, 也省 token。

LangChain/LangGraph 抽象映射:
  - Choice → langchain 的 with_structured_output + Literal;
    判定模型额外多给 probabilities 与 confidence —— 那是置信门控的关键输入
  - Noul / Score → 没有直接对应的 LangChain 原语, 它们是判定模型特有的
    question 类型 (官方 System One 协议)

运行方式:
  python -m app.learn.l5_typed_judgment._impl.primitives   # 打印原语常量

================================================================
"""

from typing import Any

# choice 选项数上限 / score 等级数下限 (官方接口限制)
MAX_CHOICE_OPTIONS = 255
MIN_SCORE_LEVELS = 2
# 官方建议: score 用 3-7 级且每级可清晰区分; 单请求问题数 <= 16
RECOMMENDED_MAX_QUESTIONS = 16


def Noul(
    instructions: str | dict,
    *,
    true: str | None = None,
    false: str | None = None,
) -> dict:
    """
    是否判断 — 返回 P(yes), 0=否 1=是。**无 confidence 字段**。

    适合"概率本身就是有用信号"的场景: 是否在索要退款、是否含 PII、
    是否是 jailbreak。用于叠加多个独立条件的规则 ("任何一条严重违规")。
    """
    q: dict[str, Any] = {"type": "noul", "instructions": instructions}
    if true is not None or false is not None:
        q["criteria"] = {}
        if true is not None:
            q["criteria"]["true"] = true
        if false is not None:
            q["criteria"]["false"] = false
    return q


def Choice(instructions: str | dict, criteria: dict[str, str]) -> dict:
    """
    多选一 — 返回 choice / probabilities / confidence。

    适合答案落在一个已知闭集: 工单派给哪个团队、文档分类、语言识别。
    criteria 必须给全量选项; 闭集可能覆盖不全时补一个 other 兜底。
    """
    if not criteria:
        raise ValueError("Choice 的 criteria 不能为空")
    if len(criteria) > MAX_CHOICE_OPTIONS:
        raise ValueError(f"Choice 选项数 {len(criteria)} 超过上限 {MAX_CHOICE_OPTIONS}")
    return {"type": "choice", "instructions": instructions, "criteria": dict(criteria)}


def Score(instructions: str | dict, criteria: list[str]) -> dict:
    """
    有序量表 — 返回 score / legend / probabilities / confidence。

    适合答案落在一条你能写出每一级含义的光谱上: bug 严重度、客户挫败度、
    回答质量分维。score 是概率加权期望, **可落在两级之间** (如 1.43)。

    ⚠️ 不要用它替代 Noul: "这个候选人强不强" 需要先定义"强", 否则
    一个 0.5 只说明是/否各半, 不代表"中等水平"。
    """
    if len(criteria) < MIN_SCORE_LEVELS:
        raise ValueError(f"Score 至少需要 {MIN_SCORE_LEVELS} 级, 当前 {len(criteria)}")
    if len(criteria) > MAX_CHOICE_OPTIONS:
        raise ValueError(f"Score 等级数 {len(criteria)} 超过上限 {MAX_CHOICE_OPTIONS}")
    return {"type": "score", "instructions": instructions, "criteria": list(criteria)}
