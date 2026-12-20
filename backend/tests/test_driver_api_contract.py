"""
================================================================
模块名: test_driver_api_contract.py
作用: 外部驱动的 API 契约守卫 —— 不得把 sqlite3 的取数方法用在 neo4j 上
级别: L0 单元测试
================================================================

背景 (2026-10-20 浏览器级回归第 6 轮实测):
  概览大盘的"图谱统计"面板**恒为 0** —— 节点数 0、关系数 0、label 列表空。
  看上去就是"图谱是空的", 而图谱里其实有节点。

根因: `app/api/dashboard.py` 调 `session.run(...).fetchall()`。
  `.fetchall()` 是 **sqlite3** 的 API。neo4j 驱动的 `Result` 根本没有这个方法
  (实测 neo4j 5.28.6: public methods = closed/consume/data/fetch/graph/keys/
  peek/single/to_df/to_eager_result/value/values)。
  于是: AttributeError → 被看门狗吞掉 → 降级成
  {"node_count": 0, "relation_count": 0, "graph_labels": []} → 面板显示"空图谱"。

⭐ 为什么它躲过了测试: `tests/test_dashboard_watchdog.py` 的假 session
  **恰好实现了 `fetchall()`** —— 替身比生产宽容, 于是测试全绿而生产是死的。
  这是本项目**第三次**栽在同一条缝上(entity_linker / extensions / dashboard)。

所以本文件钉两件事:
  1. **生产代码**不得在 `.run(...)` 的结果上调 sqlite3 的取数方法(AST 扫描)
  2. **测试替身**不得实现真实驱动没有的方法(否则又是假绿)
"""

import ast
from pathlib import Path

import neo4j

APP_DIR = Path(__file__).resolve().parents[1] / "app"
TESTS_DIR = Path(__file__).resolve().parent

#: sqlite3 的取数方法。neo4j 的 Result **一个都没有**。
_SQLITE_ONLY_FETCH = {"fetchall", "fetchone", "fetchmany"}


def _iter_attr_calls(tree: ast.AST):
    """产出 (调用节点, 被调用的方法名)。"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            yield node, node.func.attr


class TestRealDriverApiSurface:
    """先把"真实驱动长什么样"钉住 —— 后面所有守卫都以此为准。"""

    def test_neo4j_result_has_no_sqlite_fetch_methods(self):
        offenders = sorted(
            m for m in _SQLITE_ONLY_FETCH if hasattr(neo4j.Result, m)
        )
        assert not offenders, (
            f"装着的 neo4j 驱动居然有 {offenders} —— 本文件的假设(它们是 sqlite3 专属) "
            f"需要重新核对, 否则下面的守卫会误判"
        )

    def test_neo4j_result_exposes_data(self):
        """生产代码现在用的是 `.data()` —— 必须确认驱动真的提供它。"""
        assert hasattr(neo4j.Result, "data"), (
            "neo4j.Result 没有 data() —— 生产代码的取数方式需要改"
        )


class TestNoSqliteFetchOnNeo4jResult:
    """⭐ 生产侧的硬守卫: 结构性禁止 `session.run(...).fetchall()` 这类写法。"""

    def test_no_run_result_fetched_with_sqlite_methods(self):
        offenders: list[str] = []
        for path in sorted(APP_DIR.rglob("*.py")):
            src = path.read_text(encoding="utf-8")
            try:
                tree = ast.parse(src, filename=str(path))
            except SyntaxError:  # pragma: no cover - 语法错误由 ruff/pytest 兜
                continue
            for node, method in _iter_attr_calls(tree):
                if method not in _SQLITE_ONLY_FETCH:
                    continue
                recv = node.func.value
                # 形如 `session.run(...).fetchall()`
                if not (
                    isinstance(recv, ast.Call)
                    and isinstance(recv.func, ast.Attribute)
                    and recv.func.attr == "run"
                ):
                    continue
                rel = path.relative_to(APP_DIR.parent)
                offenders.append(f"{rel}:{node.lineno}  .run(...).{method}()")
        assert not offenders, (
            "这些地方把 sqlite3 的取数方法用在了 neo4j 的 Result 上:\n  "
            + "\n  ".join(offenders)
            + "\n neo4j 的 Result 没有这些方法 → AttributeError → 被降级吞掉 → "
            "整块统计恒为 0。正确写法: `.data()`(list[dict]) / `.values()` / "
            "`.single()`。"
        )


class TestFakesMirrorTheRealDriver:
    """⭐ 测试替身侧: 假件不得比真实驱动**更宽容**。"""

    def test_dashboard_fake_has_no_driverless_methods(self):
        from tests.test_dashboard_watchdog import _Rows

        fake_only = sorted(
            m
            for m in dir(_Rows)
            if not m.startswith("_") and not hasattr(neo4j.Result, m)
        )
        assert not fake_only, (
            f"tests/test_dashboard_watchdog.py 的假 Result 多出真实驱动没有的"
            f"方法 {fake_only} —— 生产用这些方法会 AttributeError, "
            f"而替身让测试全绿(替身比生产宽容 = 假绿)"
        )

    def test_dashboard_graph_stats_are_not_silently_zero(self):
        """
        ⭐ 这条就是当初漏掉的那个断言。

        修复前: 生产调 `.fetchall()` → 假件有 → 返回 42/7 → 断言通过;
        真机上: AttributeError → 降级成全 0 → 面板显示"空图谱"。
        修复后: 生产调 `.data()` → 假件(已与真实驱动对齐)→ 42/7 正常返回。
        """
        from app.modules.dashboard import router as dashboard

        class _Session:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def run(self, query, *_a, **_kw):
                class _R:
                    def __init__(self, rows):
                        self._rows = rows

                    def single(self):
                        return self._rows[0]

                    def data(self):
                        return self._rows

                if "count(n)" in query:
                    return _R([{"c": 42}])
                if "count(r)" in query:
                    return _R([{"c": 7}])
                return _R([{"label": "Policy", "c": 3}])

        class _Driver:
            def session(self):
                return _Session()

        import app.knowledge.kg.queries as kg_queries

        original = kg_queries.get_neo4j_driver
        kg_queries.get_neo4j_driver = lambda: _Driver()
        try:
            stats = dashboard._neo4j_stats()
        finally:
            kg_queries.get_neo4j_driver = original

        assert stats["node_count"] == 42, (
            f"图谱统计被静默降级成 0: {stats} —— "
            f"说明取数调用在真实驱动上会抛异常"
        )
        assert stats["graph_labels"] == [{"label": "Policy", "count": 3}]
