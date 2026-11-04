"""
守卫: 安全层的 4 条规则必须**逐条答案**生效, 而不是**逐轮次**生效。

================================================================
背景 (2026-10-21, 黄金集第二轮实跑发现)
================================================================
    回环 supervisor (方案 D1) 允许"这一轮答得不好时**再来一跳**",
    第二跳由**另一个 agent** 产出**新答案**。而安全层的规则此前用
    **整轮次标志** 判断"要不要追加":

        第 1 跳: knowledge 产出答案 A → 追加免责声明 → disclaimer_added=True
        第 2 跳: business 产出答案 B (新的) → 标志已是 True → **跳过追加**
        fusion : business 在 fusion_priority 里排在 knowledge 前面
                 → 最终对外答案就是 B → **B 一条免责声明都没有**

    ⭐ 症状极具误导性:
      · 常规单跳路径**全绿** —— 缺陷只在回环路径上出现
      · CI 门禁的合规声明覆盖率**偶发**掉到 89.6%(而不是稳定掉),
        看起来像"模型不稳定", 实际上取决于第二跳选了谁
      · "安全层是强制收敛红线, 不可绕过"这句话在回环路径上是**假的**

    根因: **标志的作用域错了** —— 标志是"整轮次"的, 而答案是"按跳"的。
    修法: 规则改成**内容幂等** —— 判断"这条答案里有没有这段文本",
          而不是"这一轮加过没有":
          · 同一条答案重复过安全层 → 不重复追加 (幂等, 原文的意图)
          · 换了一条答案           → 照常追加 (不漏, 这才是红线的要求)

================================================================
守的到底是什么
================================================================
    不是"某个字符串出现了几次", 而是**对外答案**的契约:
    **fusion 实际会选中并发给用户的那条答案, 必须自带全部安全声明。**
    所以断言都落在"fusion 选中的那条"上, 而不是落在某个内部标志上。
"""

from __future__ import annotations

import pytest

# ============================================================
# 构造回环两跳的 state
# ============================================================

# ⚠️ 答案文本**刻意避开** profile 的转人工关键词
#   (联系运维 / 建议联系 / 无法解决 / 未找到) —— 否则安全层会判定
#   "本轮未解决"并追加转人工提示, 让本守卫测的变量被污染。
_HOP1_ANSWER = "限流阈值默认 1000 QPS, 高优先级商户可申请 2000 TPS[1]。"
_HOP2_ANSWER = "订单支付流程为: 创建订单 → 支付网关下单 → 回调确认 → 状态推进[3]。"
_CLAIM_ANSWER = "工单提交入口在内部工单系统, 填写问题描述与影响范围即可。"
_CONFIDENTIAL_ANSWER = "生产环境部署拓扑分为接入层与业务层两段, 密钥由配置中心托管。"
_CONFIDENTIAL_ANSWER_2 = "数据库配置由配置中心统一下发, 生产环境的连接串不落在代码里。"
_UNRESOLVED_ANSWER = "这个故障我无法解决, 请联系运维处理。"
_UNRESOLVED_ANSWER_2 = "这一项我无法解决, 请联系运维复核。"


def _dispatch_log_for_two_hops() -> list[dict]:
    """两跳的调度轨迹 (第 1 跳 knowledge → 升级 → 第 2 跳 business)。"""
    return [
        {"hop": 1, "type": "dispatch", "decision": "knowledge_agent",
         "output_key": "knowledge", "source": "llm"},
        {"hop": 1, "type": "escalation", "escalate": True,
         "reason": "no_citation_with_evidence", "signals": {}},
        {"hop": 2, "type": "dispatch", "decision": "business_agent",
         "output_key": "business", "source": "llm"},
    ]


def _state(*, outputs: dict, intent: str = "business",
           safety_checks: dict | None = None, two_hops: bool = False):
    from app.graph.state import create_initial_state

    st = create_initial_state(user_message="测试问题")
    st["intent"] = intent
    st["agent_outputs"] = dict(outputs)
    st["safety_checks"] = dict(safety_checks or {})
    if two_hops:
        st["dispatch_log"] = _dispatch_log_for_two_hops()
    return st


@pytest.fixture
def safety():
    from app.agents.safety import SafetyComplianceAgent

    return SafetyComplianceAgent()


