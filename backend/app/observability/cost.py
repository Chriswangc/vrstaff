"""
================================================================
模块名: app/observability/cost.py
作用: LLM 成本的**定价策略** —— token 数 → 金额（纯函数，无 I/O）
================================================================
设计思路:
  1. ⭐ 为什么把"算钱"从 tracer 里拆出来:
     tracer.py 回答的是"**发生了什么**"(谁调用了模型、花了多少 token、多久),
     cost.py 回答的是"**这值多少钱**"(纯定价策略)。
     混在一起的结果是: 改一次单价要去动采集器, 而采集器还兼着
     "数据库不可用时静默降级"这类与定价无关的容错 —— 改价时很容易
     顺手破坏降级路径。拆开后两边的失败模式互不干扰。

  2. ⭐ 唯一真相源: 单价只从 config 读, **前端不许自己算**。
     写死在前端 = 两份真相源: 改了后端单价, 大盘还显示旧价,
     而且没有任何报错(前端只是显示了另一个数字, 看不出"过期")。

  3. ⭐ "没配价"与"真没花钱"在数据上完全一样(都是 0)。
     所以必须显式带 `priced` 标志 —— 前端据此显示"未配置单价",
     **绝不显示 ¥0.00**(那是在撒谎: 0.00 读起来是"免费")。
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import settings

# 计价单位: 每 100 万 token
TOKENS_PER_MILLION = 1_000_000


@dataclass(frozen=True)
class PriceConfig:
    """当前生效的单价配置（从 config 读，冻结后传）"""

    currency: str
    input_price_per_million: float
    output_price_per_million: float

    @property
    def priced(self) -> bool:
        """是否**完整**配置了单价。

        ⚠️ 口径: 必须**两个方向都 > 0** 才算 priced。
           只配输入价时, 输出 token 的成本算 0 → 总额是残缺的,
           而残缺的金额比"没配价"更危险: 它看起来像有一份价目表,
           用户会拿它做预算, 却漏算了一半。
           "显示未配置单价"是可接受的降级, "显示一个偏低的金额"不是。
        """
        return self.input_price_per_million > 0 and self.output_price_per_million > 0

    def to_dict(self) -> dict:
        return {
            "currency": self.currency,
            "priced": self.priced,
            "input_price_per_million": self.input_price_per_million,
            "output_price_per_million": self.output_price_per_million,
        }


def price_config() -> PriceConfig:
    """从 config 读当前单价。缺省值一律按 0 处理（= 未配置）。"""
    return PriceConfig(
        currency=getattr(settings, "LLM_PRICE_CURRENCY", "CNY"),
        input_price_per_million=float(settings.LLM_INPUT_PRICE_PER_MILLION or 0.0),
        output_price_per_million=float(settings.LLM_OUTPUT_PRICE_PER_MILLION or 0.0),
    )


def estimate_cost(
    tokens_in: int | None,
    tokens_out: int | None,
    prices: PriceConfig | None = None,
) -> float:
    """按单价把 token 数换算成金额。

    ⚠️ 未配价时返回 0.0 —— 调用方**必须**同时看 `priced` 标志,
       不能把这个 0 当成"没花钱"。见 PriceConfig.priced。
    """
    p = prices or price_config()
    if not p.priced:
        return 0.0
    tin = max(0, int(tokens_in or 0))
    tout = max(0, int(tokens_out or 0))
    return round(
        tin / TOKENS_PER_MILLION * p.input_price_per_million
        + tout / TOKENS_PER_MILLION * p.output_price_per_million,
        6,
    )


def cost_summary(
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    prices: PriceConfig | None = None,
) -> dict:
    """成本估算块（前端 LlmCostSummary 契约）。

    ⚠️ 这个 dict 是**前端唯一的数据来源** —— 前端不许自己乘单价。
    """
    p = prices or price_config()
    return {
        **p.to_dict(),
        "estimated_total": estimate_cost(tokens_in, tokens_out, p),
    }
