"""
================================================================
模块名: app/evaluation/task_metrics.py
作用: 任务形态的 L2(计划相似度) / L3(任务完成度)
级别: 数字员工重构 P1-2
对应 SPEC: 重构计划 §2.7 评估层重写
对应测试: tests/evaluation/test_task_metrics.py

设计思路:
  1. ⭐ 为什么**新增**而不是**替换** L2/L3 的文本指标?
     → 那 48 条 Q&A 黄金集在 Q12 已定为 it_support 的回归基线。删掉意图
       准确率/实体F1/关键词覆盖等于把基线扔掉。两种形态断言的对象不同
       (答案文本 vs 任务账本), 都要留。
  2. ⭐⭐ 为什么计划相似度用**集合**而不是序列相似度(LCS)?
     → 计划步骤的**顺序不该影响得分**: 员工可能先建单再查预算, 也可能
       反过来, 两者做的是同一件事。顺序敏感会把"换了个顺序的好计划"
       判成坏计划, 于是实现方开始迎合黄金集里那一种顺序 —— 那是过拟合,
       不是评估。集合+F1 同时还天然处理了重复步骤。
  3. 为什么完成度要区分"未达成"与"无法判定"?
     → "业务库查不到"和"业务库里确认为 False"是完全不同的两件事, 混起来
       会把排查引向错误方向: 前者要去查观测链路, 后者要去查业务逻辑。
  4. 为什么不可判定项**不**计入分数分母?
     → 分数回答"已知的那些标准满足了没有"。把没观测到的算失败, 会让
       观测链路一不完整分数就全线塌掉, 久而久之没人再看这个数。
       但 completed 仍要求**无未观测项** —— 宣称"完成"必须有全量依据。
================================================================
"""

from __future__ import annotations

import re


def _norm(step: str) -> str:
    """归一化一个计划步骤: 去空白 + 转小写。

    人写的步骤与机器生成的大小写/空格常不一致, 不该因此失分。
    """
    return re.sub(r"\s+", "", str(step or "")).lower()


def plan_similarity(predicted: list[str], expected: list[str]) -> float:
    """计划相似度: 步骤集合的 F1(精确率与召回率等权)。

    Args:
        predicted: 员工实际给出的计划步骤。
        expected: 黄金用例声明的计划步骤。

    Returns:
        0.0 ~ 1.0。expected 为空时返回 1.0(没有可比的计划, 不判错)。
    """
    p = {_norm(s) for s in (predicted or []) if _norm(s)}
    e = {_norm(s) for s in (expected or []) if _norm(s)}
    if not e:
        return 1.0
    if not p:
        return 0.0
    hit = len(p & e)
    if not hit:
        return 0.0
    precision = hit / len(p)
    recall = hit / len(e)
    return round(2 * precision * recall / (precision + recall), 4)


def task_completion(
    *, criteria: list[str], observed: dict[str, bool]
) -> dict:
    """任务完成度: 逐条判定验收标准。

    Args:
        criteria: 验收标准列表(自然语言, 来自任务/用例声明)。
        observed: 每条标准是否被观测为满足。**缺键 = 没观测到**,
                  不等于 False。

    Returns:
        {completed, score, met, unmet, unverifiable}
        - completed: 全部标准**已观测且**满足才为 True
        - score:     只在"已观测"的那些标准上算满足率
    """
    met: list[str] = []
    unmet: list[str] = []
    unverifiable: list[str] = []
    for c in criteria or []:
        if c not in (observed or {}):
            unverifiable.append(c)
        elif observed[c]:
            met.append(c)
        else:
            unmet.append(c)

    verifiable = len(met) + len(unmet)
    score = (len(met) / verifiable) if verifiable else 1.0
    return {
        "completed": not unmet and not unverifiable,
        "score": round(score, 4),
        "met": met,
        "unmet": unmet,
        "unverifiable": unverifiable,
    }


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys

    problems: list[str] = []
    if plan_similarity(["a", "b"], ["a", "b"]) != 1.0:
        problems.append("完全一致不是 1.0")
    if plan_similarity(["a", "b", "c", "d"], ["a", "b"]) >= 1.0:
        problems.append("多做步骤未被扣分")
    if plan_similarity(["查制度", "建单"], ["建单", "查制度"]) != plan_similarity(
        ["查制度", "建单"], ["查制度", "建单"]
    ):
        problems.append("顺序影响了得分")
    if plan_similarity(["x"], []) != 1.0:
        problems.append("空黄金计划未判满分")

    r = task_completion(criteria=["a", "b"], observed={"a": True, "b": False})
    if r["completed"] or r["unmet"] != ["b"]:
        problems.append("未达成项判定错误")
    r2 = task_completion(criteria=["a", "b"], observed={"a": True})
    if r2["completed"] or r2["unverifiable"] != ["b"] or r2["score"] != 1.0:
        problems.append("不可判定项处理错误")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: 计划相似度(集合/F1/顺序无关) 与 任务完成度(未达成 vs 不可判定) 符合预期")
