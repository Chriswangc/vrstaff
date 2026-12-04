r"""
================================================================
模块名: test_query_normalize_gating.py
作用: 守住 query 补全的**上下文门控** —— 数字尾号不得污染无关问题
级别: L0 单元测试
================================================================

真实 bug (10-04 全链路优化报告 P1, 2026-10-17 修复):

  `_normalize_query` 曾对用户问题里**任意** 4 位数字追加 ` ERR-SYSxxxx`。
  正则 `(?<!\w)(\d{4})(?!\w)` 会命中金额 / 年份 / 数量 / 单号里的一切四位数。

  可复现的失败链路:
    问「报销金额 5001 元的审批流程」
      → BM25 query 被追加 " ERR-SYS5001"
      → 种子库里真实存在的 ERR-SYS5001 错误码 FAQ 被**强召回**
      → 无关的错误码语料作为 [n] 依据进 prompt
      → 模型答非所问, 而且**带着看似有据的引用编号**

  这不是模型幻觉, 是检索层喂错了证据 —— 最难发现的一类, 因为
  答案看起来"有引用"。

门控的取舍 (为什么要分"漏"和"误"两个方向):
  漏补全 → 用户重打一次 "ERR-SYS5001" 即可, 可恢复
  误补全 → 答案混入不相干证据, **用户无从察觉**
  所以门控宁可收紧, 但必须给"用户只贴了一个裸编号"留逃生口,
  否则把主场景也堵死了。
"""

import pytest
from app.retrieval.graph_rag import _normalize_query


class TestNoPollutionOnUnrelatedNumbers:
    """⭐ 核心守卫: 无关问题里的数字**绝不能**被补成错误码/工单号。"""

    @pytest.mark.parametrize(
        "question",
        [
            "报销金额 5001 元的审批流程是什么？",
            "2024 年的差旅标准是多少",
            "订单 2024001 的金额对不上",  # 7 位也不放过
            "限额是 3000，超过要审批",
            "版本 2.5001 有什么变更",
            "工号 10086 是谁",  # 5 位, 本来就不匹配, 顺带钉住
        ],
    )
    def test_unrelated_number_is_not_expanded(self, question):
        out = _normalize_query(question)
        assert "ERR-SYS" not in out, f"错误码污染: {question!r} → {out!r}"
        assert " TKT-" not in out, f"工单号污染: {question!r} → {out!r}"

    def test_regression_amount_case_exactly(self):
        """优化报告 B2 用例逐字钉住 —— 这是最初被发现的场景。"""
        out = _normalize_query("报销金额 5001 元的审批流程是什么？")
        assert out == "报销金额 5001 元的审批流程是什么？"

    def test_expansion_appends_never_replaces(self):
        """补全是**追加**, 原 query 必须原样保留 (BM25 要匹配原文)。"""
        question = "支付网关报 ERR-SYS5001 怎么处理"
        out = _normalize_query(question)
        assert out.startswith(question)


class TestPositivePathsStillExpand:
    """⭐ 门控不能把**主场景**堵死 —— 正向用例必须仍然补全。"""

    @pytest.mark.parametrize(
        "question",
        [
            "支付网关报 ERR-SYS5001 怎么处理？",  # 优化报告 N3
            "报错码 ERR-SYS5001",
            "系统报错了 5001",
            "这个 5001 是什么错误",
            "异常代码 5001 咋处理",
            "支付网关 code 5001",
        ],
    )
    def test_error_context_expands(self, question):
        out = _normalize_query(question)
        # 已含完整 ERR-SYS5001 时不重复追加, 但结果里必须有该 token
        assert "ERR-SYS5001" in out or " ERR-SYS" in out, f"未补全: {question!r}"

    @pytest.mark.parametrize(
        "question",
        [
            "我的工单 TKT-2024001 到哪一步了？",  # 优化报告 N4
            "工单 2024001 进度",
            "ticket 2024001 status",
        ],
    )
    def test_ticket_context_expands(self, question):
        out = _normalize_query(question)
        assert "TKT-2024001" in out, f"未补全: {question!r}"

    def test_bare_number_escape_hatch(self):
        """
        裸编号逃生口: 用户只贴了编号本身, 没有上下文可用。
        此时补全是唯一能让检索命中的办法 —— 门控若不放行就等于废掉主场景。
        """
        assert "ERR-SYS5001" in _normalize_query("5001")
        assert "TKT-2024001" in _normalize_query("2024001")

    def test_bare_number_escape_hatch_tolerates_spaces(self):
        """逃生口要容忍首尾空白, 否则复制来的 " 5001 " 就失效了。"""
        assert "ERR-SYS5001" in _normalize_query("  5001  ")


class TestPurity:
    def test_plain_question_untouched(self):
        q = "如何申请年假"
        assert _normalize_query(q) == q

    def test_empty_input(self):
        assert _normalize_query("") == ""

    def test_returns_str(self):
        assert isinstance(_normalize_query("任意输入 1234"), str)


class TestGatingIsActuallyWired:
    """
    ⭐ 防"守卫本身失效"（见 AGENTS.md: 守卫失效比没有守卫更糟）。

    这组断言直接读模块级的门控正则, 防止将来有人把门控常量改名/改语义后
    守卫还在原地假装通过。
    """

    def test_hint_patterns_are_present(self):
        from app.retrieval import graph_rag

        for attr in ("_ERROR_HINT", "_TICKET_HINT", "_BARE_CODE", "_BARE_TICKET"):
            assert hasattr(graph_rag, attr), f"门控常量 {attr} 消失了"

    def test_guard_would_fail_without_gating(self):
        """
        变异验证: 把 _normalize_query 退化成**无门控**版本, 断言应当失败。

        没有这一步, "测试通过" 只说明当前实现碰巧对, 说明不了这道守卫
        真能抓住 bug —— 那正是"守卫写了但抓不住东西"的典型形态。
        """
        import re

        question = "报销金额 5001 元的审批流程是什么？"
        # 无门控的旧行为: 任意 4 位数字都补前缀
        ungated = question + "".join(
            f" ERR-SYS{m.group(1)}"
            for m in re.compile(r"(?<!\w)(\d{4})(?!\w)").finditer(question)
        )
        # 旧行为必然污染 → 我们的守卫条件必然对它不成立
        assert "ERR-SYS" in ungated
        # 而修好的实现必须不污染
        assert "ERR-SYS" not in _normalize_query(question)
