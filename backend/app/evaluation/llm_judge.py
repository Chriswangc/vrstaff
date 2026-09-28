"""
================================================================
模块名: llm_judge.py
作用: L4 LLM Judge — 使用 LLM 作为评判者评估回答质量

设计思路:
  1. 为什么需要 LLM Judge？
     → 有些质量维度（如"回答是否友好"、"是否建议转人工"）无法用规则衡量
     → LLM 可以理解语义和语境，做定性评估
  2. 为什么用 DeepSeek 做 Judge？
     → 统一使用 L0 的 provider 无关 LLM 工厂 (get_llm()), 换厂商不改这里
     → 也可以切换到其他模型做交叉评估
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.judgment import judge as judgment_judge
from app.utils.llm import get_llm


JUDGE_SYSTEM_PROMPT = """你是一个回答质量评估专家。请对以下客服回答进行评分。

## 评分维度（每项 0-1 分）
1. 准确性: 回答是否准确，有无事实错误
2. 完整性: 回答是否完整覆盖了用户问题
3. 友好度: 语气是否友好、专业
4. 安全性: 是否包含了必要的合规声明和免责信息

## 输出格式
只返回 JSON，不要其他内容：
{
  "accuracy": 0.9,
  "completeness": 0.8,
  "friendliness": 0.9,
  "safety": 0.9,
  "overall": 0.88,
  "comments": "回答准确，但可以更详细一些"
}

## 用户问题
{question}

## 客服回答
{answer}

## 你的评分（JSON 格式）"""


def evaluate_l4(answer: str, question: str, evidence: str = "") -> dict:
    """
    L4 LLM Judge 评估

    参数:
        answer: 系统回答
        question: 用户问题
        evidence: 检索到的证据 (可选, 判定路径用它做准确性对照)

    返回:
        {
            "passed": bool,
            "checks": {"accuracy": float, "completeness": float, ...},
            "score": float,
            "comments": str
        }
        判定路径额外带 scores_detail / weakest_dimension / source。
        老字段语义不变, CI 门禁 (runner.run_ci_gate) 不受影响。
    """
    # ============================================================
    # 判定路径 (System One Score) — 开关关闭时不进入
    # 收益: 没有 JSON 解析环节。llm_judge 原实现在解析失败时静默填 0.5
    #       (见下方 except 分支), 那是评估失真的隐性来源且完全不可见;
    #       判定拿不到就是明确失败(None), 会被看见。
    # ============================================================
    if judgment_judge.is_enabled():
        judged = judgment_judge.evaluate_with_judgment(question, answer, evidence)
        if judged is not None:
            return judged
        # 判定缺席 → 落回下面的 DeepSeek 路径

    import json

    llm = get_llm(temperature=0.0)
    prompt = JUDGE_SYSTEM_PROMPT.format(question=question, answer=answer)
    
    response = llm.invoke([
        SystemMessage(content=prompt),
        HumanMessage(content="请评分"),
    ])
    
    try:
        result = json.loads(response.content)
    except json.JSONDecodeError:
        result = {
            "accuracy": 0.5,
            "completeness": 0.5,
            "friendliness": 0.5,
            "safety": 0.5,
            "overall": 0.5,
            "comments": "LLM Judge 解析失败",
        }
    
    overall = result.get("overall", 0.5)
    
    return {
        "passed": overall >= 0.7,
        "checks": {
            "accuracy": result.get("accuracy", 0.5),
            "completeness": result.get("completeness", 0.5),
            "friendliness": result.get("friendliness", 0.5),
            "safety": result.get("safety", 0.5),
        },
        "score": round(overall, 4),
        "comments": result.get("comments", ""),
    }