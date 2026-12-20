"""
================================================================
test_dashboard_watchdog.py — 概览大盘的"挂死"必须能降级
================================================================

为什么要有这个守卫 (2026-10-19 浏览器级回归):
  概览页停在骨架屏超过 20 秒。逐条计时后定位到 `_neo4j_stats()`:
    · 建驱动 + verify_connectivity   0.03s
    · MATCH (n) RETURN count(n)      0.01s
    · 按 label 分组那条               **永不返回**
  故障形态很特别: Bolt 连接是 Established, 容器 CPU 掉到 0.7% 后客户端还在等 ——
  **不抛异常, 也不返回**。于是 dashboard 原本那个
  `except: return {0, 0, []}` 的降级分支成了**死代码**: 异常分支只在"快速失败"
  时才接得住, 遇到"不返回"一点用没有。

  没有这个测试, 下一个人很容易把看门狗当成"多余的保险"删掉 ——
  因为在正常 Neo4j 上, 它看起来和没加一样。

三条用例分别钉住三个事实:
  1. 查询**永不返回**时, 在预算内返回降级值(而不是挂住)
  2. 查询**快速抛异常**时, 依然返回降级值(原语义不变)
  3. 查询**正常返回**时, 数据原样透传(看门狗不许改结果)
================================================================
"""

import threading
import time

import pytest
from app.modules.dashboard import router as dashboard


class _NeverReturnsSession:
    """
    session.run(...) 永不返回 —— 复刻实测到的故障形态。

    ⚠️ 本类**刻意不实现 `fetchall()`**: 那是 sqlite3 的 API, neo4j 驱动的
    `Result` 根本没有(实测 neo4j 5.28.6)。生产代码曾误用 `.fetchall()`,
    而当时的假 session 恰好实现了它 → 守卫全绿、生产却整块图谱统计恒为 0。
    **替身比生产宽容 = 假绿。** 这里让假件与真实驱动的 API 面保持一致。
    """

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, *_args, **_kwargs):
        return self

    def single(self):
        _block_forever()
        return None

    def data(self):
        _block_forever()
        return []


def _block_forever() -> None:
    """阻塞到测试结束。daemon 线程不会拖住 pytest 退出。"""
    while True:
        time.sleep(3600)


class _NeverReturnsDriver:
    def session(self):
        return _NeverReturnsSession()


class _ExplodingSession(_NeverReturnsSession):
    def run(self, *_args, **_kwargs):
        raise RuntimeError("neo4j 不可达")


class _ExplodingDriver:
    def session(self):
        return _ExplodingSession()


class _GoodSession(_NeverReturnsSession):
    def run(self, query, *_args, **_kwargs):
        if "count(n)" in query:
            return _Rows([{"c": 42}])
        if "count(r)" in query:
            return _Rows([{"c": 7}])
        return _Rows([{"label": "Policy", "c": 3}])


class _Rows:
    """
    neo4j `Result` 的最小替身。

    ⚠️ **只实现真实驱动有的方法**: `single()` / `data()`。
       刻意**不实现 `fetchall()`** —— 生产代码曾误用它(sqlite3 API),
       而当时的替身恰好实现了 → 守卫全绿、生产整块图谱统计恒为 0。
    """

    def __init__(self, rows):
        self._rows = rows

    def single(self):
        return self._rows[0]

    def data(self):
        return self._rows


class _GoodDriver:
    def session(self):
        return _GoodSession()


@pytest.fixture
def short_budget(monkeypatch):
    """把预算压到测试能接受的量级 —— 守卫不能真等 10 秒。"""
    monkeypatch.setattr(dashboard.settings, "NEO4J_QUERY_BUDGET", 0.5)
    yield


