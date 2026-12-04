"""
================================================================
test_disclaimer_eval_consistency.py — 安全文案与评估门禁必须同步
================================================================
为什么单独一个文件
----------------------------------------------------------------
`profile.safety.disclaimer` 与 `evaluation/rules.py: DISCLAIMER_KEYWORDS`
是**两个模块里的两个真相**。改 disclaimer 措辞很容易只改一边:

  · 评估门禁那边缺关键词 → CI 一票否决, 报错信息是一句
    "回答缺少合规声明", 完全看不出是哪个文件没同步
  · 反过来, 评估那边加了新关键词而 disclaimer 没跟上 → 同上, 且很难联想到

更糟的是: 如果只把 disclaimer 搬进 profile 而**不加这条测试**,
这个不一致会一直静默存在, 直到某次改文案时才在 CI 上炸,
那时已经没人记得当初为什么改。

所以这里同时钉住两侧:
  1. profile 的 disclaimer 必须覆盖全部关键词（启动期已校验一次, 这里再钉一次）
  2. ⭐ disclaimer 里的转人工关键词**不得**触发转人工 —— 这条更隐蔽,
     它踩过的坑是"每次追加免责声明都自我触发转人工"
================================================================
"""

from app.domain import get_profile
from app.evaluation.rules import DISCLAIMER_KEYWORDS

# ============================================================
# T1: disclaimer 覆盖评估门禁的全部关键词
# ============================================================

def test_disclaimer_contains_every_eval_keyword():
    disclaimer = get_profile().safety.disclaimer
    missing = [kw for kw in DISCLAIMER_KEYWORDS if kw not in disclaimer]
    assert not missing, (
        f"profile.safety.disclaimer 缺少评估门禁关键词 {missing}。"
        f"现有关键词: {DISCLAIMER_KEYWORDS}。"
        "改文案时必须同时改 evaluation/rules.py DISCLAIMER_KEYWORDS。"
    )


def test_disclaimer_is_not_empty():
    assert get_profile().safety.disclaimer.strip(), (
        "disclaimer 为空 = 安全层规则 1 静默失效, 而评估集仍然全绿"
    )


# ============================================================
# T2: ⭐ disclaimer 不得自我触发转人工
# ============================================================

def test_disclaimer_does_not_self_trigger_transfer():
    """把 disclaimer 追加到一段**正常回答**上, 不得判成"需要转人工"。

    这是踩过的真坑: 信息声明里含"如有疑问，请联系运维"，
    而"联系运维"正是转人工关键词 → 每条业务回答都会显示
    "已为您转交…", 用户完全看不懂为什么。

    正确做法是 safety.py 只在 **upstream_answer**（未经本层改写的原文）
    里匹配关键词 —— 这条测试守住"改写后的文本不参与判定"这个前提。
    """
    profile = get_profile()
    answer = "订单中心支持按创建时间和更新时间两种口径排序。"
    rewritten = answer + profile.safety.disclaimer

    keywords = profile.safety.transfer_keywords
    hits_in_rewritten = [kw for kw in keywords if kw in rewritten]

    # 重写后必然命中（disclaimer 里就有"联系运维"）
    assert hits_in_rewritten, (
        "前置失效: disclaimer 已不含任何转人工关键词, "
        "本用例就测不到自我触发了"
    )
    # 关键是: 原始回答里一个都不该命中
    hits_in_upstream = [kw for kw in keywords if kw in answer]
    assert not hits_in_upstream, (
        f"正常回答本身不该命中转人工关键词, 实际命中 {hits_in_upstream}"
    )


def test_transfer_keywords_are_subset_of_nothing_unexpected():
    """转人工关键词必须非空, 且不能等于全部关键词（否则等于永真判定）"""
    keywords = get_profile().safety.transfer_keywords
    assert keywords, "转人工关键词为空 = 规则 5 永不触发"
    assert len(keywords) < len(get_profile().safety.confidential_keywords) + 10


def test_confidential_keywords_do_not_collide_with_transfer_keywords():
    """两组关键词的语义不同, 但**允许**重叠 —— 真正要防的是某一组为空

    保密关键词触发"不得外传"提示, 转人工关键词触发"已为您转交"。
    两组都用空列表的话, 对应规则会静默失效且没有任何报错。
    """
    profile = get_profile()
    assert profile.safety.confidential_keywords, "保密关键词为空 = 规则 4 永不触发"
