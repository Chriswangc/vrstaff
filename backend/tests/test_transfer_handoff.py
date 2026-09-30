"""
================================================================
模块名: test_transfer_handoff.py
作用: 转人工 —— 角色不错位 / 转交后可执行 / 事件下发
级别: L0 单元测试
================================================================

用户报的真实问题 (3 个, 一起出现):

  界面显示「小助手」, 正文写「已为您转交给【知识管家】, 他会为您检索订单系统的
  详细配置示例, 请稍等」, 然后**没有下文** —— 对话像断掉一样。

根因: safety 层触发转人工时 intent 仍是 knowledge/business, 于是
  · role 显示的是"知识管家", 与"转交出去"语义冲突 (角色错位)
  · TRANSFER_HINT 只是静态一句提示, 不含任何可执行的下一步 (转交即断)
  · 后端没有 transfer 事件, 前端无从播转交动画 (无反馈)
"""

from app.agents.safety import (
    TRANSFER_HANDOFF,
    build_transfer_hint,
)


class TestTransferHintIsActionable:
    def test_contains_concrete_next_steps(self):
        """
        ⭐ 转交后"不知道该做什么"是本次最核心的体验问题:
        提示必须给出**可执行动作**, 而不是"请联系 IT 服务台"就结束。
        """
        hint = build_transfer_hint("knowledge")
        assert "6000" in hint, "应给出热线"
        assert "工单" in hint, "应给出工单入口"
        assert "响应" in hint or "联系" in hint, "应说明响应时限"

    def test_routes_to_target_group_by_intent(self):
        """
        ⭐ 统一转 IT 服务台会让用户"转了但还是找不到人" ——
        故障要找技术支持, 工单要找工单中心。
        """
        assert "技术支持" in build_transfer_hint("troubleshoot")
        assert "工单" in build_transfer_hint("claim")
        assert "业务" in build_transfer_hint("business")

    def test_unknown_intent_falls_back(self):
        assert TRANSFER_HANDOFF.get("nonexistent", TRANSFER_HANDOFF["general"])


class TestTransferPayload:
    def test_payload_shape(self):
        from app.api.chat import _transfer_payload

        p = _transfer_payload("troubleshoot", reason="系统无法直接解答该问题")
        assert p["type"] == "transfer"
        assert p["to_agent"], "必须有受理组"
        assert p["from_role"] == "IT工程师"
        assert p["reason"] == "系统无法直接解答该问题"
        assert p["hotline"] == "6000"

    def test_target_comes_from_safety_single_source(self):
        """
        ⚠️ 受理组名必须与正文里看到的完全一致。

        此前 chat.py 自带一张 TRANSFER_HANDOFF_TO 表, 与 safety 的
        TRANSFER_HANDOFF 漂移: 正文写"IT 服务台（技术支持）", 卡片显示
        "IT 服务台" —— 用户看到两个不同的受理组。加 intent 时也只改一张,
        另一张静默过期。现在只读 safety 的解析结果。
        """
        from app.agents.safety import TRANSFER_HANDOFF
        from app.api.chat import _transfer_payload

        for intent in ("knowledge", "business", "troubleshoot", "claim"):
            p = _transfer_payload(intent)
            assert p["to_agent"] == TRANSFER_HANDOFF[intent], (
                f"intent={intent} 的受理组与 safety 层不一致: "
                f"{p['to_agent']} != {TRANSFER_HANDOFF[intent]}"
            )

    def test_explicit_target_wins(self):
        """safety 层已解析出受理组时, 必须原样透传"""
        from app.api.chat import _transfer_payload

        p = _transfer_payload("knowledge", target="自定义受理组")
        assert p["to_agent"] == "自定义受理组"

    def test_general_intent_has_fallback(self):
        from app.api.chat import _transfer_payload

        p = _transfer_payload("")
        assert p["type"] == "transfer"
        assert p["to_agent"], "空 intent 也要有兜底受理组"