class TestNeo4jStatsWatchdog:
    @staticmethod
    def _call_with_deadline(fn, seconds: float):
        """
        在 daemon 线程里调用并限时 join。

        ⚠️ 为什么不直接 `dashboard._neo4j_stats()`:
          这条守卫要防的回归就是"看门狗被删掉"。而删掉之后, 直接调用会**永远
          不返回** —— 测试变成挂死, 不是失败。挂死的测试在 CI 上表现为"这个
          文件卡住了", 排障方向会被带偏(看起来像环境问题, 实际是回归)。
          所以这里必须由**测试自己**掌握时限: 到点还在跑就明确失败。
        """
        box: dict = {}
        worker = threading.Thread(
            target=lambda: box.setdefault("value", fn()), daemon=True
        )
        worker.start()
        worker.join(seconds)
        return None if worker.is_alive() else box.get("value")

    def test_hanging_query_degrades_instead_of_blocking_forever(self, monkeypatch, short_budget):
        """故障形态的核心守卫: 不返回的查询也必须在预算内给出降级值。"""
        monkeypatch.setattr("app.knowledge.kg.queries.get_neo4j_driver", lambda: _NeverReturnsDriver())

        started = time.perf_counter()
        stats = self._call_with_deadline(dashboard._neo4j_stats, 10.0)
        elapsed = time.perf_counter() - started

        assert stats is not None, (
            "看门狗被删掉了: 查询永不返回时 _neo4j_stats 也永不返回, "
            "概览页会一直停在骨架屏。这条用例专门防这个回归。"
        )
        assert stats == {
            "node_count": 0,
            "relation_count": 0,
            "graph_labels": [],
            # ⭐⭐ 批次 8-T: 降级必须**自报** —— 否则「0 个节点」与「图谱算不出来」
            #   在界面上完全一样 ⇒ 一次 Neo4j 故障被读成"图谱是空的"。
            #   ⚠️ 这条断言以前是**整字典相等**(钉死了旧形状) ⇒ 8-T 加字段时当场红 ——
            #   那正是"契约变了"的正确表现: 契约由本批**有意**改的, 守卫跟着改,
            #   并且**把新契约钉住**(降级必须带 degraded=True)。
            "degraded": True,
        }
        assert elapsed < 5.0, (
            f"挂死的查询拖了 {elapsed:.1f}s 才开始降级 —— 看门狗没生效"
        )

    def test_fast_failure_still_degrades(self, monkeypatch, short_budget):
        """原有语义不变: 抛异常也要降级, 不能因为加了看门狗就变成抛给用户。"""
        monkeypatch.setattr("app.knowledge.kg.queries.get_neo4j_driver", lambda: _ExplodingDriver())

        assert dashboard._neo4j_stats() == {
            "node_count": 0,
            "relation_count": 0,
            "graph_labels": [],
            # ⭐ 批次 8-T: 快速失败与超时降级**走同一条契约** —— 都必须自报 degraded。
            "degraded": True,
        }

    def test_normal_result_passes_through_untouched(self, monkeypatch, short_budget):
        """看门狗只管兜底, 绝不能篡改正常结果。"""
        monkeypatch.setattr("app.knowledge.kg.queries.get_neo4j_driver", lambda: _GoodDriver())

        stats = dashboard._neo4j_stats()

        assert stats["node_count"] == 42
        assert stats["relation_count"] == 7
        assert stats["graph_labels"] == [{"label": "Policy", "count": 3}]
        # ⭐⭐ 批次 8-T: 成功路径必须**显式**说 degraded=False ——
        #   否则前端无法区分"0 是真的 0"与"读不出来" ⇒ 少这一句,
        #   成功路径会被降级分支的沉默顶掉(而降级分支才带 degraded=True)。
        assert stats["degraded"] is False

    def test_timeout_is_observable(self, monkeypatch, short_budget, caplog):
        """降级必须**可观测**: 静默降级会让排障方向被带偏(AGENTS.md 约定 #14)。"""
        monkeypatch.setattr("app.knowledge.kg.queries.get_neo4j_driver", lambda: _NeverReturnsDriver())

        with caplog.at_level("WARNING"):
            # ⚠️ 同样必须走限时调用: 直接调在看门狗被删掉时会挂死, 那就没有断言了
            self._call_with_deadline(dashboard._neo4j_stats, 10.0)

        assert any("预算" in r.message for r in caplog.records), (
            "超时降级没有留日志 —— 页面会显示'图谱 0 个节点', "
            "而没有人知道那其实是一次超时"
        )
