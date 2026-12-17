"""
================================================================
test_disclaimer_eval_consistency.py — 安全文案与评估门禁必须同步
================================================================
为什么单独一个文件
----------------------------------------------------------------
`pack.safety.notices`（常驻条款）与 `evaluation/rules.py: DISCLAIMER_KEYWORDS`
是**两个模块里的两个真相**。改声明措辞很容易只改一边:

  · 评估门禁那边缺关键词 → CI 一票否决, 报错信息是一句
    "回答缺少合规声明", 完全看不出是哪个文件没同步
  · 反过来, 评估那边加了新关键词而声明没跟上 → 同上, 且很难联想到

更糟的是: 如果只把声明搬进包里而**不加这条测试**,
这个不一致会一直静默存在, 直到某次改文案时才在 CI 上炸,
那时已经没人记得当初为什么改。

所以这里同时钉住两侧:
  1. 声明文案必须覆盖全部关键词（启动期已校验一次, 这里再钉一次）
  2. ⭐⭐⭐ 声明**不得自我触发**转人工 / 不得把自己判成"未解决" ——
     这条更隐蔽, 它踩过的坑是"每次追加免责声明都自我触发转人工"
     与"每条正常答案都被记成未解决"。

切片 1 迁移说明 (2026-12-06):
  真相源从 `app.domain`（Python 画像）换成**领域包**（`app/packs/`）：
    · `profile.safety.disclaimer` → `pack.safety.always_notices` 的文本
    · `profile.safety.transfer_keywords` → `pack.safety.transfer.keywords`
    · `profile.safety.confidential_keywords` → `pack.safety.confidential`
  ⭐ 旧口径是"改写后的文本不参与判定"（源码形态检查）；
    新内核把这条落成了**行为**：合规层只拿**问题**匹配转人工关键词，
    只拿**加条款之前的上游正文**判"未解决"
    （`app/agent/kernel/safety.py::apply_compliance`）。
    ⇒ 这里改成**行为断言**（跑一次合规层看结果），比源码形态检查更强。
================================================================
"""

from app.evaluation.rules import DISCLAIMER_KEYWORDS, active_always_notices


def _pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _notice_texts() -> list[str]:
    return [(n.text or "").strip() for n in active_always_notices()]


# ============================================================
# T1: 声明覆盖评估门禁的全部关键词
# ============================================================


def test_disclaimer_contains_every_eval_keyword():
    texts = _notice_texts()
    missing = [kw for kw in DISCLAIMER_KEYWORDS if not any(kw in t for t in texts)]
    assert not missing, (
        f"当前包的常驻声明缺少评估门禁关键词 {missing}。"
        f"现有关键词: {DISCLAIMER_KEYWORDS}。"
        "改文案时必须同时改 evaluation/rules.py DISCLAIMER_KEYWORDS。"
    )


def test_disclaimer_is_not_empty():
    texts = _notice_texts()
    assert texts, (
        "当前包没有常驻声明 = 安全层规则 1 静默失效, 而评估集仍然全绿"
    )
    assert all(t for t in texts), "常驻声明里有空文本 —— 等于声明缺失"


# ============================================================
# T2: ⭐⭐⭐ 声明不得自我触发转人工 / 不得把自己判成"未解决"
# ============================================================


def _pack_with_notice_keyword(keyword: str):
    """把 keyword 塞进常驻条款文案的**包副本**（让"声明自我触发"被真跑到）。

    ⚠️ S4：`equipment_ops` 的常驻条款文案里不含任何转人工/未解决关键词
      ⇒ 在真实包上「声明自我触发」这条路径根本走不到（前置不成立）。
      这里用 `dataclasses.replace` 合成一份只改条款文案的副本，行为断言
      仍打在真实合规层 `apply_compliance` 上 ⇒ 合规层若退回"拿加条款后的
      文本判定"，这两条会立刻红。
    """
    from dataclasses import replace

    pack = _pack()
    notices = list(pack.safety.notices)
    idx = next((i for i, n in enumerate(notices) if n.always), 0)
    target = notices[idx]
    # 把关键词并进原条款正文（幂等：已含就不重复拼）
    new_text = target.text if keyword in target.text else f"{target.text.strip()}（{keyword}）"
    notices[idx] = replace(target, text=new_text)
    safety = replace(pack.safety, notices=tuple(notices))
    return replace(pack, safety=safety)


