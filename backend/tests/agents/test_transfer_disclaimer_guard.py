"""守卫: 转人工(短路)路径也必须带合规声明。

背景 (2026-10-21, 黄金集全量实跑发现):
    48 条黄金集实跑的 CI 门禁输出:

        合规声明覆盖率: 95.8%   ← 48 条里 2 条缺
        意图准确率:     77.1%

    缺的正是**转人工**用例。根因不在文案, 在**拓扑**:

        profile 里 transfer 意图的 short_circuit = "answer_fusion",
        route_after_intent 因此**直接**进融合节点 —— 整层绕过了
        safety_compliance。而 handoff_text 里**不含** 4 个合规关键词中的
        任何一个, 所以这份对外文案一条声明都没有。

    ⚠️ 这与 AGENTS.md 写的「所有业务路径强制收敛 safety_compliance
    (红线, 不可绕过)」矛盾 —— 短路路径恰好绕过了。
    闲聊(general) 不受影响: 它的 short_circuit 是 general_conversation,
    而那个节点**有边**通向 safety_compliance。

⭐ 修复放在"产出对外答案"的那一层(fusion), 而不是"改造拓扑让 transfer
  也过 safety": 转人工恰恰没有业务 agent 产出答案, 硬造一个只会让链路
  更绕; 而合规声明是"每一条对外答案都要带"的东西, 在产出处补才是它的
  正确位置。

⭐ 本守卫同时钉住"不重复加": safety 层已经加过的答案, fusion 不能再加一遍
  (两遍声明会让答案变得又长又怪, 且说明两层职责没分清)。
"""

from __future__ import annotations

import pytest
from app.domain.spec import REQUIRED_DISCLAIMER_KEYWORDS


def _state(**over):
    base = {
        "agent_outputs": {},
        "safety_checks": {},
        "intent": "transfer",
        "dispatch_log": [],
        "degradations": [],
    }
    base.update(over)
    return base


def _has_disclaimer(text: str) -> bool:
    return any(k in text for k in REQUIRED_DISCLAIMER_KEYWORDS)


class TestTransferPathHasDisclaimer:
    def test_transfer_answer_contains_disclaimer(self):
        """⭐ 转人工的对外答案必须带合规声明"""
        from app.agents.fusion import AnswerFusionAgent

        out = AnswerFusionAgent()(_state())
        final = (out.get("agent_outputs") or {}).get("final", "")
        assert final, "转人工没有产出任何答案"
        assert _has_disclaimer(final), (
            f"转人工答案里没有合规声明: {final!r}。"
            "短路路径绕过了 safety 层, 合规声明必须由产出答案的 fusion 补上"
        )

    def test_disclaimer_comes_from_profile(self):
        """声明文本取自 profile (唯一真相源) —— 不在这里硬编码第二份"""
        from app.agents.fusion import AnswerFusionAgent
        from app.domain.loader import get_profile

        out = AnswerFusionAgent()(_state())
        final = (out.get("agent_outputs") or {}).get("final", "")
        assert get_profile().safety.disclaimer in final, (
            "转人工答案里的声明不是 profile 那份 —— 出现了第二份真相源"
        )

    def test_handoff_text_alone_has_no_disclaimer(self):
        """⚠️ 记录这个事实: 短路路径确实绕过了 safety

        这条断言看着"奇怪", 但它正是**问题存在**的证据:
        profile 的 handoff_text 本身不含合规关键词, 所以合规声明
        只能由产出答案的那一层补 —— 断言它含声明, 就等于把修复点钉死了。
        """
        from app.domain.loader import get_profile

        handoff = get_profile().transfer.handoff_text
        assert not _has_disclaimer(handoff), (
            "handoff_text 里已经有合规声明了 —— "
            "那 fusion 里的补偿逻辑可能是多余的, 请重新评估"
        )

    def test_not_added_twice_when_safety_already_added(self):
        """⭐ 不重复叠加声明

        ⚠️ 注意 transfer 路径上 `disclaimer_added` **恒为 False** ——
           短路路径根本没经过 safety 层, 没人写这个标志。
           所以这条守的是一个**防御性分支**: 万一将来 transfer 也过 safety,
           fusion 不能再补一遍(两遍声明既长又怪, 且说明两层职责没分清)。

        因此断言的是"至多一份", 而不是"恰好一份":
        标志为 True 时答案是 0 份(fusion 没补), 为 False 时是 1 份。
        """
        from app.agents.fusion import AnswerFusionAgent
        from app.domain.loader import get_profile

        disclaimer = get_profile().safety.disclaimer
        out = AnswerFusionAgent()(_state(safety_checks={"disclaimer_added": True}))
        final = (out.get("agent_outputs") or {}).get("final", "")
        assert final.count(disclaimer) <= 1, (
            f"声明出现了 {final.count(disclaimer)} 次 —— 重复叠加"
        )

    def test_transfer_route_indeed_skips_safety(self):
        """⭐ 记录拓扑事实: transfer 意图的 short_circuit 绕过了安全层

        若哪天 profile 改成让 transfer 也过 safety, 这条会红 ——
        那时 fusion 里的补偿逻辑就该撤掉(而不是两处都留着)。
        """
        from app.domain.loader import get_profile

        spec = get_profile().intent("transfer")
        assert spec is not None
        assert spec.short_circuit == "answer_fusion", (
            f"transfer 的 short_circuit 变成了 {spec.short_circuit!r} —— "
            "若它现在会过 safety_compliance, fusion 里的补偿就该撤掉"
        )

    def test_general_path_is_not_affected(self):
        """闲聊路径本来就走 safety(有边), 不受这条补偿影响"""
        from app.domain.loader import get_profile

        spec = get_profile().intent("general")
        assert spec is not None
        assert spec.short_circuit == "general_conversation", (
            "general 的短路目标变了 —— 若它不再通向 safety, "
            "闲聊路径也会缺合规声明, 需要单独处理"
        )


class TestDisclaimerKeywordCoverage:
    @pytest.mark.parametrize("keyword", list(REQUIRED_DISCLAIMER_KEYWORDS))
    def test_profile_disclaimer_covers_each_keyword(self, keyword):
        """profile 的声明必须覆盖**每一个**关键词

        ⚠️ 检查逻辑是"命中任一关键词即通过", 所以一份只含 1 个关键词的
        声明也能让所有用例通过 —— 但 CI 门禁的口径是"合规声明覆盖率",
        语义上应该是**完整**的声明。这里守住"每个关键词都在"。
        """
        from app.domain.loader import get_profile

        assert keyword in get_profile().safety.disclaimer, (
            f"profile 的免责声明不含关键词 {keyword!r}"
        )