# ============================================================
# 核心: 第二跳的新答案必须自带声明
# ============================================================

class TestSecondHopNewAnswer:
    def test_new_higher_priority_answer_gets_disclaimer(self, safety):
        """⭐ 核心缺陷: 第 2 跳产出的**新**答案必须带免责声明。

        复现路径 (纯函数, 不需要 LLM):
          第 1 跳 knowledge 产出答案 → 安全层追加声明 → 标志置 True
          第 2 跳 business 产出**新**答案 → 标志已是 True → 旧实现跳过追加
        """
        from app.agents.safety import DISCLAIMER

        # --- 第 1 跳 ---
        st1 = _state(outputs={"knowledge": _HOP1_ANSWER}, intent="knowledge")
        out1 = safety(st1)
        hop1_answer = out1["agent_outputs"]["knowledge"]
        assert DISCLAIMER in hop1_answer, "第 1 跳的答案应当带免责声明"
        assert out1["safety_checks"].get("disclaimer_added") is True

        # --- 第 2 跳: 另一个 agent 产出新答案 ---
        st2 = _state(
            outputs={"knowledge": hop1_answer, "business": _HOP2_ANSWER},
            intent="business",
            safety_checks=out1["safety_checks"],
            two_hops=True,
        )
        out2 = safety(st2)

        assert DISCLAIMER in out2["agent_outputs"]["business"], (
            "第 2 跳的新答案**没有**免责声明 —— "
            "disclaimer_added 是整轮次标志, 而答案是按跳的"
        )

    def test_fusion_winner_carries_disclaimer(self, safety):
        """⭐ 语义断言: **fusion 实际选中并发给用户的那条**必须带声明。

        ⭐ 为什么不断言标志、而断言"选中的那条":
          标志是内部实现, 改实现就会红 —— 那是**测实现**不是测契约。
          "用户看到的那条答案有没有声明"才是对外契约, 也是 CI 门禁
          (L1 合规声明覆盖率)真正检查的东西。
        """
        from app.agents.fusion import select_primary
        from app.agents.safety import DISCLAIMER

        st1 = _state(outputs={"knowledge": _HOP1_ANSWER}, intent="knowledge")
        out1 = safety(st1)

        st2 = _state(
            outputs={
                "knowledge": out1["agent_outputs"]["knowledge"],
                "business": _HOP2_ANSWER,
            },
            intent="business",
            safety_checks=out1["safety_checks"],
            two_hops=True,
        )
        out2 = safety(st2)

        key, answer = select_primary(out2["agent_outputs"])
        assert key == "business", f"预期 fusion 选中 business, 实际 {key!r}"
        assert DISCLAIMER in answer, (
            "fusion 选中的最终答案没有免责声明 —— "
            "这条就是用户看到的内容"
        )

    def test_same_answer_is_not_duplicated(self, safety):
        """同一条答案重复过安全层 → 不重复追加 (内容幂等)。"""
        from app.agents.safety import DISCLAIMER

        st = _state(outputs={"knowledge": _HOP1_ANSWER}, intent="knowledge")
        out1 = safety(st)
        once = out1["agent_outputs"]["knowledge"]

        st2 = _state(
            outputs={"knowledge": once},
            intent="knowledge",
            safety_checks=out1["safety_checks"],
        )
        out2 = safety(st2)
        twice = out2["agent_outputs"]["knowledge"]

        assert twice.count(DISCLAIMER) == 1, (
            f"同一条答案被追加了 {twice.count(DISCLAIMER)} 次声明 —— "
            "幂等性被破坏"
        )

    def test_rules_apply_to_the_answer_fusion_picks(self, safety):
        """⭐ 记录一条容易踩空的语义: 安全层只处理 **fusion 会选中那条**。

        原因: safety 与 fusion 用的是**同一个**优先级链 (select_primary),
        所以第 2 跳写进**低优先级**键的答案既不会被 safety 改写,
        也不会被 fusion 选中 —— 它整体被丢弃。

        ⭐ 为什么值得钉住: 这不是 bug, 但它决定了"回环有没有白跑":
        若第 2 跳的键排在第 1 跳之后, 这一跳对最终答案毫无贡献。
        守它是为了让"回环白跑"这件事**有据可查**, 而不是靠猜。
        """
        from app.agents.fusion import select_primary
        from app.agents.safety import DISCLAIMER

        # 第 1 跳写 business(优先级更高), 第 2 跳写 troubleshoot(优先级更低)
        st1 = _state(outputs={"business": _HOP1_ANSWER}, intent="business")
        out1 = safety(st1)

        st2 = _state(
            outputs={
                "business": out1["agent_outputs"]["business"],
                "troubleshoot": _HOP2_ANSWER,
            },
            intent="business",
            safety_checks=out1["safety_checks"],
            two_hops=True,
        )
        out2 = safety(st2)

        key, answer = select_primary(out2["agent_outputs"])
        assert key == "business"
        assert DISCLAIMER in answer, "最终答案必须带声明"
        # ⭐ 低优先级键上的第 2 跳答案**没有**被改写 —— 这就是"白跑"
        assert DISCLAIMER not in out2["agent_outputs"]["troubleshoot"], (
            "低优先级键上的答案也应当被改写 —— 若真这样, 说明语义变了, 需重新评估"
        )


