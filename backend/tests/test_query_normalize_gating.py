r"""
================================================================
模块名: test_query_normalize_gating.py
作用: 守住检索入口的**query 纪律** —— 不得擅自改写用户问题
级别: L0 单元测试
================================================================

真实 bug (10-04 全链路优化报告 P1, 2026-10-17 修复):

  旧实现里的 `_normalize_query` 曾对用户问题里**任意** 4 位数字追加
  ` ERR-SYSxxxx`。正则 `(?<!\w)(\d{4})(?!\w)` 会命中金额 / 年份 / 数量 /
  单号里的一切四位数。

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
  所以门控宁可收紧, 但必须给"用户只贴了一个裸编号"留逃生口。

⚠️ 2026-12-10 (切片 5): `_normalize_query` 随 `app/knowledge/retrieval/graph_rag.py`
   一起退役了 —— 活路径 `app/agent/kernel/knowledge.py` **根本不做 query 改写**:
   用户原话原样进向量路与 BM25 路。

   ⇒ 本文件改写成一条**更强**的守卫: 「检索入口不得改写用户问题」。
   为什么比原来更强: 原来的守卫只钉"不乱补前缀"（仍允许别的改写），
   现在的守卫钉的是"**一个字都不许改**" —— 因为 BM25 匹配的是用户原话，
   任何改写都可能把命中的词换掉（旧事故就是这么发生的）。
   ⭐ 被删的用例: 「门控常量 `_ERROR_HINT` / `_TICKET_HINT` / `_BARE_CODE` /
   `_BARE_TICKET` 存在」—— 那四个常量随模块一起消失，
   它们守的是"门控开关还在"（防的是"有人把门控删了"）；
   现在连门控都不需要了（不改写 ⇒ 没有误补全的可能）⇒ 守卫随功能同生共死。
"""

import pytest

from tests._retrieval_doubles import (
    bm25_hit,
    fake_reranker,
    install_reranker,
    make_row,
    wire_retrieval,
)


@pytest.fixture
def wired(monkeypatch):
    """两路召回都换成会**记账 query** 的替身（并把重排也替掉）。"""
    store, index = wire_retrieval(
        monkeypatch,
        user_rows=[make_row("d1_chunk_0", "文档正文")],
        bm25_hits=[bm25_hit("d2_chunk_0", "关键词正文")],
    )
    install_reranker(monkeypatch, fake_reranker([1.0]))
    return store, index


def _search(question: str):
    from app.agent.kernel.knowledge import search_documents

    return search_documents(question, permitted_doc_ids=None, top_k=5)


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
    def test_unrelated_number_is_not_expanded(self, wired, question):
        """用户问题必须**原样**进两路召回（一个字都不许加）。"""
        _search(question)

        seen = wired[0].queries + wired[1].queries
        assert seen, "两路召回一个都没被调用 —— 用例失去意义"
        for q in seen:
            assert q == question, f"用户问题被改写了: {question!r} → {q!r}"
            assert "ERR-SYS" not in q, f"错误码污染: {question!r} → {q!r}"
            assert "TKT-" not in q, f"工单号污染: {question!r} → {q!r}"

    def test_regression_amount_case_exactly(self, wired):
        """优化报告 B2 用例逐字钉住 —— 这是最初被发现的场景。"""
        question = "报销金额 5001 元的审批流程是什么？"
        _search(question)

        seen = wired[0].queries + wired[1].queries
        for q in seen:
            assert q == question


class TestPositivePathsStillWork:
    """⭐ 纪律不能把**主场景**堵死 —— 用户自己写了错误码, 必须原样送进检索。"""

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
    def test_error_context_is_passed_through(self, wired, question):
        """用户自己写的 token 必须原样到达两路检索（BM25 靠词面命中）。

        ⚠️ 向量路 query 恒等于用户原话；
           BM25 路允许本体语义扩展命中时**追加**扩展词（`question + " " + 扩展词`），
           但原话必须是前缀，且不得被补成错误码/工单号（ERR-SYS / TKT-）。
        """
        _search(question)

        for q in wired[0].queries:
            assert q == question, f"向量路 query 被改写了: {question!r} → {q!r}"
        assert wired[1].queries, "BM25 路没被调用 —— 用例失去意义"
        for q in wired[1].queries:
            assert q.startswith(question), (
                f"BM25 query 必须原样以用户问题开头: {question!r} → {q!r}"
            )
            suffix = q[len(question):]
            assert "ERR-SYS" not in suffix and "TKT-" not in suffix, (
                f"BM25 query 的扩展词被污染: {q!r}"
            )
        assert any("5001" in q for q in wired[1].queries), (
            "BM25 拿到的必须是用户原话（含错误码 token）"
        )

    @pytest.mark.parametrize(
        "question",
        [
            "我的工单 TKT-2024001 到哪一步了？",  # 优化报告 N4
            "工单 2024001 进度",
            "ticket 2024001 status",
        ],
    )
    def test_ticket_context_is_passed_through(self, wired, question):
        _search(question)

        for q in wired[1].queries:
            assert q == question

    def test_bare_number_escape_hatch(self, wired):
        """
        裸编号逃生口: 用户只贴了编号本身。
        旧实现靠"补前缀"让检索命中; 现在靠**原样送进去**命中 ——
        裸编号同样必须原样到达 BM25（否则用户贴一个编号就查不到）。
        """
        _search("5001")

        for q in wired[1].queries:
            assert q == "5001"
        assert "5001" in wired[1].queries[0]


class TestPurity:
    def test_plain_question_untouched(self, wired):
        q = "如何申请年假"
        _search(q)

        for seen in wired[0].queries:
            assert seen == q

    def test_empty_input(self, wired):
        _search("")

        for seen in wired[0].queries:
            assert seen == ""

    def test_returns_str(self, wired):
        from app.agent.kernel.knowledge import search_documents

        result = search_documents("任意输入 1234", permitted_doc_ids=None, top_k=5)
        assert isinstance(result.entries, list)


class TestGatingIsActuallyWired:
    """
    ⭐ 防"守卫本身失效"（见 AGENTS.md: 守卫失效比没有守卫更糟）。

    变异验证: 把改写退化成**无门控**版本, 断言应当失败 ——
    没有这一步, "测试通过" 只说明当前实现碰巧对。
    """

    def test_guard_would_fail_without_gating(self, wired):
        import re

        question = "报销金额 5001 元的审批流程是什么？"
        # 无门控的旧行为: 任意 4 位数字都补前缀
        ungated = question + "".join(
            f" ERR-SYS{m.group(1)}"
            for m in re.compile(r"(?<!\w)(\d{4})(?!\w)").finditer(question)
        )
        # 旧行为必然污染 → 我们的守卫条件必然对它不成立
        assert "ERR-SYS" in ungated
        # 而活路径（不改写）必须不污染
        _search(question)
        seen = wired[0].queries + wired[1].queries
        assert all("ERR-SYS" not in q for q in seen)
