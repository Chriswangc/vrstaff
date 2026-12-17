"""
================================================================
测试: 任务状态机
================================================================
Slice 4 of the "企业智能员工" refactor。

状态机是**纯函数**的一层: 它只回答"这一步合法吗", 不碰数据库。
落库由 repo.compare_and_set_status 做乐观并发仲裁。两者分开的原因:
合法性判定要能在没有 DB 的环境下被完整覆盖, 而并发仲裁必须交给数据库。

为什么值得单独一层: 审批、执行、验收三条路径都要迁移状态, 三处各写
一遍 if/else 必然漂移。而漂移的方向是危险的 —— 比如某条路径漏判
"终态还能迁出", 已完成的任务会被重新拉回执行。

本文件守的不变量:

  S1  转移表是**穷尽**的: 任何不在表里的 (from, to) 都非法。
      不靠"默认允许"兜底, 也不靠调用方自觉。
  S2  终态 (DONE / FAILED / CANCELLED) 不可迁出, 也不执行任何动作。
  S3  EXECUTING 下执行高风险动作必须已有审批; 没有审批就应当先把任务
      推进到 WAITING_APPROVAL, 而不是就地执行。
  S4  WAITING_APPROVAL 下 EXTERNAL / DESTRUCTIVE 一律不执行 ——
      这是"审批"二字的全部含义, 不能由 Agent 自律 (计划 §2.2)。
  S5  判定纯函数: 同一输入永远同一输出, 无时间/随机依赖。
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _sm():
    from app.agent.tasks import state_machine as sm

    return sm


# ============================================================
# S1 —— 转移表穷尽
# ============================================================


class TestTransitionTable:
    def test_terminal_states_have_no_successors(self):
        """S2: 终态不可迁出。表里必须是空集合, 不能是"少量允许"."""
        sm = _sm()
        for terminal in sm.TERMINAL_STATES:
            assert sm.TRANSITIONS[terminal] == frozenset(), (
                f"{terminal} 是终态却仍有后继 {sorted(sm.TRANSITIONS[terminal])} —— "
                "已完成/已失败的任务会被重新拉回执行"
            )

    def test_every_state_appears_in_the_table(self):
        """新加状态忘了登记转移表 → 这里会红, 而不是运行期 KeyError。"""
        sm = _sm()
        missing = [s.value for s in sm.TaskStatus if s not in sm.TRANSITIONS]
        assert not missing, f"这些状态没在 TRANSITIONS 里登记: {missing}"

    def test_every_successor_is_a_known_state(self):
        """转移表里出现拼错的状态名 → 这里会红。"""
        sm = _sm()
        known = {s.value for s in sm.TaskStatus}
        bogus = {f"{f}->{t}" for f, ts in sm.TRANSITIONS.items() for t in ts if t not in known}
        assert not bogus, f"转移表里有未知的目标状态: {sorted(bogus)}"

    def test_plan_table_matches_the_spec(self):
        """逐条钉住计划 §2.2 的转移表。

        这条是"防漂移"的锚: 改转移表的人必须同时改这里, 且被 code review
        看见。表本身是 8 状态的小结构, 显式写全比推导更容易 review。
        """
        sm = _sm()
        expected = {
            "PENDING": {"PLANNING", "CANCELLED"},
            "PLANNING": {"PLANNED", "FAILED", "CANCELLED"},
            "PLANNED": {"EXECUTING", "CANCELLED"},
            "EXECUTING": {"WAITING_APPROVAL", "VERIFYING", "FAILED"},
            "WAITING_APPROVAL": {"EXECUTING", "CANCELLED", "FAILED"},
            "VERIFYING": {"DONE", "FAILED"},
            "DONE": set(),
            "FAILED": set(),
            "CANCELLED": set(),
        }
        actual = {k: set(v) for k, v in sm.TRANSITIONS.items()}
        assert actual == expected, f"转移表与计划 §2.2 不一致。\n期望: {expected}\n实际: {actual}"

    def test_undeclared_pair_is_rejected(self):
        sm = _sm()
        assert sm.can_transition("PENDING", "DONE") is False, (
            "PENDING 直接跳到 DONE 被判合法 —— 跳过了规划/执行/验收三步"
        )
        assert sm.can_transition("DONE", "EXECUTING") is False

    def test_declared_pair_is_accepted(self):
        sm = _sm()
        for src, dsts in sm.TRANSITIONS.items():
            for dst in dsts:
                assert sm.can_transition(src, dst) is True, f"{src}->{dst} 在表里却被拒"

    def test_unknown_status_does_not_raise(self):
        """脏状态名(旧库/手改库)必须判非法, 不能 KeyError 把调用方带崩。"""
        sm = _sm()
        assert sm.can_transition("NOT_A_STATUS", "PLANNING") is False
        assert sm.can_transition("PENDING", "NOT_A_STATUS") is False
        assert sm.can_transition(None, None) is False


# ============================================================
# S3 / S4 —— 状态下能否执行动作 (规则的所有者是状态机, 不是 Agent 自律)
# ============================================================


class TestActionPermissionByState:
    def test_read_is_allowed_while_executing(self):
        sm = _sm()
        d = sm.may_execute("EXECUTING", "READ")
        assert d.allowed is True, d.reason

    def test_write_is_allowed_while_executing(self):
        sm = _sm()
        assert sm.may_execute("EXECUTING", "WRITE").allowed is True

    def test_destructive_without_approval_is_blocked_while_executing(self):
        """S3: 不可逆动作在 EXECUTING 下**不能就地执行**。

        注意它不是"永远禁止", 而是"必须有审批记录"; 没审批时唯一合法的
        路径是先推进到 WAITING_APPROVAL。
        """
        sm = _sm()
        d = sm.may_execute("EXECUTING", "DESTRUCTIVE", has_approval=False)
        assert d.allowed is False
        assert d.reason, "拒绝必须带原因 —— 审批中心要显示给人看"

    def test_destructive_with_approval_is_allowed_while_executing(self):
        sm = _sm()
        d = sm.may_execute("EXECUTING", "DESTRUCTIVE", has_approval=True)
        assert d.allowed is True, d.reason

    def test_waiting_approval_blocks_high_risk(self):
        """S4: 计划 §2.2 的核心不变量。"""
        sm = _sm()
        for level in ("EXTERNAL", "DESTRUCTIVE"):
            d = sm.may_execute("WAITING_APPROVAL", level, has_approval=True)
            assert d.allowed is False, (
                f"WAITING_APPROVAL 下 {level} 竟然可执行 —— 那审批记录还没落, 就等于没审批"
            )

    def test_waiting_approval_allows_read(self):
        """等审批期间仍可只读取证 —— 审批人需要依据。"""
        sm = _sm()
        assert sm.may_execute("WAITING_APPROVAL", "READ").allowed is True

    def test_terminal_states_execute_nothing(self):
        """S2: 终态不执行任何动作, 连只读都不行。"""
        sm = _sm()
        for terminal in sm.TERMINAL_STATES:
            for level in ("READ", "WRITE", "EXTERNAL", "DESTRUCTIVE"):
                d = sm.may_execute(terminal, level, has_approval=True)
                assert d.allowed is False, (
                    f"任务已 {terminal} 却仍能执行 {level} —— 完成的单会被继续改动"
                )

    def test_undeclared_risk_is_treated_as_destructive(self):
        """缺省最严, 与 actions.risk 同一约定。"""
        sm = _sm()
        d = sm.may_execute("EXECUTING", "SUPER_SAFE", has_approval=False)
        assert d.allowed is False
        assert d.level == "DESTRUCTIVE"

    def test_non_string_risk_does_not_crash(self):
        """类型错误的档位既不能抛, 也不能被当成安全档。

        注意这里刻意用 has_approval=False: 归一后是 DESTRUCTIVE, 在 EXECUTING
        下"有审批"本来就应该放行, 用 True 断言 False 反而会把正确行为判成错。
        """
        sm = _sm()
        d = sm.may_execute("EXECUTING", ["READ"])
        assert d.allowed is False
        assert d.level == "DESTRUCTIVE"


# ============================================================
# S5 —— 纯函数
# ============================================================


class TestStateMachineIsPure:
    def test_repeated_calls_agree(self):
        sm = _sm()
        for _ in range(5):
            assert sm.may_execute("EXECUTING", "DESTRUCTIVE", has_approval=False).allowed is False
            assert sm.can_transition("PENDING", "PLANNING") is True

    def test_decision_carries_effective_level(self):
        """判定结果要带回生效档位, 审计才能落对值。"""
        sm = _sm()
        d = sm.may_execute("EXECUTING", None, has_approval=False)
        assert d.level == "DESTRUCTIVE"
        assert d.allowed is False