# ============================================================
# 其余三条规则: 同样的作用域错误
# ============================================================

class TestOtherRulesAreAlsoPerAnswer:
    def test_claim_timeline_notice_reaches_new_answer(self, safety):
        """规则 2 (工单时效提示): 第 2 跳的新答案同样要带。"""
        from app.agents.safety import TICKET_TIMELINE_NOTICE

        st1 = _state(outputs={"claim": _CLAIM_ANSWER}, intent="claim")
        out1 = safety(st1)
        assert TICKET_TIMELINE_NOTICE in out1["agent_outputs"]["claim"]

        st2 = _state(
            outputs={
                "claim": out1["agent_outputs"]["claim"],
                "business": _HOP2_ANSWER,
            },
            intent="claim",
            safety_checks=out1["safety_checks"],
            two_hops=True,
        )
        out2 = safety(st2)
        assert TICKET_TIMELINE_NOTICE in out2["agent_outputs"]["business"], (
            "第 2 跳的新答案没有工单时效提示 —— 同一个作用域缺陷"
        )

    def test_confidential_notice_reaches_new_answer(self, safety):
        """规则 4 (保密提示): 触发条件是**答案内容**, 不是"这一轮加过没有"。

        ⚠️ 第 2 跳的答案**本身**也含保密关键词 —— 否则规则 4 根本不触发,
           断言会变成"没触发却期待被追加", 那是测试写错了, 不是产品有缺陷。
        """
        from app.agents.safety import CONFIDENTIAL_NOTICE

        st1 = _state(outputs={"knowledge": _CONFIDENTIAL_ANSWER}, intent="knowledge")
        out1 = safety(st1)
        assert CONFIDENTIAL_NOTICE in out1["agent_outputs"]["knowledge"], (
            "含'生产环境/部署拓扑/密钥'的答案应当触发保密提示"
        )

        st2 = _state(
            outputs={
                "knowledge": out1["agent_outputs"]["knowledge"],
                "business": _CONFIDENTIAL_ANSWER_2,
            },
            intent="business",
            safety_checks=out1["safety_checks"],
            two_hops=True,
        )
        out2 = safety(st2)
        assert CONFIDENTIAL_NOTICE in out2["agent_outputs"]["business"], (
            "第 2 跳的新答案没有保密提示 —— 同一个作用域缺陷"
        )

    def test_transfer_hint_reaches_new_answer(self, safety):
        """转人工提示: 同样必须落在**这条答案**上, 而不是"这一轮"。

        ⚠️ 第 2 跳的答案**本身**也命中转人工关键词 —— 否则本轮根本
           不判定"未解决", 自然没有提示可加。
        """
        from app.agents.safety import build_transfer_hint

        # 上游答案含转人工关键词 → 本轮判定为"未解决"
        st1 = _state(outputs={"troubleshoot": _UNRESOLVED_ANSWER}, intent="troubleshoot")
        out1 = safety(st1)
        hint = build_transfer_hint("troubleshoot")
        assert hint in out1["agent_outputs"]["troubleshoot"], (
            "含转人工关键词的上游答案应当被追加转人工提示"
        )

        st2 = _state(
            outputs={
                "troubleshoot": out1["agent_outputs"]["troubleshoot"],
                "business": _UNRESOLVED_ANSWER_2,
            },
            intent="business",
            safety_checks=out1["safety_checks"],
            two_hops=True,
        )
        st2["unresolved_count"] = out1.get("unresolved_count", 0)
        out2 = safety(st2)
        # ⚠️ 转交组按**本轮 intent** 分流 (troubleshoot→技术支持 / claim→工单中心),
        #   所以第 2 跳(intent=business)的提示与第 1 跳不是同一段文本 ——
        #   断言要用**本轮**的提示, 否则会把"按 intent 分流"误判成缺陷。
        hop2_hint = build_transfer_hint("business")
        assert hop2_hint in out2["agent_outputs"]["business"], (
            "第 2 跳的新答案没有转人工提示 —— 同一个作用域缺陷"
        )

    def test_three_unresolved_rounds_reaches_new_answer(self, safety):
        """⭐ 另一条分支: "连续 3 轮未解决" → 转人工提示。

        ⚠️ 为什么单独守这一条: 转人工提示有**两条**触发路径
           (连续 N 轮未解决 / 本轮命中转人工关键词), 而两处的去重判定
           曾经都是整轮次标志。只守其中一条, 另一条照样会漏 ——
           而"哪一条在漏"取决于改动落在哪个分支上, 症状完全一样。
        """
        from app.agents.safety import build_transfer_hint

        # 上一轮已连续 2 轮未解决 → 本轮命中"连续 3 轮"
        st1 = _state(outputs={"troubleshoot": _UNRESOLVED_ANSWER}, intent="troubleshoot")
        st1["unresolved_count"] = 2
        out1 = safety(st1)
        assert out1["safety_checks"].get("should_transfer") is True, (
            "连续 3 轮未解决应当判定转人工"
        )
        assert build_transfer_hint("troubleshoot") in out1["agent_outputs"]["troubleshoot"]

        st2 = _state(
            outputs={
                "troubleshoot": out1["agent_outputs"]["troubleshoot"],
                "business": _UNRESOLVED_ANSWER_2,
            },
            intent="business",
            safety_checks=out1["safety_checks"],
            two_hops=True,
        )
        st2["unresolved_count"] = out1.get("unresolved_count", 0)
        out2 = safety(st2)
        assert build_transfer_hint("business") in out2["agent_outputs"]["business"], (
            "第 2 跳的新答案没有转人工提示 —— 同一个作用域缺陷"
        )


