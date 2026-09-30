"""
================================================================
模块名: tests/learn_l3/test_l3_07_loop_protection.py
作用: L3.07 死循环防护测试
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.07 seam

测试目标(red → green):
  - compute_query_hash() 稳定且可区分不同 query
  - is_duplicate_query() 按阈值判定(不是"出现过就算重复")
  - should_continue_or_give_up() 的上限来自 state,而不是函数里写死的常数
  - give_up_node() 必须给出可读的终止原因(快照键存在但为空串时也要兜底)
  - run_protected() 在达到上限时停止,并记录 terminated_reason
  - 重复 query 达到阈值时提前终止(重复检测在图里真的生效,不是死代码)
================================================================
"""


class TestComputeQueryHash:
    """Seam: compute_query_hash(query) -> str"""

    def test_is_deterministic(self):
        """同一 query 必须得到同一 hash(否则重复检测永远不触发)"""
        from app.learn.l3_single_agent.l3_07_loop_protection import compute_query_hash

        assert compute_query_hash("支付网关") == compute_query_hash("支付网关")

    def test_different_queries_differ(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import compute_query_hash

        assert compute_query_hash("支付网关") != compute_query_hash("知识库导入")

    def test_returns_short_hex(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import compute_query_hash

        digest = compute_query_hash("任意查询")
        assert len(digest) == 8
        assert all(ch in "0123456789abcdef" for ch in digest)


class TestIsDuplicateQuery:
    """Seam: is_duplicate_query(query_hash, seen, max_dup) -> bool"""

    def test_below_threshold_is_not_duplicate(self):
        """只出现 1 次(阈值 2)不算重复 —— 否则正常首轮就被拦"""
        from app.learn.l3_single_agent.l3_07_loop_protection import is_duplicate_query

        assert is_duplicate_query("abc123", ["abc123"], max_dup=2) is False

    def test_at_threshold_is_duplicate(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import is_duplicate_query

        assert is_duplicate_query("abc123", ["abc123", "abc123"], max_dup=2) is True


class TestShouldContinueOrGiveUp:
    """Seam: should_continue_or_give_up(state) -> str(条件边)"""

    def test_below_cap_continues(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import should_continue_or_give_up

        state = {"iteration_count": 1, "max_iter": 5}
        assert should_continue_or_give_up(state) == "think_loop"

    def test_at_cap_gives_up(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import should_continue_or_give_up

        state = {"iteration_count": 5, "max_iter": 5}
        assert should_continue_or_give_up(state) == "give_up"

    def test_cap_comes_from_state_not_hardcoded(self):
        """
        上限必须来自 state: 同一 iteration 在不同 max_iter 下结论应不同。
        若函数里写死常数(闭包影子实现),这条会挂 —— 上限形同虚设。
        """
        from app.learn.l3_single_agent.l3_07_loop_protection import should_continue_or_give_up

        assert should_continue_or_give_up({"iteration_count": 9, "max_iter": 2}) == "give_up"
        assert should_continue_or_give_up({"iteration_count": 9, "max_iter": 20}) == "think_loop"

    def test_none_cap_does_not_raise(self):
        """LangGraph 的 state 常见"键已声明但值为 None",不能因此抛 TypeError"""
        from app.learn.l3_single_agent.l3_07_loop_protection import should_continue_or_give_up

        assert should_continue_or_give_up({"iteration_count": 1, "max_iter": None}) == "think_loop"

    def test_duplicate_query_gives_up_before_cap(self):
        """重复 query 达到阈值 → 提前终止(不等到迭代上限)"""
        from app.learn.l3_single_agent.l3_07_loop_protection import (
            compute_query_hash,
            should_continue_or_give_up,
        )

        qhash = compute_query_hash("支付网关")
        state = {
            "iteration_count": 2,
            "max_iter": 5,
            "query_hash": qhash,
            "seen_hashes": [qhash, qhash],
            "max_dup": 2,
        }
        assert should_continue_or_give_up(state) == "give_up"


class TestGiveUpNode:
    """Seam: give_up_node(state) -> dict(统一异常兜底)"""

    def test_missing_key_falls_back_to_max_iter(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import give_up_node

        assert give_up_node({})["terminated_reason"] == "max_iter"

    def test_empty_snapshot_falls_back_to_max_iter(self):
        """
        键存在但值是空串 → 必须兜底。
        .get(k, default) 只在"键不存在"时给默认值,空串会原样漏出去。
        """
        from app.learn.l3_single_agent.l3_07_loop_protection import give_up_node

        assert give_up_node({"terminated_reason": ""})["terminated_reason"] == "max_iter"

    def test_explicit_reason_is_preserved(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import give_up_node

        assert give_up_node({"terminated_reason": "tool_error"})["terminated_reason"] == "tool_error"

    def test_reports_duplicate_query(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import (
            compute_query_hash,
            give_up_node,
        )

        qhash = compute_query_hash("支付网关")
        state = {
            "iteration_count": 2,
            "max_iter": 5,
            "query_hash": qhash,
            "seen_hashes": [qhash, qhash],
            "max_dup": 2,
        }
        assert give_up_node(state)["terminated_reason"] == "duplicate_query"


class TestBuildProtectedGraph:
    """Seam: build_protected_graph() -> CompiledStateGraph"""

    def test_returns_compiled_graph(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import build_protected_graph

        graph = build_protected_graph()
        assert hasattr(graph, "invoke")

    def test_graph_exposes_both_branches(self):
        """图里必须真的有 give_up 节点,否则终止路径是摆设"""
        from app.learn.l3_single_agent.l3_07_loop_protection import build_protected_graph

        graph = build_protected_graph()
        assert "give_up" in graph.get_graph().nodes


class TestRunProtected:
    """Seam: run_protected(query, max_iter, max_dup) -> dict"""

    def test_returns_seam_shape(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import run_protected

        result = run_protected("故意循环测试", max_iter=5)
        assert set(result) == {"iterations", "terminated_reason"}

    def test_stops_at_iteration_cap(self):
        """迭代到上限就停 —— 不能无限循环,也不能提前收敛"""
        from app.learn.l3_single_agent.l3_07_loop_protection import run_protected

        result = run_protected("故意循环测试", max_iter=5)
        assert result["iterations"] == 5

    def test_reports_max_iter_reason(self):
        """演示的落点是"记录终止原因",原因不能是空串"""
        from app.learn.l3_single_agent.l3_07_loop_protection import run_protected

        result = run_protected("故意循环测试", max_iter=5)
        assert result["terminated_reason"] == "max_iter"

    def test_respects_custom_cap(self):
        from app.learn.l3_single_agent.l3_07_loop_protection import run_protected

        assert run_protected("x", max_iter=2)["iterations"] == 2
        assert run_protected("x", max_iter=3)["iterations"] == 3

    def test_duplicate_detection_terminates_early(self):
        """重复检测在图里真的生效:max_dup=1 时第 1 轮就该终止"""
        from app.learn.l3_single_agent.l3_07_loop_protection import run_protected

        result = run_protected("支付网关", max_iter=5, max_dup=1)
        assert result["iterations"] == 1
        assert result["terminated_reason"] == "duplicate_query"

    def test_default_run_does_not_trip_duplicate_guard(self):
        """
        默认参数下重复阈值要宽松于迭代上限:
        否则默认演示会被"重复 query"抢先终止,变成误报。
        """
        from app.learn.l3_single_agent.l3_07_loop_protection import run_protected

        result = run_protected("支付网关", max_iter=5)
        assert result["terminated_reason"] == "max_iter"
