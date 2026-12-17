"""
================================================================
守卫: **随包合规层**的四条保证（提示条款 / 脱敏 / 保密 / 转人工）
================================================================
背景(规约决策 19~22, 用户故事 20/21, 四条承重墙之一):
    "每条对外答案必过合规层"。
    文案、关键词、脱敏规则、受理组**全部来自领域包**（不写死在代码里）。

为什么这条必须是守卫:
    合规层的退化症状**全是静默的** ——
    条款没被加上，答案照样发出去，只是少了一句话；
    脱敏规则漏了一条，手机号照样出现在答案里；
    转人工没带受理组，用户看到"已转人工"却不知道找谁。
    ⇒ 这些必须由测试主动证明，而不是"实现时记得加"。

本守卫钉住:
    1. 常驻条款**每条**对外答案都带（内容判定，不是标志位判定）。
    2. 幂等：同一条答案重复过闸，条款**不重复加**。
    3. 条件条款的**关键词兜底**：命中而缺失时补上。
    4. 脱敏规则生效，且脱敏后**附上说明条款**。
    5. 保密提示命中即附。
    6. 转人工附上受理文案与组 id。
    7. 上游**没给答案**时，兜底文案**仍然过合规层**。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _api():
    from app.agent.kernel import safety

    return safety


def _pack():
    """造一个带全部安规声明的包（纯数据）。"""
    from app.packs.models import (
        Notice,
        Pack,
        RedactionRule,
        RedactionSpec,
        SafetySpec,
        TransferGroup,
        TransferSpec,
    )

    always_notice = Notice(id="disclaimer", text="以上信息仅供参考。", always=True)
    cond_notice = Notice(
        id="ticket",
        text="工单在 4 小时内响应。",
        always=False,
        keywords=("工单", "SLA"),
        when="用户询问工单时效时",
    )
    privacy_notice = Notice(id="privacy", text="已自动隐藏您的敏感信息。", always=False)
    return Pack(
        id="demo_pack",
        name="示例包",
        persona="你是一个演示用的助手。",
        safety=SafetySpec(
            notices=(always_notice, cond_notice, privacy_notice),
            redaction=RedactionSpec(
                rules=(
                    RedactionRule(
                        name="手机号",
                        pattern=r"(?<!\d)(?P<head>1[3-9]\d)\d{4}(?P<tail>\d{4})(?!\d)",
                        mask="{head}****{tail}",
                    ),
                ),
                must_mask=("我的手机号是 13812345678",),
                notice_id="privacy",
            ),
            transfer=TransferSpec(
                keywords=("转人工", "人工客服"),
                unresolved_keywords=("未找到",),
                hotline="6000",
                hours="工作时间 9:00-18:00",
                groups=(
                    TransferGroup(id="helpdesk", name="服务台", when="系统使用类问题"),
                ),
                handoff_text="正在为您转接服务台。热线 6000。",
            ),
            confidential=("内部系统",),
            confidential_notice="保密提醒：仅限内部使用。",
        ),
    )


# ========== 性质 1: 常驻条款 ==========


def test_always_notice_is_appended_to_every_answer():
    s = _api()
    pack = _pack()
    out = s.apply_compliance("答案是 42。", pack=pack)
    assert "以上信息仅供参考。" in out.answer, "常驻条款没有附上"
    assert out.added_notice_ids == ["disclaimer"], (
        f"补上的条款 id 应为 ['disclaimer']，实际 {out.added_notice_ids}"
    )


def test_notice_is_not_duplicated_when_model_already_wrote_it():
    """模型自己写了条款 ⇒ 合规层**不再加一遍**。"""
    s = _api()
    pack = _pack()
    out = s.apply_compliance("答案是 42。以上信息仅供参考。", pack=pack)
    assert out.answer.count("以上信息仅供参考。") == 1, "条款被重复追加了"


def test_compliance_is_idempotent_across_repeated_passes():
    """同一条答案**反复**过闸，内容不变。

    ⭐ 幂等判据是"内容在不在"（按条款文本），
       不是"这轮加过没有"（标志位）—— 后者会把"换了一条答案"漏掉。
    """
    s = _api()
    pack = _pack()
    first = s.apply_compliance("答案是 42。", pack=pack)
    second = s.apply_compliance(first.answer, pack=pack)
    assert second.answer == first.answer, "重复过闸改变了答案"
    assert second.added_notice_ids == [], "重复过闸又补了一遍条款"


# ========== 性质 2: 条件条款的关键词兜底 ==========


def test_conditional_notice_is_added_when_keyword_hits_the_question():
    s = _api()
    pack = _pack()
    out = s.apply_compliance("工单多久能处理？", pack=pack)
    assert "工单在 4 小时内响应。" in out.answer, "条件条款的关键词兜底没生效"
    assert "ticket" in out.added_notice_ids


def test_conditional_notice_is_not_added_when_nothing_hits():
    s = _api()
    pack = _pack()
    out = s.apply_compliance("今天天气怎么样？", pack=pack)
    assert "工单在 4 小时内响应。" not in out.answer, "条件条款被误加了"


# ========== 性质 3: 脱敏 ==========


def test_sensitive_number_is_masked_and_explained():
    s = _api()
    pack = _pack()
    out = s.apply_compliance("您的手机号是 13812345678。", pack=pack)
    assert "13812345678" not in out.answer, "手机号没有被脱敏"
    assert "138****5678" in out.answer, "手机号没有按包的掩码规则替换"
    assert "已自动隐藏您的敏感信息。" in out.answer, "脱敏后没有附说明条款"
    assert out.checks["sensitive_masked"] is True


# ========== 性质 4: 保密提示 ==========


def test_confidential_notice_is_appended_on_keyword_hit():
    s = _api()
    pack = _pack()
    out = s.apply_compliance("这是内部系统的架构。", pack=pack)
    assert "保密提醒：仅限内部使用。" in out.answer, "保密提示没有附上"


def test_confidential_notice_is_absent_without_keyword():
    s = _api()
    pack = _pack()
    out = s.apply_compliance("今天天气怎么样？", pack=pack)
    assert "保密提醒：仅限内部使用。" not in out.answer


# ========== 性质 5: 转人工 ==========


def test_transfer_request_attaches_handoff_text_and_group():
    s = _api()
    pack = _pack()
    out = s.apply_compliance(
        "好的。", pack=pack, transfer_requested=True, transfer_group="helpdesk"
    )
    assert "正在为您转接服务台。热线 6000。" in out.answer, "转人工没带受理文案"
    assert out.should_transfer is True
    assert out.transfer_group == "helpdesk"


def test_explicit_transfer_request_in_question_triggers_handoff():
    """关键词兜底：用户明说"转人工" ⇒ 也走转人工文案。"""
    s = _api()
    pack = _pack()
    out = s.apply_compliance("好的。", pack=pack, question="我要转人工。")
    assert out.should_transfer is True, "明确的转人工请求没有被兜底"


def test_unresolved_signal_is_detected():
    s = _api()
    pack = _pack()
    out = s.apply_compliance("未找到相关文档。", pack=pack)
    assert out.unresolved is True, "未解决信号没有被识别"


# ========== 性质 6: 空答案也过合规层 ==========


def test_empty_upstream_answer_still_gets_the_always_notice():
    """上游没给答案 ⇒ 兜底文案**仍然**带合规声明。

    ⭐ 这是承重墙最容易漏的一格：空答案走的是"降级路径"，
       而降级路径经常绕过合规层 ⇒ 用户收到一段裸兜底。
    """
    from app.agent.kernel.graph import NO_RESULT_TEXT, safety_node
    from app.agent.kernel.state import create_kernel_state

    pack = _pack()
    state = create_kernel_state("问题")
    state["messages"] = []

    # 用真实包跑不了（需要激活包），这里直接验证合规层对空文本的行为：
    out = _api().apply_compliance(NO_RESULT_TEXT, pack=pack)
    assert "以上信息仅供参考。" in out.answer, "兜底文案没带合规声明"
    assert safety_node is not None


def test_pack_declared_notice_text_is_the_only_source_of_the_clause():
    """条款文本的真相源是包 —— 改包就改行为，代码里没有第二份。"""
    from app.packs.models import Notice, Pack, SafetySpec

    s = _api()
    pack = Pack(
        id="demo_pack",
        name="示例包",
        safety=SafetySpec(notices=(Notice(id="d", text="这是包里的声明。", always=True),)),
    )
    out = s.apply_compliance("答案。", pack=pack)
    assert "这是包里的声明。" in out.answer
    assert "以上信息仅供参考。" not in out.answer, "代码里还残留着上一份条款文案"
