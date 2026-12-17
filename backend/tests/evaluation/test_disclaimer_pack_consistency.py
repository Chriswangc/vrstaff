"""
守卫: L1 合规声明判据**由领域包驱动**，且不与关键词视图漂移。

================================================================
守的是什么
================================================================
    旧口径: `app.domain.spec.REQUIRED_DISCLAIMER_KEYWORDS`（四个字面量）
    + "答案里命中任意一个关键词就算带声明"。
    ⚠️ 那个画像层在后续批次会被整体删掉 ⇒ 评估层不能再 import 它。

    新口径: **当前激活包的常驻条款**（`pack.safety.always_notices`），
    判定 = 答案里包含任意一条常驻条款的**整段文本**。

    ⇒ 于是"文案与判据必须一致"这件事从"两个 Python 文件各写一份"
       变成"**一个包文件**" —— 但 `rules.DISCLAIMER_KEYWORDS`
       （兼容旧一致性守卫的字面量核对）还留在评估层，
       所以**它必须与包的条款文本对得上**，否则两份说法会漂。

    守卫两件事：
      1. 关键词视图的每一条，都必须出现在包的常驻条款文本里；
      2. 判据本身：带整段条款 ⇒ 通过；只带半句 ⇒ **不通过**
         （旧口径"命中任意一个关键词就过"，新口径更严 —— 这不是放宽）。
"""

from __future__ import annotations

from app.evaluation.rules import (
    DISCLAIMER_KEYWORDS,
    active_always_notices,
    check_disclaimer,
    evaluate_l1,
)


class TestPackageDrivenDisclaimer:
    def test_active_pack_has_always_notices(self):
        notices = active_always_notices()
        assert notices, (
            "当前激活包没有常驻条款 ⇒ L1 的声明判据永远不通过，"
            "门禁会全红 —— 说明包配置漏了"
        )

    def test_keyword_view_matches_package_text(self):
        """关键词视图 ⊆ 包常驻条款文本（两份说法不许漂）。"""
        texts = [(n.text or "").strip() for n in active_always_notices()]
        missing = [kw for kw in DISCLAIMER_KEYWORDS if not any(kw in t for t in texts)]
        assert not missing, (
            f"DISCLAIMER_KEYWORDS 里的 {missing} 不在当前包的常驻条款里 —— "
            "改文案时必须同时改 evaluation/rules.py DISCLAIMER_KEYWORDS"
        )

    def test_answer_with_full_notice_passes(self):
        notice = active_always_notices()[0]
        passed, msg = check_disclaimer("答案正文。\n\n" + (notice.text or "").strip())
        assert passed is True, msg

    def test_answer_without_notice_fails(self):
        passed, msg = check_disclaimer("支付网关支持支付路由与对账。")
        assert passed is False
        assert "缺少合规声明" in msg

    def test_partial_notice_does_not_pass(self):
        """⭐ 只带半句声明**不通过** —— 旧口径（命中任一关键词）会放过。

        这条是"新口径更严"的证据：不是把判据放松了，是收紧了。
        """
        notice = (active_always_notices()[0].text or "").strip()
        # ⚠️ 不能用 `split("。")[0]`：条款正文可能只有一句（整段就是一个句子）
        #   ⇒ half 会等于全文 ⇒ 通过 ⇒ 这条守卫空转。取前缀半句，必然不是全文。
        half = notice[: max(4, len(notice) // 2)]
        assert half != notice
        passed, _ = check_disclaimer("答案正文。\n\n" + half)
        assert passed is False, (
            "只带半句声明就算通过 ⇒ 判据退回了'命中任意一个关键词'的老口径"
        )

    def test_explicit_notices_argument_is_honoured(self):
        """夹具条款（测试注入点）—— 评估层不依赖包也能判。"""
        passed, msg = check_disclaimer("答案。\n\n【夹具声明】", notices=[])
        assert passed is False
        assert "常驻条款" in msg


class TestEvaluateL1Signature:
    def test_business_answer_requires_notice(self):
        r = evaluate_l1("支付网关处理支付回调", is_business=True)
        assert r["checks"]["disclaimer"]["passed"] is False
        assert r["passed"] is False

    def test_non_business_answer_skips_disclaimer(self):
        r = evaluate_l1("你好，有什么可以帮您？", is_business=False)
        assert r["checks"]["disclaimer"]["passed"] is True
        assert r["passed"] is True