class TestStepPayloadCarriesTransferInfo:
    def test_safety_step_exposes_target_and_reason(self):
        """
        ⭐ _stream_response 靠 step_data 里的 transfer_target / transfer_reason
        组装前端卡片。这两个字段必须真的从 safety_checks 透出来, 否则
        reason 会退化成空字符串 —— 而转交卡片的价值恰恰在于告诉用户
        "为什么转、下一步做什么"。
        """
        from app.agents.safety import SafetyComplianceAgent
        from app.api.chat import _build_step_payload

        state = {
            "messages": [],
            "agent_outputs": {"knowledge": "这个我未找到相关信息"},
            "intent": "knowledge",
            "unresolved_count": 0,
        }
        safety_out = SafetyComplianceAgent()(state)
        step = _build_step_payload("safety_compliance", safety_out)

        assert step["transfer"] is True
        assert step["transfer_target"], "必须带受理组"
        assert step["transfer_reason"], "必须带触发原因, 不能为空"
        # 卡片显示的受理组 = 正文里的受理组
        assert step["transfer_target"] == safety_out["safety_checks"]["transfer_target"]


class TestRoleMapHasTransfer:
    def test_transfer_role_exists(self):
        """
        ⭐ 转人工时 role 必须切到"接线员" —— 之前只在 intent=transfer 时切,
        safety 触发的转人工不会切, 于是出现"角色显示知识管家却在转交"的错位。
        """
        from app.api.chat import ROLE_MAP

        assert "transfer" in ROLE_MAP
        assert ROLE_MAP["transfer"]["name"] == "接线员"


class TestSafetyTransferCheck:
    def _state(self, **kw):
        base = {
            "messages": [],
            "agent_outputs": {"knowledge": "这个我未找到相关信息"},
            "intent": "knowledge",
            "unresolved_count": 0,
        }
        base.update(kw)
        return base

    def test_keyword_triggers_transfer(self):
        from app.agents.safety import SafetyComplianceAgent

        out = SafetyComplianceAgent()(self._state())
        checks = out["safety_checks"]
        assert checks.get("should_transfer") is True
        assert "transfer_target" in checks, "应记录转给哪个组"
        assert checks.get("transfer_reason"), "应记录是哪条规则触发的"

    def test_unresolved_count_triggers_transfer(self):
        from app.agents.safety import SafetyComplianceAgent

        # ⭐ 必须是"上一轮已累计 2 + **本轮也没答上来**"这个真实形态。
        #   unresolved_count 由 safety 依据本轮回答结算, 不是外部输入;
        #   旧用例给的是 3 + 一个正常回答, 那是个生产中不存在的矛盾状态 ——
        #   而它恰恰把"连续 3 轮"这条曾经永远走不到的分支测绿了。
        out = SafetyComplianceAgent()(
            self._state(unresolved_count=2,
                        agent_outputs={"knowledge": "抱歉，我未找到相关的配置文档。"}))
        checks = out["safety_checks"]
        assert checks.get("should_transfer") is True
        assert "3" in checks.get("transfer_reason", ""), \
            "原因里应体现连续轮数, 否则用户看不出为什么被转走"

    def test_clean_answer_does_not_trigger(self):
        """
        ⭐ 回归: 规则 1 追加的 DISCLAIMER 含"如有疑问，请联系运维"，
        而"联系运维"正是转人工关键词 —— 未修前**每次追加免责声明都会
        自我触发转人工**, 于是正常答案也显示"已为您转交…"。
        """
        from app.agents.safety import DISCLAIMER, SafetyComplianceAgent

        assert "联系运维" in DISCLAIMER, "前置: 免责声明里确实含该关键词"

        out = SafetyComplianceAgent()(
            self._state(agent_outputs={"knowledge": "限流默认 1000 QPS 每租户"}))
        checks = out["safety_checks"]
        assert checks.get("disclaimer_added") is True, "免责声明应照常追加"
        assert not checks.get("should_transfer"), \
            "正常答案不应触发转人工 (曾因免责声明自我触发)"
        assert "transfer_target" not in checks
