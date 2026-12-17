"""
================================================================
测试: 动作风险闸门（ActionBus 的纯逻辑内核）
================================================================
Slice 1 of the "企业智能员工" refactor. 这是**动作总线**承重墙的第一块砖:
一个不碰 I/O 的纯函数模块, 回答两个问题 ——

  1. 这个动作有多危险?        normalize_risk()
  2. 现在允许执行吗?          evaluate()

为什么先写它, 而不是先写"能建工单的工具":
  闸门必须在**第一个写工具存在之前**就位。顺序反了, 新工具会带着
  "先跑起来再说" 的假设落地, 之后再补分级就会漏 —— 而漏掉的那些
  永远不会有人回来查。这跟 permitted_doc_ids 漏传是同一种病:
  失败方向站在宽松那一侧, 而且**不报错**。

本文件守的不变量 (违反任一即失败):

  I1  未声明 / 非法 / 非字符串的 risk 声明 → 一律按 DESTRUCTIVE 处理。
      缺省必须站在**最严格**一侧: 新加 MCP server 忘了写 risk 字段,
      表现必须是"全部动作被拦", 而不是"全部放行"。
  I2  EXTERNAL / DESTRUCTIVE 无审批记录 → 拒绝执行。
  I3  自审批 (approved_by == requested_by) → 拒绝执行。
  I4  READ / WRITE 无需审批, 且合法声明确实能通过 ——
      白名单不能把正常路径也拦了, 否则员工寸步难行, 团队就会去改闸门。
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ============================================================
# 1. I1 —— 缺省落在最严格档 (这是整个模块存在的理由)
# ============================================================


class TestNormalizeRiskDefaultsToStrictest:
    def test_missing_declaration_is_destructive(self):
        """extensions.config 里没写 risk 字段 → 配置漏了 → 拦死"""
        from app.agent.actions.risk import RiskLevel, normalize_risk

        assert normalize_risk(None) is RiskLevel.DESTRUCTIVE

    def test_empty_string_is_destructive(self):
        from app.agent.actions.risk import RiskLevel, normalize_risk

        assert normalize_risk("") is RiskLevel.DESTRUCTIVE

    def test_unknown_level_name_is_destructive(self):
        """新增档位时旧配置写不出合法值 —— 不能当 READ 放行"""
        from app.agent.actions.risk import RiskLevel, normalize_risk

        assert normalize_risk("SUPER_SAFE") is RiskLevel.DESTRUCTIVE

    def test_garbage_types_do_not_raise(self):
        """类型错误的配置项不能让整个动作总线崩掉。

        回归风险点: 若实现写成 `declared in _KNOWN` 而 _KNOWN 是 frozenset,
        传 list/dict 会抛 TypeError(unhashable) —— 一个类型错误的配置
        就能让全部工具加载失败。这里逐个类型钉死。
        """
        from app.agent.actions.risk import RiskLevel, normalize_risk

        for junk in ([], ["READ"], {}, {"risk": "READ"}, 0, 1, True, object()):
            assert normalize_risk(junk) is RiskLevel.DESTRUCTIVE, (
                f"非字符串/未知的 risk 声明 {junk!r} 必须降级为 DESTRUCTIVE, "
                "既不能放行, 也不能抛异常拖垮整个工具加载"
            )

    def test_case_and_whitespace_variants_are_normalized(self):
        """配置是人手写的 JSON, 大小写和空格都不该改变安全语义"""
        from app.agent.actions.risk import RiskLevel, normalize_risk

        assert normalize_risk("  destructive  ") is RiskLevel.DESTRUCTIVE
        assert normalize_risk("DESTRUCTIVE") is RiskLevel.DESTRUCTIVE
        assert normalize_risk("read") is RiskLevel.READ

    def test_declared_levels_pass_through(self):
        """I4: 白名单不能把正常路径也拦了"""
        from app.agent.actions.risk import RiskLevel, normalize_risk

        for name in ("READ", "WRITE", "EXTERNAL", "DESTRUCTIVE"):
            assert normalize_risk(name) is RiskLevel(name)


# ============================================================
# 2. I2 / I3 —— 执行判定
# ============================================================


class TestEvaluate:
    def test_read_needs_no_approval(self):
        from app.agent.actions.risk import RiskLevel, evaluate

        d = evaluate(RiskLevel.READ, has_approval=False, approved_by=None, requested_by="u1")
        assert d.allowed is True, f"只读动作被拦了: {d.reason}"

    def test_write_needs_no_approval(self):
        """可逆写自动放行 —— 但理由要说清, 出事时要能从审计里读懂"""
        from app.agent.actions.risk import RiskLevel, evaluate

        d = evaluate(RiskLevel.WRITE, has_approval=False, approved_by=None, requested_by="u1")
        assert d.allowed is True, f"可逆写动作被拦了: {d.reason}"

    def test_external_without_approval_is_denied(self):
        """I2: 外部副作用必须有审批记录, 不能靠"我觉得没事"放行"""
        from app.agent.actions.risk import RiskLevel, evaluate

        d = evaluate(RiskLevel.EXTERNAL, has_approval=False, approved_by=None, requested_by="u1")
        assert d.allowed is False
        assert d.reason, "拒绝必须带原因 —— 审批中心要显示给人看"

    def test_destructive_without_approval_is_denied(self):
        from app.agent.actions.risk import RiskLevel, evaluate

        d = evaluate(RiskLevel.DESTRUCTIVE, has_approval=False, approved_by=None, requested_by="u1")
        assert d.allowed is False

    def test_external_with_approval_is_allowed(self):
        from app.agent.actions.risk import RiskLevel, evaluate

        d = evaluate(RiskLevel.EXTERNAL, has_approval=True, approved_by="boss", requested_by="u1")
        assert d.allowed is True, f"已审批的外部动作仍被拦: {d.reason}"

    def test_destructive_with_approval_is_allowed(self):
        from app.agent.actions.risk import RiskLevel, evaluate

        d = evaluate(
            RiskLevel.DESTRUCTIVE, has_approval=True, approved_by="boss", requested_by="u1"
        )
        assert d.allowed is True, f"已审批的不可逆动作仍被拦: {d.reason}"

    def test_self_approval_is_denied(self):
        """I3: requested_by == approved_by 说明没人真的批过。

        单租户演示场景下这是最容易被绕过的洞 —— 员工用发起人 token
        调 approve 接口就"自己批了自己"。判定放在**纯函数层**而不是 API 层,
        这样任何调用路径(API / 定时任务 / 测试)都逃不掉。
        """
        from app.agent.actions.risk import RiskLevel, evaluate

        d = evaluate(RiskLevel.EXTERNAL, has_approval=True, approved_by="u1", requested_by="u1")
        assert d.allowed is False, "自审批竟然通过了 —— 审批形同虚设"

    def test_decision_carries_effective_level(self):
        """决策对象要带回实际生效的风险档, 审计表才能落对值。

        缺了这一项, 会出现"库里记 DESTRUCTIVE、闸门按 READ 放行"的情况,
        事后审计完全看不出发生过什么。
        """
        from app.agent.actions.risk import evaluate

        d = evaluate(None, has_approval=False, approved_by=None, requested_by="u1")
        assert d.level is not None, "决策没带回降级后的风险档 —— 审计会记成未声明"
        assert d.level.value == "DESTRUCTIVE"


# ============================================================
# 3. 纯函数性质 —— 同一输入永远同一输出
# ============================================================


class TestGateIsDeterministic:
    def test_repeated_calls_agree(self):
        """闸门不能有隐式状态/时间依赖, 否则事后无法复现一次放行决策"""
        from app.agent.actions.risk import evaluate

        args = {"level": None, "has_approval": True, "approved_by": "boss", "requested_by": "u1"}
        first = evaluate(**args)
        for _ in range(5):
            again = evaluate(**args)
            assert again.allowed == first.allowed
            assert again.level is first.level