def test_disclaimer_does_not_self_trigger_transfer():
    """⭐⭐⭐ 把声明追加到一段**正常回答**上, 不得判成"需要转人工"。

    这是踩过的真坑: 信息声明里含"如有疑问，请联系运维"，
    而"联系运维"正是转人工关键词 → 每条业务回答都会显示
    "已为您转交…", 用户完全看不懂为什么。

    新内核的落点: 合规层只拿 **question** 匹配转人工关键词
    （`app/agent/kernel/safety.py` 第 6 步）⇒ 答案里的声明不参与判定。
    """
    from app.agent.kernel.safety import apply_compliance

    base = _pack()
    keywords = base.safety.transfer.keywords
    assert keywords, "转人工关键词为空 —— 本用例测不到自我触发"
    # 前置: 声明里**确实**含有转人工关键词（合成副本注入）—— 否则测不到自我触发
    pack = _pack_with_notice_keyword(keywords[0])
    answer = "订单中心支持按创建时间和更新时间两种口径排序。"
    result = apply_compliance(answer, pack=pack, question="订单中心怎么排序？")

    # 关键: 合规层补上了声明, 但**没有**因此判成转人工
    assert result.answer != answer, "声明没有被追加 —— 前置失效"
    assert keywords[0] in result.answer, "声明里应含转人工关键词（前置失效）"
    assert result.should_transfer is False, (
        f"合规层把带声明的答案判成了转人工 —— 声明自我触发了 "
        f"(命中关键词 {keywords[0]!r})"
    )
    assert result.checks.get("should_transfer") is False


def test_disclaimer_does_not_make_every_answer_unresolved():
    """⭐⭐⭐ 声明不得让**每条**正常答案都变成"本轮未解决"。

    同一个包的 `unresolved_keywords` 里也有"联系运维"（声明原文里的词）⇒
    先加声明再判未解决 ⇒ 连续未解决计数只增不减 ⇒ 转人工阈值形同虚设。

    新内核的落点: "未解决"只看**加条款之前的上游正文**。
    """
    from app.agent.kernel.safety import apply_compliance

    base = _pack()
    unresolved_kw = base.safety.transfer.unresolved_keywords
    assert unresolved_kw, "未解决关键词为空 —— 本用例测不到自我判未解决"
    # 前置: 声明里确实含有未解决关键词（合成副本注入）
    pack = _pack_with_notice_keyword(unresolved_kw[0])
    answer = "订单中心支持按创建时间和更新时间两种口径排序。"
    result = apply_compliance(answer, pack=pack, question="订单中心怎么排序？")

    assert result.answer != answer, "声明没有被追加 —— 前置失效"
    assert unresolved_kw[0] in result.answer, "声明里应含未解决关键词（前置失效）"
    assert result.unresolved is False, (
        f"合规层把带声明的答案判成了「未解决」(命中 {unresolved_kw[0]!r}) —— "
        "连续未解决计数会只增不减, 转人工阈值形同虚设"
    )


def test_upstream_answer_with_unresolved_keyword_is_still_flagged():
    """⭐ 反向自检: 答案**自己**说没答上来时, 必须仍然判成"未解决"。

    少了这条, 上一条可能是因为"根本没人判未解决"而绿。
    """
    from app.agent.kernel.safety import apply_compliance

    pack = _pack()
    assert pack.safety.transfer.unresolved_keywords, (
        "未解决关键词为空 = 未解决判定永不触发"
    )
    keyword = pack.safety.transfer.unresolved_keywords[0]
    answer = f"我暂时{keyword}这个问题。"
    result = apply_compliance(answer, pack=pack, question="订单中心怎么排序？")
    assert result.unresolved is True, (
        f"答案里明写了「{keyword}」却没判成未解决 —— 未解决判定整个失效了"
    )


# ============================================================
# T3: 关键词组不得为空（空组 = 规则永不触发）
# ============================================================


def test_transfer_keywords_are_not_empty():
    """转人工关键词必须非空, 且不能等于全部关键词（否则等于永真判定）"""
    pack = _pack()
    keywords = pack.safety.transfer.keywords
    assert keywords, "转人工关键词为空 = 规则 5 永不触发"
    assert len(keywords) < len(pack.safety.confidential) + 10


def test_confidential_keywords_are_not_empty():
    """两组关键词的语义不同, 但**允许**重叠 —— 真正要防的是某一组为空

    保密关键词触发"不得外传"提示, 转人工关键词触发"已为您转交"。
    两组都用空列表的话, 对应规则会静默失效且没有任何报错。
    """
    pack = _pack()
    assert pack.safety.confidential, "保密关键词为空 = 规则 4 永不触发"
    assert pack.safety.confidential_notice.strip(), (
        "保密关键词非空但没有配套提示文案 ⇒ 命中了也什么都不说"
    )