# ============================================================
# 防回退: 结构守卫 —— 不许把标志改回"整轮次"语义
# ============================================================

class TestNoRunScopedFlagSemantics:
    """⭐ 防回退: 4 条规则的追加动作必须由**内容判定**把门。

    ⚠️ 为什么用源码断言: 行为测试能抓住"漏加", 但抓不住
       "有人把 `DISCLAIMER not in answer` 改回 `not flag`"——
       那样行为测试会在**别的**用例上红, 症状指向错误的文件。
       这里直接把四条内容判定表达式钉死。
    """

    #: 每条规则对应的内容判定表达式 (追加动作的守卫)
    REQUIRED_CONTENT_GUARDS = (
        "DISCLAIMER not in answer",
        "TICKET_TIMELINE_NOTICE not in answer",
        "CONFIDENTIAL_NOTICE not in answer",
    )

    def test_all_rules_are_content_idempotent(self):
        import inspect

        from app.agents import safety as safety_mod

        src = inspect.getsource(safety_mod.SafetyComplianceAgent.__call__)
        missing = [g for g in self.REQUIRED_CONTENT_GUARDS if g not in src]
        assert not missing, (
            f"这些规则没有按答案内容判定是否已追加: {missing} —— "
            "标志是整轮次的, 答案是按跳的, 用标志把门必然漏"
        )

    def test_transfer_hint_is_content_idempotent(self):
        """转人工提示也必须按答案内容判定 (它同样会跨跳重复落到不同答案上)。"""
        import inspect

        from app.agents import safety as safety_mod

        src = inspect.getsource(safety_mod.SafetyComplianceAgent.__call__)
        assert "build_transfer_hint" in src, "转人工提示的来源被改掉了"
        # 追加转人工提示必须由内容判定把门
        assert "_hint not in answer" in src, (
            "转人工提示的追加没有内容判定 (_hint not in answer)"
        )

